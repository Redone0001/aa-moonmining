from datetime import timedelta

from django.contrib.auth.models import Group, Permission
from django.db import IntegrityError, connection, transaction
from django.test import RequestFactory, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils.timezone import now

from app_utils.testdata_factories import UserMainFactory

from moonmining.auth_hooks import register_menu
from moonmining.constants import EveGroupId
from moonmining.models import Extraction, MoonProduct, RefineryAudience
from moonmining.tests.testdata.factories import (
    EveOreTypeFactory,
    ExtractionFactory,
    ExtractionProductFactory,
    MiningLedgerRecordFactory,
    MoonProductFactory,
    OwnerFactory,
    RefineryFactory,
)
from moonmining.views import extractions


@override_settings(MOONMINING_ENFORCE_REFINERY_AUDIENCES=True)
class TestMemberDashboard(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admins = Group.objects.create(name="Mining admins")
        cls.national = Group.objects.create(name="Nationalised miners")
        for marker, group, future, past in (
            ("Public", None, 6, 12),
            ("Private", cls.admins, 24, 48),
            ("Nationalised", cls.national, 4, 24),
        ):
            RefineryAudience.objects.create(
                name=marker,
                name_contains=marker,
                group=group,
                future_hours=future,
                past_hours=past,
            )
        cls.member = UserMainFactory(permissions__=["moonmining.view_member_dashboard"])
        cls.owner = OwnerFactory()
        cls.current_time = now()

    def add_extraction(self, name, arrival_in, **kwargs):
        refinery = RefineryFactory(
            name=name, owner=self.owner, moon__create_products=False
        )
        arrival = self.current_time + timedelta(hours=arrival_in)
        return ExtractionFactory(
            refinery=refinery,
            started_at=arrival - timedelta(days=10),
            chunk_arrival_at=arrival,
            create_products=False,
            **kwargs,
        )

    def test_menu_requires_dashboard_or_basic_access(self):
        request = RequestFactory().get("/")
        menu = register_menu()
        request.user = UserMainFactory(
            permissions__=["moonmining.view_all_extractions"]
        )
        self.assertEqual(menu.render(request), "")
        for user in (self.member, self.owner.character_ownership.user):
            request.user = user
            self.assertIn(reverse("moonmining:index"), menu.render(request))

    def test_database_rejects_a_catch_all_without_a_group(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            RefineryAudience.objects.create(name="Unsafe", name_contains=None)

    def test_dashboard_enforces_groups_and_each_audiences_horizon(self):
        self.add_extraction("pUbLiC near", 2)
        self.add_extraction("Public too far", 9)
        self.add_extraction("Private late", 18)
        self.add_extraction("Nationalised near", 2)
        self.add_extraction("Nationalised too far", 7)
        self.add_extraction("Public Private conflict", 2)
        self.add_extraction("Unmarked refinery", 2)
        self.client.force_login(self.member)

        path = reverse("moonmining:member_dashboard")
        self.assertRedirects(
            self.client.get(reverse("moonmining:index")),
            path,
            fetch_redirect_response=False,
        )
        response = self.client.get(path)
        self.assertContains(response, "pUbLiC near")
        for hidden in (
            "Public too far",
            "Private late",
            "Nationalised near",
            "Public Private conflict",
            "Unmarked refinery",
        ):
            self.assertNotContains(response, hidden)
        self.assertIn("no-store", response["Cache-Control"])

        self.member.groups.add(self.national)
        response = self.client.get(path)
        self.assertContains(response, "Nationalised near")
        self.assertNotContains(response, "Nationalised too far")
        self.assertNotContains(response, "Private late")

        self.member.groups.add(self.admins)
        self.assertContains(self.client.get(path), "Private late")
        self.member.groups.remove(self.admins)
        self.assertNotContains(self.client.get(path), "Private late")

    def test_dashboard_link_is_visible_and_active_on_the_dashboard(self):
        path = reverse("moonmining:member_dashboard")
        self.client.force_login(self.member)

        self.assertContains(
            self.client.get(path),
            f'<a class="nav-link active" href="{path}" aria-current="page">Mining Dashboard</a>',
            html=True,
        )

        operator = UserMainFactory(
            permissions__=[
                "moonmining.basic_access",
                "moonmining.view_member_dashboard",
            ]
        )
        self.client.force_login(operator)
        response = self.client.get(reverse("moonmining:moons"))
        self.assertContains(response, f'href="{path}"')
        self.assertNotContains(response, f'href="{path}" aria-current="page"')

    def test_dashboard_audience_filter_respects_current_group_memberships(self):
        public = self.add_extraction("Public near", 2)
        private = self.add_extraction("Private near", 2)
        self.add_extraction("Public Private conflict", 2)
        public_id = RefineryAudience.objects.get(name="Public").pk
        private_id = RefineryAudience.objects.get(name="Private").pk
        self.client.force_login(self.member)
        path = reverse("moonmining:member_dashboard")

        response = self.client.get(path)
        self.assertContains(response, "All audiences")
        self.assertNotContains(response, f'<option value="{private_id}">Private')
        response = self.client.get(path, {"audience": private_id})
        self.assertFalse(response.context["page"].object_list)
        self.assertContains(response, "A selected filter is unavailable.")

        self.member.groups.add(self.admins)
        response = self.client.get(path)
        self.assertContains(response, f'<option value="{private_id}">Private')
        self.assertEqual(list(response.context["page"]), [public, private])
        for audience_id, expected in ((public_id, public), (private_id, private)):
            with self.subTest(audience_id=audience_id):
                response = self.client.get(path, {"audience": audience_id})
                self.assertEqual(list(response.context["page"]), [expected])

        self.member.groups.remove(self.admins)
        response = self.client.get(path, {"audience": private_id})
        self.assertFalse(response.context["page"].object_list)

    def test_dashboard_timeframe_narrows_each_tabs_existing_window(self):
        RefineryAudience.objects.filter(name="Public").update(
            future_hours=72, past_hours=72
        )
        self.client.force_login(self.member)
        path = reverse("moonmining:member_dashboard")
        rows_by_tab = {"upcoming": [], "awaiting": [], "fractured": []}
        for hours in (2, 32, 60, 80):
            hours_ago = self.current_time - timedelta(hours=hours)
            rows_by_tab["upcoming"].append(
                self.add_extraction("Public upcoming", hours)
            )
            rows_by_tab["awaiting"].append(
                self.add_extraction(
                    "Public awaiting",
                    -hours,
                    auto_fracture_at=self.current_time + timedelta(hours=3),
                )
            )
            rows_by_tab["fractured"].append(
                self.add_extraction("Public fractured", -85, fractured_at=hours_ago)
            )

        for tab, rows in rows_by_tab.items():
            for timeframe, limit in (
                ("", 4 if tab == "awaiting" else 3),
                ("24", 1),
                ("48", 2),
            ):
                with self.subTest(tab=tab, timeframe=timeframe):
                    response = self.client.get(
                        path, {"view": tab, "timeframe": timeframe}
                    )
                    self.assertEqual(set(response.context["page"]), set(rows[:limit]))

    def test_catch_all_shows_all_enabled_refineries_to_its_group_within_its_window(
        self,
    ):
        RefineryAudience.objects.create(
            name="All refineries for admins",
            name_contains=None,
            group=self.admins,
            future_hours=24,
        )
        public = self.add_extraction("Public near", 2)
        private = self.add_extraction("Private near", 2)
        nationalised = self.add_extraction("Nationalised near", 2)
        unclassified = self.add_extraction("No marker", 10)
        conflict = self.add_extraction("Public Private conflict", 2)
        self.add_extraction("No marker beyond window", 26)
        disabled = self.add_extraction("Disabled owner", 2)
        disabled.refinery.owner = OwnerFactory(is_enabled=False)
        disabled.refinery.save(update_fields=["owner"])
        self.client.force_login(self.member)
        path = reverse("moonmining:member_dashboard")

        response = self.client.get(path)
        self.assertEqual([row.pk for row in response.context["page"]], [public.pk])

        self.member.groups.add(self.admins)
        response = self.client.get(path)
        self.assertEqual(
            {row.pk for row in response.context["page"]},
            {public.pk, private.pk, nationalised.pk, unclassified.pk, conflict.pk},
        )

        self.member.groups.remove(self.admins)
        response = self.client.get(path)
        self.assertEqual([row.pk for row in response.context["page"]], [public.pk])

    def test_view_all_extractions_overrides_audiences_and_horizons(self):
        public = self.add_extraction("Public near", 2)
        private_near = self.add_extraction("Private near", 3)
        private_far = self.add_extraction("Private far", 240)
        unclassified = self.add_extraction("Unclassified", 4)
        nationalised = self.add_extraction("Nationalised far", 48)
        ambiguous = self.add_extraction("Public Private conflict", 5)
        disabled = self.add_extraction("Public disabled owner", 6)
        disabled.refinery.owner = OwnerFactory(is_enabled=False)
        disabled.refinery.save(update_fields=["owner"])
        historical = self.add_extraction(
            "Private old fracture",
            -240,
            fractured_at=self.current_time - timedelta(hours=220),
        )
        self.add_extraction("Private canceled", 2, status=Extraction.Status.CANCELED)
        private_id = RefineryAudience.objects.get(name="Private").pk
        permission = Permission.objects.get(
            content_type__app_label="moonmining", codename="view_all_extractions"
        )
        administrators = Group.objects.create(name="Extraction administrators")
        administrators.permissions.add(permission)

        self.client.force_login(self.member)
        path = reverse("moonmining:member_dashboard")
        self.assertEqual(list(self.client.get(path).context["page"]), [public])

        self.member.groups.add(administrators)
        response = self.client.get(path)
        self.assertContains(response, "All refineries")
        self.assertContains(response, f'<option value="{private_id}">Private')
        self.assertEqual(
            set(response.context["page"]),
            {
                public,
                private_near,
                private_far,
                unclassified,
                nationalised,
                ambiguous,
                disabled,
            },
        )
        response = self.client.get(path, {"view": "fractured"})
        self.assertEqual(list(response.context["page"]), [historical])
        response = self.client.get(path, {"timeframe": "24"})
        self.assertEqual(
            set(response.context["page"]),
            {public, private_near, unclassified, ambiguous, disabled},
        )
        response = self.client.get(path, {"audience": private_id})
        self.assertEqual(list(response.context["page"]), [private_near])

        self.member.groups.remove(administrators)
        self.assertEqual(list(self.client.get(path).context["page"]), [public])
        self.assertFalse(
            self.client.get(path, {"audience": private_id}).context["page"].object_list
        )

        self.member.groups.add(administrators)
        RefineryAudience.objects.all().delete()
        self.assertEqual(self.client.get(path).context["page"].paginator.count, 7)

    def test_dashboard_uses_actual_fracture_time_and_paginates(self):
        self.add_extraction("Public waiting", -1, status=Extraction.Status.READY)
        self.add_extraction(
            "Public confirmed", -30, fractured_at=self.current_time - timedelta(hours=1)
        )
        self.add_extraction(
            "Public expired", -30, fractured_at=self.current_time - timedelta(hours=16)
        )
        self.add_extraction("Public inferred", -4, status=Extraction.Status.COMPLETED)
        scheduled = self.add_extraction("Public upcoming", 1)
        # A row just beyond the first page must stay out of the first response.
        for index in range(25):
            arrival = scheduled.chunk_arrival_at + timedelta(minutes=index + 1)
            Extraction.objects.create(
                refinery=scheduled.refinery,
                started_at=scheduled.started_at + timedelta(minutes=index + 1),
                chunk_arrival_at=arrival,
                auto_fracture_at=arrival + timedelta(hours=3),
                status=Extraction.Status.STARTED,
            )

        self.client.force_login(self.member)
        path = reverse("moonmining:member_dashboard")
        self.assertContains(
            self.client.get(path, {"view": "awaiting"}), "Public waiting"
        )
        response = self.client.get(path, {"view": "fractured"})
        self.assertContains(response, "Public confirmed")
        self.assertNotContains(response, "Public expired")
        self.assertNotContains(response, "Public inferred")
        self.assertEqual(len(self.client.get(path).context["page"]), 25)
        self.assertEqual(len(self.client.get(path, {"page": 2}).context["page"]), 1)

        ore = EveOreTypeFactory(
            name="Xenotime", eve_group__id=EveGroupId.EXCEPTIONAL_MOON_ASTEROIDS
        )
        MoonProductFactory(moon=scheduled.refinery.moon, ore_type=ore, amount=1)
        audience_id = RefineryAudience.objects.get(name="Public").pk
        filters = {
            "audience": audience_id,
            "timeframe": "24",
            "ore": ["rarity-64", ore.pk],
        }
        response = self.client.get(path, filters)
        query = f"audience={audience_id}&amp;timeframe=24&amp;ore=rarity-64&amp;ore={ore.pk}"
        self.assertContains(response, f'href="?view=awaiting&amp;{query}"')
        self.assertContains(response, f'href="?view=upcoming&amp;{query}&amp;page=2"')
        response = self.client.get(path, {**filters, "page": 2})
        self.assertEqual(len(response.context["page"]), 1)
        self.assertContains(response, f'href="?view=upcoming&amp;{query}&amp;page=1"')

    def test_dashboard_ore_filter_matches_any_selected_ore_in_the_displayed_source(
        self,
    ):
        xenotime = EveOreTypeFactory(
            name="Xenotime", eve_group__id=EveGroupId.EXCEPTIONAL_MOON_ASTEROIDS
        )
        monazite = EveOreTypeFactory(
            name="Monazite", eve_group__id=EveGroupId.EXCEPTIONAL_MOON_ASTEROIDS
        )
        bitumens = EveOreTypeFactory(
            name="Bitumens", eve_group__id=EveGroupId.UBIQUITOUS_MOON_ASTEROIDS
        )
        recorded = self.add_extraction("Public recorded", 1)
        surveyed = self.add_extraction("Public surveyed", 2)
        common = self.add_extraction("Public common ore", 3)
        private = self.add_extraction("Private recorded", 4)
        for extraction, ore, volume in (
            (recorded, xenotime, 10),
            (recorded, monazite, 5),
            (surveyed, xenotime, 0),
            (common, bitumens, 10),
            (private, xenotime, 10),
        ):
            ExtractionProductFactory(extraction=extraction, ore_type=ore, volume=volume)
        for extraction, ore in ((recorded, bitumens), (surveyed, monazite)):
            MoonProductFactory(moon=extraction.refinery.moon, ore_type=ore, amount=1)

        self.client.force_login(self.member)
        path = reverse("moonmining:member_dashboard")
        for choices, expected in (
            (["rarity-64"], [recorded, surveyed]),
            ([xenotime.pk], [recorded]),
            ([bitumens.pk], [common]),
            ([xenotime.pk, bitumens.pk], [recorded, common]),
            (["rarity-64", bitumens.pk], [recorded, surveyed, common]),
        ):
            with self.subTest(choices=choices):
                response = self.client.get(path, {"ore": choices})
                self.assertEqual(list(response.context["page"]), expected)
        self.assertContains(
            response, 'value="rarity-64" id="moon-ore-rarity-64" checked'
        )
        self.assertContains(response, "R64 ores</label>")

    def test_dashboard_shows_volume_shares_using_existing_rarity_colors(self):
        extraction = self.add_extraction("Public Harbor", 1)
        self.add_extraction("Public unscanned", 2)
        for name, group, volume in (
            ("Bitumens", EveGroupId.UBIQUITOUS_MOON_ASTEROIDS, 500),
            ("Xenotime", EveGroupId.EXCEPTIONAL_MOON_ASTEROIDS, 300),
            ("Cobaltite", EveGroupId.COMMON_MOON_ASTEROIDS, 0),
        ):
            ore = EveOreTypeFactory(name=name, eve_group__id=group)
            ExtractionProductFactory(extraction=extraction, ore_type=ore, volume=volume)

        self.client.force_login(self.member)
        response = self.client.get(reverse("moonmining:member_dashboard"))

        self.assertEqual(
            response.context["page"][0].ore_distribution,
            [
                {"name": "Bitumens", "color": "primary", "percent": 62.5},
                {"name": "Xenotime", "color": "danger", "percent": 37.5},
            ],
        )
        self.assertContains(
            response, 'class="progress-bar bg-primary" style="flex: 62.5 1 0%;"'
        )
        self.assertContains(
            response, 'class="progress-bar bg-danger" style="flex: 37.5 1 0%;"'
        )
        self.assertContains(response, ">62.5%</strong>")
        self.assertContains(response, ">37.5%</strong>")
        self.assertContains(response, ">Unknown</span>")
        self.assertNotContains(response, "<span>Cobaltite")

    def test_dashboard_prefetches_moon_estimates_for_rows_without_recorded_volumes(
        self,
    ):
        surveyed = self.add_extraction("Public surveyed", 1)
        zero_volume = self.add_extraction("Public zero volume", 2)
        recorded = self.add_extraction("Public recorded", 3)
        unlinked = self.add_extraction("Public unlinked", 4)
        unlinked.refinery.moon = None
        unlinked.refinery.save(update_fields=["moon"])

        bitumens = EveOreTypeFactory(
            name="Bitumens", eve_group__id=EveGroupId.UBIQUITOUS_MOON_ASTEROIDS
        )
        xenotime = EveOreTypeFactory(
            name="Xenotime", eve_group__id=EveGroupId.EXCEPTIONAL_MOON_ASTEROIDS
        )
        for extraction in (surveyed, zero_volume, recorded):
            MoonProductFactory(
                moon=extraction.refinery.moon, ore_type=bitumens, amount=0.375
            )
            MoonProductFactory(
                moon=extraction.refinery.moon, ore_type=xenotime, amount=0.125
            )
        ExtractionProductFactory(extraction=zero_volume, ore_type=bitumens, volume=0)
        ExtractionProductFactory(extraction=recorded, ore_type=xenotime, volume=10)

        self.client.force_login(self.member)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(reverse("moonmining:member_dashboard"))

        for extraction in response.context["page"][:2]:
            self.assertTrue(extraction.ore_distribution_estimated)
            self.assertEqual(
                extraction.ore_distribution,
                [
                    {"name": "Bitumens", "color": "primary", "percent": 75},
                    {"name": "Xenotime", "color": "danger", "percent": 25},
                ],
            )
        recorded_row, unlinked_row = response.context["page"][2:]
        self.assertFalse(recorded_row.ore_distribution_estimated)
        self.assertEqual(
            recorded_row.ore_distribution,
            [{"name": "Xenotime", "color": "danger", "percent": 100}],
        )
        self.assertEqual(unlinked_row.ore_distribution, [])
        self.assertContains(response, "Moon composition estimate", count=2)
        self.assertContains(response, ">Unknown</span>", count=1)
        table = connection.ops.quote_name(MoonProduct._meta.db_table)
        self.assertEqual(sum(f"FROM {table}" in query["sql"] for query in queries), 1)

    def test_legacy_routes_and_reports_also_enforce_audiences(self):
        public = self.add_extraction("Public allowed", 2)
        private = self.add_extraction("Private restricted", 2)
        operator = UserMainFactory(
            permissions__=[
                "moonmining.basic_access",
                "moonmining.extractions_access",
                "moonmining.view_all_moons",
                "moonmining.view_moon_ledgers",
                "moonmining.reports_access",
            ]
        )
        path = reverse("moonmining:member_dashboard")
        self.assertEqual(self.client.get(path).status_code, 302)
        self.client.force_login(operator)
        self.assertEqual(self.client.get(path).status_code, 403)

        listing = self.client.get(
            reverse("moonmining:extractions_data", args=["upcoming"])
        )
        self.assertEqual([row["id"] for row in listing.json()], [public.pk])
        for route, pk in (
            ("extraction_details", private.pk),
            ("extraction_ledger", private.pk),
            ("moon_details", private.refinery.moon_id),
        ):
            response = self.client.get(reverse(f"moonmining:{route}", args=[pk]))
            self.assertEqual(response.status_code, 404)
        report = self.client.get(reverse("moonmining:report_owned_value_data"))
        self.assertContains(report, f"/moonmining/moon/{public.refinery.moon_id}")
        self.assertNotContains(report, f"/moonmining/moon/{private.refinery.moon_id}")
        miner = UserMainFactory()
        MiningLedgerRecordFactory(
            refinery=private.refinery, user=miner, day=now().date()
        )
        report_path = reverse("moonmining:report_user_mining_data")
        self.assertEqual(self.client.get(report_path).json(), [])
        operator.groups.add(self.admins)
        self.assertEqual(self.client.get(report_path).json()[0]["id"], miner.pk)

    def test_view_all_extractions_applies_to_legacy_extraction_and_moon_views(self):
        public = self.add_extraction("Public near", 2)
        private = self.add_extraction("Private restricted", 3)
        unclassified = self.add_extraction("No marker", 4)
        operator = UserMainFactory(
            permissions__=[
                "moonmining.basic_access",
                "moonmining.extractions_access",
                "moonmining.view_all_extractions",
                "moonmining.reports_access",
            ]
        )
        self.client.force_login(operator)
        listing = self.client.get(
            reverse("moonmining:extractions_data", args=["upcoming"])
        )
        self.assertEqual(
            {row["id"] for row in listing.json()},
            {public.pk, private.pk, unclassified.pk},
        )
        listing = self.client.get(reverse("moonmining:moons_data", args=["our_moons"]))
        self.assertEqual(
            {int(row[0]) for row in listing.json()["data"]},
            {entry.refinery.moon_id for entry in (public, private, unclassified)},
        )
        for route, pk in (
            ("extraction_details", private.pk),
            ("moon_details", private.refinery.moon_id),
        ):
            self.assertEqual(
                self.client.get(reverse(f"moonmining:{route}", args=[pk])).status_code,
                200,
            )
        ledger_path = reverse("moonmining:extraction_ledger", args=[private.pk])
        self.assertEqual(self.client.get(ledger_path).status_code, 302)
        operator.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="moonmining", codename="view_moon_ledgers"
            )
        )
        self.assertEqual(self.client.get(ledger_path).status_code, 200)

        report = self.client.get(reverse("moonmining:report_owned_value_data"))
        self.assertContains(report, f"/moonmining/moon/{public.refinery.moon_id}")
        self.assertNotContains(report, f"/moonmining/moon/{private.refinery.moon_id}")

    def test_view_all_extractions_alone_does_not_open_extraction_views(self):
        user = UserMainFactory(permissions__=["moonmining.view_all_extractions"])
        self.client.force_login(user)
        self.assertEqual(
            self.client.get(reverse("moonmining:member_dashboard")).status_code, 403
        )
        self.assertEqual(
            self.client.get(reverse("moonmining:extractions")).status_code, 302
        )

    def test_ledger_totals_query_count_does_not_grow_with_completed_extractions(self):
        operator = UserMainFactory(
            permissions__=["moonmining.basic_access", "moonmining.extractions_access"]
        )
        request = RequestFactory().get("/")
        request.user = operator
        operator.has_perm("moonmining.basic_access")

        first = self.add_extraction(
            "Public older", -200, status=Extraction.Status.COMPLETED
        )
        ledger = MiningLedgerRecordFactory(
            refinery=first.refinery, day=first.chunk_arrival_at.date()
        )
        ore = ledger.ore_type
        ExtractionProductFactory(extraction=first, ore_type=ore, volume=100)
        for offset in (3, 10):
            MiningLedgerRecordFactory(
                refinery=first.refinery,
                ore_type=ore,
                quantity=ledger.quantity,
                day=ledger.day + timedelta(days=offset),
            )
        with CaptureQueriesContext(connection) as initial_queries:
            result = extractions.extractions_data(request, "past")
        self.assertContains(result, f'"mined_value": {2 * ledger.quantity * ore.price}')

        second = self.add_extraction(
            "Public past also", -250, status=Extraction.Status.COMPLETED
        )
        MiningLedgerRecordFactory(
            refinery=second.refinery, day=second.chunk_arrival_at.date()
        )
        with CaptureQueriesContext(connection) as more_queries:
            extractions.extractions_data(request, "past")
        self.assertEqual(len(initial_queries), len(more_queries))
