import datetime as dt

from django.core.cache import cache
from django.test import TestCase, tag

from allianceauth.notifications.models import Notification
from app_utils.testdata_factories import UserFactory, UserMainFactory

from moonmining import helpers


class TestRoundDatetime(TestCase):
    def test_should_round_up(self):
        # given
        my_dt = dt.datetime(2021, 4, 6, 20, 15, 0, 567000)
        # when/then
        self.assertEqual(
            dt.datetime(2021, 4, 6, 20, 15, 1), helpers.round_seconds(my_dt)
        )

    def test_should_round_down(self):
        # given
        my_dt = dt.datetime(2021, 4, 6, 20, 15, 0, 267000)
        # when/then
        self.assertEqual(
            dt.datetime(2021, 4, 6, 20, 15, 0), helpers.round_seconds(my_dt)
        )

    def test_should_do_nothing(self):
        # given
        my_dt = dt.datetime(2021, 4, 6, 20, 15, 0)
        # when/then
        self.assertEqual(
            dt.datetime(2021, 4, 6, 20, 15, 0), helpers.round_seconds(my_dt)
        )


# FIXME: enable for parallel tests
@tag("exclude-parallel")
class TestUserPermLookup(TestCase):
    def test_should_return_lookup(self):
        # given
        user = UserMainFactory(permissions__=["moonmining.extractions_access"])

        # when
        result = helpers.user_perms_lookup(
            user, ["moonmining.extractions_access", "moonmining.view_all_moons"]
        )

        # then
        excepted = {
            "moonmining": {
                "extractions_access": True,
                "view_all_moons": False,
            }
        }
        self.assertDictEqual(result, excepted)


class TestAdminNotifications(TestCase):
    def test_throttled_notifications_are_per_refinery_and_admin_only(self):
        admin = UserFactory(is_superuser=True)
        UserFactory()
        self.addCleanup(
            cache.delete_many, ["moonmining:alert:test-1", "moonmining:alert:test-2"]
        )
        for refinery in (1, 1, 2):
            helpers.notify_admins_throttled(
                message_id=f"test-{refinery}",
                title="Refinery error",
                message="ESI failed",
                level="warning",
            )
        self.assertEqual(
            list(
                Notification.objects.filter(title="Refinery error").values_list(
                    "user_id", flat=True
                )
            ),
            [admin.pk, admin.pk],
        )
