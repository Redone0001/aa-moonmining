"""The AA 6 corporation PK migration only remaps direct foreign keys."""

from django.apps import apps
from django.core.management import CommandError
from django.db import connection, migrations
from django.db.migrations.loader import MigrationLoader
from django.test import TestCase

from app_utils.testdata_factories import EveCorporationInfoFactory

from moonmining.apps import check_owner_migration_order
from moonmining.models import Owner
from moonmining.tests.testdata.factories import MoonNotificationFactory, RefineryFactory


class TestOwnerMigration(TestCase):
    def test_remapping_the_corporation_preserves_child_references(self):
        refinery = RefineryFactory()
        notification = MoonNotificationFactory(refinery=refinery)
        owner_pk = refinery.owner_id
        new_corp = EveCorporationInfoFactory()
        Owner.objects.filter(pk=owner_pk).update(corporation_id=new_corp.pk)

        refinery.refresh_from_db()
        notification.refresh_from_db()
        self.assertEqual(refinery.owner.pk, owner_pk)
        self.assertEqual(notification.owner.pk, owner_pk)
        self.assertEqual(refinery.owner.corporation, new_corp)
        self.assertEqual(notification.owner.corporation, new_corp)

    def test_upgrade_requires_preparation_only_for_populated_legacy_owners(self):
        loader = MigrationLoader(connection)
        legacy = loader.project_state([("moonmining", "0012_view_all_extractions")])
        change_pk = migrations.Migration("0027_change_pk", "eveonline")
        stabilize = loader.get_migration("moonmining", "0013_stable_owner_key")
        plan = [(change_pk, False)]

        def check(registry, steps):
            check_owner_migration_order(
                apps=registry, plan=steps, using=connection.alias
            )

        check(legacy.apps, plan)
        RefineryFactory()
        with self.assertRaisesMessage(CommandError, "migrate moonmining 0013"):
            check(legacy.apps, plan)
        check(legacy.apps, [(stabilize, False), *plan])
        check(apps, plan)
