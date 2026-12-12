from datetime import timedelta

from django.contrib.auth.models import Group
from django.db import connection
from django.test import RequestFactory, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils.timezone import now

from app_utils.testdata_factories import UserMainFactory

from moonmining.constants import EveGroupId
from moonmining.models import Extraction, RefineryAudience
from moonmining.tests.testdata.factories import (
    EveOreTypeFactory,
    ExtractionFactory,
    ExtractionProductFactory,
    MiningLedgerRecordFactory,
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
        self.assertNotContains(response, "Cobaltite")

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
