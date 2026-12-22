from http import HTTPStatus

from django.contrib.auth.models import Group
from django.test import TestCase, override_settings
from django.urls import reverse

from app_utils.testdata_factories import UserFactory

from moonmining.models import RefineryAudience
from moonmining.tests.testdata.factories import EveOreTypeFactory, RefineryFactory


class TestAdminUI(TestCase):
    def test_search_owners_by_moon_and_sort_moons_by_owner(self):
        refinery = RefineryFactory(moon__eve_moon__name="Test I - Moon 1")
        self.client.force_login(UserFactory(is_superuser=True, is_staff=True))
        response = self.client.get(
            reverse("admin:moonmining_owner_changelist"), {"q": "Test I"}
        )
        self.assertEqual(list(response.context["cl"].result_list), [refinery.owner])
        path = reverse("admin:moonmining_moon_changelist")
        columns = self.client.get(path).context["cl"].list_display
        response = self.client.get(path, {"o": columns.index("_owner")})
        self.assertEqual(list(response.context["cl"].result_list), [refinery.moon])

    def test_should_open_prices_page(self):
        # given
        EveOreTypeFactory()
        user = UserFactory(is_superuser=True, is_staff=True)
        self.client.force_login(user)
        # when
        response = self.client.get("/admin/moonmining/eveoretype/")
        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)


class TestRefineryAudienceAdmin(TestCase):
    WEBHOOK = "https://discord.com/api/webhooks/100/test_public"
    LEGACY_WEBHOOK = "https://discord.com/api/webhooks/200/test_legacy"

    def setUp(self):
        self.client.force_login(UserFactory(is_superuser=True, is_staff=True))
        self.form_data = {
            "name": "Public",
            "name_contains": "Public",
            "future_hours": 168,
            "past_hours": 72,
            "notify_laser_fired": "on",
        }

    def test_saves_and_replaces_webhook_without_displaying_the_token(self):
        add = reverse("admin:moonmining_refineryaudience_add")
        self.assertEqual(
            self.client.post(
                add, self.form_data | {"new_webhook_url": self.WEBHOOK}
            ).status_code,
            HTTPStatus.FOUND,
        )
        audience = RefineryAudience.objects.get(name="Public")
        self.assertEqual(audience.alert_webhook_url, self.WEBHOOK)
        change = reverse("admin:moonmining_refineryaudience_change", args=[audience.pk])
        changelist = reverse("admin:moonmining_refineryaudience_changelist")
        self.assertContains(self.client.get(change), 'name="new_webhook_url"')
        for path in (change, changelist):
            response = self.client.get(path)
            self.assertContains(response, "Saved in admin")
            self.assertNotContains(response, self.WEBHOOK)

        self.assertEqual(
            self.client.post(change, self.form_data).status_code, HTTPStatus.FOUND
        )
        audience.refresh_from_db()
        self.assertEqual(audience.webhook_url, self.WEBHOOK)

        self.assertEqual(
            self.client.post(
                change, self.form_data | {"new_webhook_url": self.LEGACY_WEBHOOK}
            ).status_code,
            HTTPStatus.FOUND,
        )
        audience.refresh_from_db()
        self.assertEqual(audience.alert_webhook_url, self.LEGACY_WEBHOOK)

    @override_settings(MOONMINING_DISCORD_WEBHOOKS={"public": LEGACY_WEBHOOK})
    def test_remove_webhook_disables_the_legacy_destination(self):
        audience = RefineryAudience.objects.create(
            name="Public", name_contains="Public", webhook_key="public"
        )
        change = reverse("admin:moonmining_refineryaudience_change", args=[audience.pk])
        self.assertEqual(audience.alert_webhook_url, self.LEGACY_WEBHOOK)
        self.assertContains(self.client.get(change), "Legacy settings key")

        response = self.client.post(change, self.form_data | {"remove_webhook": "on"})

        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        audience.refresh_from_db()
        self.assertEqual(audience.alert_webhook_url, "")
        self.assertTrue(audience.notify_laser_fired)

    def test_rejects_non_discord_destinations(self):
        add = reverse("admin:moonmining_refineryaudience_add")
        response = self.client.post(
            add,
            self.form_data
            | {"new_webhook_url": "https://example.com/api/webhooks/100/not_discord"},
        )
        self.assertContains(response, "Enter an HTTPS Discord incoming webhook URL.")
        self.assertFalse(RefineryAudience.objects.exists())

    def test_saves_and_clears_discord_role_ids(self):
        first_id = "123456789012345678"
        second_id = "987654321098765432"
        add = reverse("admin:moonmining_refineryaudience_add")
        response = self.client.post(
            add,
            self.form_data
            | {
                "new_webhook_url": self.WEBHOOK,
                "discord_role_ids": f"{first_id}, {second_id}\n{first_id}",
            },
        )
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        audience = RefineryAudience.objects.get(name="Public")
        self.assertEqual(audience.discord_role_ids, f"{first_id}\n{second_id}")
        change = reverse("admin:moonmining_refineryaudience_change", args=[audience.pk])
        self.assertContains(self.client.get(change), f"{first_id}\n{second_id}")

        response = self.client.post(change, self.form_data | {"discord_role_ids": ""})

        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        audience.refresh_from_db()
        self.assertEqual(audience.discord_role_ids, "")
        self.assertEqual(audience.webhook_url, self.WEBHOOK)

    def test_rejects_invalid_discord_role_ids_and_lists_that_exceed_message_limits(
        self,
    ):
        add = reverse("admin:moonmining_refineryaudience_add")
        for value, error in (
            ("123456789012345678, @everyone", "Enter numeric Discord role IDs only."),
            ("<@&123456789012345678>", "Enter numeric Discord role IDs only."),
            ("18446744073709551616", "Enter numeric Discord role IDs only."),
            (
                " ".join(str(role_id) for role_id in range(1, 102)),
                "Too many role IDs for one Discord message.",
            ),
            (
                " ".join(str(10**19 + index) for index in range(81)),
                "Too many role IDs for one Discord message.",
            ),
        ):
            with self.subTest(value=value):
                response = self.client.post(
                    add, self.form_data | {"discord_role_ids": value}
                )
                self.assertContains(response, error)
                self.assertFalse(RefineryAudience.objects.exists())

    def test_staff_with_view_permission_sees_status_without_the_token(self):
        audience = RefineryAudience.objects.create(
            name="Public", name_contains="Public", webhook_url=self.WEBHOOK
        )
        viewer = UserFactory(
            is_staff=True, permissions__=["moonmining.view_refineryaudience"]
        )
        self.client.force_login(viewer)

        change = reverse("admin:moonmining_refineryaudience_change", args=[audience.pk])
        response = self.client.get(change)

        self.assertContains(response, "Saved in admin")
        self.assertNotContains(response, self.WEBHOOK)

    def test_explicit_catch_all_requires_a_group_and_saves_as_visibility_only(self):
        add = reverse("admin:moonmining_refineryaudience_add")
        data = self.form_data | {"name_contains": "*", "notify_laser_fired": ""}

        self.assertContains(
            self.client.post(add, data), "Choose an Auth group for a catch-all rule."
        )
        self.assertFalse(RefineryAudience.objects.exists())
        data["group"] = Group.objects.create(name="Mining admins").pk
        self.assertContains(
            self.client.post(add, data | {"new_webhook_url": self.WEBHOOK}),
            "Remove the webhook for a catch-all rule.",
        )
        self.assertContains(
            self.client.post(add, data | {"discord_role_ids": "123456789012345678"}),
            "Clear the Discord role IDs for a catch-all rule.",
        )
        self.assertContains(
            self.client.post(add, data | {"name_contains": ""}),
            "This field is required.",
        )

        self.assertEqual(self.client.post(add, data).status_code, HTTPStatus.FOUND)
        audience = RefineryAudience.objects.get(name="Public")
        self.assertTrue(audience.is_catch_all)
        self.assertEqual(audience.group_id, data["group"])

        change = reverse("admin:moonmining_refineryaudience_change", args=[audience.pk])
        self.assertContains(self.client.get(change), 'value="*"')
        self.assertEqual(
            self.client.post(change, data | {"future_hours": 240}).status_code,
            HTTPStatus.FOUND,
        )
        audience.refresh_from_db()
        self.assertTrue(audience.is_catch_all)
        self.assertEqual(audience.future_hours, 240)

    def test_editing_a_legacy_literal_asterisk_preserves_its_match(self):
        audience = RefineryAudience.objects.create(name="Public", name_contains="*")
        change = reverse("admin:moonmining_refineryaudience_change", args=[audience.pk])

        response = self.client.post(
            change, self.form_data | {"name_contains": "*", "future_hours": 240}
        )

        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        audience.refresh_from_db()
        self.assertEqual(audience.name_contains, "*")
        self.assertEqual(audience.future_hours, 240)
