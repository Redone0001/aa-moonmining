from http import HTTPStatus

from django.test import TestCase, override_settings
from django.urls import reverse

from app_utils.testdata_factories import UserFactory

from moonmining.models import RefineryAudience
from moonmining.tests.testdata.factories import EveOreTypeFactory


class TestAdminUI(TestCase):
    def test_should_open_prices_page(self):
        # given
        EveOreTypeFactory()
        user = UserFactory(is_superuser=True, is_staff=True)
        self.client.force_login(user)
        # when
        response = self.client.get("/admin/moonmining/eveoretype/")
        # then
        self.assertEqual(response.status_code, HTTPStatus.OK)


class TestAudienceWebhookAdmin(TestCase):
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
