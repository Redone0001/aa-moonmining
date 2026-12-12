from datetime import timedelta
from unittest.mock import Mock, patch

import requests

from django.contrib.auth.models import Group
from django.test import TestCase, override_settings
from django.utils.timezone import now

from moonmining.discord_alerts import deliver_alerts
from moonmining.models import (
    DiscordAlertDelivery,
    Notification,
    NotificationType,
    RefineryAudience,
)
from moonmining.tests.testdata.factories import OwnerFactory, RefineryFactory

PUBLIC_WEBHOOK = "https://discord.com/api/webhooks/100/test_public"
PRIVATE_WEBHOOK = "https://discord.com/api/webhooks/200/test_private"


@override_settings(
    MOONMINING_DISCORD_WEBHOOKS={"public": PRIVATE_WEBHOOK, "private": PRIVATE_WEBHOOK}
)
class TestDiscordAlerts(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = OwnerFactory()
        cls.public = RefineryFactory(name="Athanor Public", owner=cls.owner, moon=None)
        cls.private = RefineryFactory(
            name="Athanor Private", owner=cls.owner, moon=None
        )
        cls.ambiguous = RefineryFactory(
            name="Athanor Public Private", owner=cls.owner, moon=None
        )
        cls.nationalised = RefineryFactory(
            name="Athanor Nationalised", owner=cls.owner, moon=None
        )
        cls.unknown = RefineryFactory(
            name="Athanor Unknown", owner=cls.owner, moon=None
        )
        RefineryAudience.objects.create(
            name="Public",
            name_contains="Public",
            webhook_key="public",
            webhook_url=PUBLIC_WEBHOOK,
            notify_finished=True,
            notify_laser_fired=True,
        )
        RefineryAudience.objects.create(
            name="Private",
            name_contains="Private",
            webhook_key="private",
            group=Group.objects.create(name="Mining admins"),
            notify_auto_fracture=True,
        )
        RefineryAudience.objects.create(
            name="Nationalised",
            name_contains="Nationalised",
            group=Group.objects.create(name="Nationalised miners"),
            notify_auto_fracture=True,
        )

    def event(self, refinery, event_type, age_minutes=1, **kwargs):
        return Notification.objects.create(
            owner=kwargs.pop("owner", self.owner),
            notification_id=Notification.objects.count() + 1,
            details=kwargs.pop("details", {"structureID": str(refinery.pk)}),
            notif_type=event_type,
            timestamp=now() - timedelta(minutes=age_minutes),
            last_updated=now(),
            **kwargs,
        )

    @patch(
        "moonmining.discord_alerts.requests.post", return_value=Mock(status_code=200)
    )
    def test_routes_only_enabled_recent_events_to_their_own_audience(self, post):
        role_ids = ["123456789012345678", "987654321098765432"]
        RefineryAudience.objects.filter(name="Public").update(
            discord_role_ids="\n".join(role_ids)
        )
        RefineryAudience.objects.create(
            name="All refineries for admins",
            name_contains=None,
            group=Group.objects.create(name="Catch-all admins"),
            webhook_url=PRIVATE_WEBHOOK,
            notify_auto_fracture=True,
        )
        finished = NotificationType.MOONMINING_EXTRACTION_FINISHED
        laser = NotificationType.MOONMINING_LASER_FIRED
        auto = NotificationType.MOONMINING_AUTOMATIC_FRACTURE
        self.event(self.public, finished)
        self.event(self.public, laser)
        self.event(self.private, auto)
        self.event(self.private, finished)
        self.event(self.ambiguous, auto)
        self.event(self.unknown, auto)
        self.event(self.nationalised, auto)
        self.event(self.public, laser, age_minutes=61)
        self.event(self.private, auto, details={"structureID": None})
        self.event(self.public, laser, owner=OwnerFactory())

        deliver_alerts()
        deliver_alerts()
        calls = post.call_args_list
        self.assertEqual(
            [call.args[0] for call in calls],
            [PUBLIC_WEBHOOK, PUBLIC_WEBHOOK, PRIVATE_WEBHOOK],
        )
        self.assertIn(
            "ready to fracture", calls[0].kwargs["json"]["embeds"][0]["title"]
        )
        self.assertIn("Laser fired", calls[1].kwargs["json"]["embeds"][0]["title"])
        self.assertIn(
            "Automatic fracture", calls[2].kwargs["json"]["embeds"][0]["title"]
        )
        for call in calls[:2]:
            payload = call.kwargs["json"]
            self.assertEqual(
                payload["content"], "<@&123456789012345678> <@&987654321098765432>"
            )
            self.assertEqual(
                payload["allowed_mentions"], {"parse": [], "roles": role_ids}
            )
        self.assertEqual(calls[2].kwargs["json"]["allowed_mentions"], {"parse": []})
        self.assertNotIn("content", calls[2].kwargs["json"])
        self.assertEqual(DiscordAlertDelivery.objects.filter(status="sent").count(), 3)

    @patch("moonmining.discord_alerts.requests.post")
    def test_role_changes_are_applied_to_the_next_alert_in_a_batch(self, post):
        first_id = "123456789012345678"
        second_id = "987654321098765432"
        audience = RefineryAudience.objects.filter(name="Public")
        audience.update(discord_role_ids=first_id)
        event_type = NotificationType.MOONMINING_LASER_FIRED
        self.event(self.public, event_type, age_minutes=2)
        self.event(self.public, event_type)

        def change_role(*args, **kwargs):
            audience.update(discord_role_ids=second_id)
            return Mock(status_code=200)

        post.side_effect = change_role
        deliver_alerts()

        self.assertEqual(
            [
                call.kwargs["json"]["allowed_mentions"]["roles"]
                for call in post.call_args_list
            ],
            [[first_id], [second_id]],
        )

    @patch(
        "moonmining.discord_alerts.requests.post", return_value=Mock(status_code=200)
    )
    def test_invalid_stored_role_ids_send_embed_without_pings(self, post):
        RefineryAudience.objects.filter(name="Private").update(
            discord_role_ids="123456789012345678, @here"
        )
        self.event(self.private, NotificationType.MOONMINING_AUTOMATIC_FRACTURE)

        with self.assertLogs("moonmining.discord_alerts", level="WARNING"):
            deliver_alerts()

        post.assert_called_once()
        self.assertEqual(
            post.call_args.kwargs["json"]["allowed_mentions"], {"parse": []}
        )
        self.assertNotIn("content", post.call_args.kwargs["json"])

    @patch("moonmining.discord_alerts.requests.post")
    def test_retries_rate_limits_and_prevents_replay_after_unconfirmed_send(self, post):
        post.side_effect = [
            Mock(status_code=429, headers={"Retry-After": "12.5"}),
            Mock(status_code=200),
            requests.Timeout(),
        ]
        event = self.event(self.public, NotificationType.MOONMINING_LASER_FIRED)
        deliver_alerts()
        deliver_alerts()
        post.assert_called_once()
        delivery = DiscordAlertDelivery.objects.get(notification=event)
        self.assertEqual(delivery.status, DiscordAlertDelivery.Status.RETRY)

        DiscordAlertDelivery.objects.filter(pk=delivery.pk).update(retry_at=now())
        deliver_alerts()
        delivery.refresh_from_db()
        self.assertEqual(delivery.status, DiscordAlertDelivery.Status.SENT)
        self.assertEqual(delivery.attempts, 2)

        uncertain = self.event(self.public, NotificationType.MOONMINING_LASER_FIRED)
        deliver_alerts()
        deliver_alerts()
        self.assertEqual(post.call_count, 3)
        self.assertEqual(
            uncertain.discord_alert.status, DiscordAlertDelivery.Status.FAILED
        )

    @patch("moonmining.discord_alerts.requests.post")
    def test_refinery_renamed_during_a_batch_is_not_sent_to_its_old_audience(
        self, post
    ):
        next_refinery = RefineryFactory(
            name="Second Public", owner=self.owner, moon=None
        )
        event_type = NotificationType.MOONMINING_LASER_FIRED
        self.event(self.public, event_type, age_minutes=2)
        self.event(next_refinery, event_type)

        def rename_next_refinery(*args, **kwargs):
            next_refinery.name = "Second Private"
            next_refinery.save(update_fields=["name"])
            return Mock(status_code=200)

        post.side_effect = rename_next_refinery
        deliver_alerts()
        post.assert_called_once()

    @override_settings(MOONMINING_DISCORD_WEBHOOKS={})
    @patch("moonmining.discord_alerts.requests.post")
    def test_saved_webhook_routes_alerts_and_rechecks_rotations_mid_batch(self, post):
        event_type = NotificationType.MOONMINING_LASER_FIRED
        self.event(self.public, event_type, age_minutes=2)
        pending = self.event(self.public, event_type)
        replacement = "https://discord.com/api/webhooks/300/test_replacement"

        def rotate_webhook(*args, **kwargs):
            RefineryAudience.objects.filter(name="Public").update(
                webhook_url=replacement
            )
            return Mock(status_code=200)

        post.side_effect = rotate_webhook
        deliver_alerts()
        post.assert_called_once()
        self.assertEqual(post.call_args.args[0], PUBLIC_WEBHOOK)
        self.assertFalse(
            DiscordAlertDelivery.objects.filter(notification=pending).exists()
        )

        deliver_alerts()
        self.assertEqual(post.call_count, 2)
        self.assertEqual(post.call_args.args[0], replacement)
