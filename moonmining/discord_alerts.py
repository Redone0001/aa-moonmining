"""Forward stored Moon Mining events using the current refinery audiences."""

import logging
import math
from datetime import timedelta
from http import HTTPStatus

import requests

from django.core.exceptions import ValidationError
from django.db.models import F, Q
from django.utils.timezone import now

from moonmining.audiences import audience_refineries, configured_audiences
from moonmining.models import DiscordAlertDelivery, Notification, NotificationType
from moonmining.models.member import (
    parse_discord_role_ids,
    validate_discord_webhook_url,
)

logger = logging.getLogger(__name__)

ALERT_MAX_AGE = timedelta(hours=1)
MAX_ATTEMPTS = 3
EVENTS = {
    NotificationType.MOONMINING_EXTRACTION_FINISHED: (
        "notify_finished",
        "Moon chunk ready to fracture",
        0xD69D35,
    ),
    NotificationType.MOONMINING_LASER_FIRED: (
        "notify_laser_fired",
        "Moon belt spawned · Laser fired",
        0x2D9D78,
    ),
    NotificationType.MOONMINING_AUTOMATIC_FRACTURE: (
        "notify_auto_fracture",
        "Moon belt spawned · Automatic fracture",
        0x2D9D78,
    ),
}


def deliver_alerts():
    """Read recent events and send only the types enabled for their refineries."""
    targets, enabled_events = _configured_targets()
    if not targets:
        return

    current_time = now()
    notifications = Notification.objects.filter(
        Q(discord_alert__isnull=True)
        | Q(
            discord_alert__status=DiscordAlertDelivery.Status.RETRY,
            discord_alert__retry_at__lte=current_time,
        ),
        notif_type__in=enabled_events,
        timestamp__range=(current_time - ALERT_MAX_AGE, current_time),
    ).order_by("timestamp", "pk")
    rate_limited_webhooks = set()
    for notification in notifications.iterator(chunk_size=200):
        structure_id = _structure_id(notification.details)
        if structure_id not in targets:
            continue
        audience, webhook, event_types = targets[structure_id]
        if (
            notification.notif_type not in event_types
            or webhook in rate_limited_webhooks
        ):
            continue
        target = _current_target(notification, structure_id, audience, webhook)
        if target is None:
            continue
        refinery, role_ids = target
        if _deliver(notification, refinery, webhook, role_ids):
            rate_limited_webhooks.add(webhook)


def _configured_targets():
    audiences = configured_audiences(for_alerts=True)
    targets = {}
    enabled_events = set()
    for audience in audiences:
        event_types = {
            event for event, (flag, _, _) in EVENTS.items() if getattr(audience, flag)
        }
        if not event_types:
            continue
        webhook = audience.alert_webhook_url
        if not webhook:
            continue
        try:
            validate_discord_webhook_url(webhook)
        except ValidationError:
            logger.warning(
                "Invalid Discord webhook for refinery audience %s",
                audience.pk,
            )
            continue
        refinery_ids = audience_refineries(audience, audiences).values_list(
            "pk", flat=True
        )
        for refinery_id in refinery_ids:
            targets[refinery_id] = (audience, webhook, event_types)
        enabled_events.update(event_types)
    return targets, enabled_events


def _current_target(notification, structure_id, expected_audience, webhook):
    # A previous delivery may have taken long enough for a rename or rule change.
    audiences = configured_audiences(for_alerts=True)
    audience = next(
        (rule for rule in audiences if rule.pk == expected_audience.pk), None
    )
    flag, _, _ = EVENTS[notification.notif_type]
    if (
        audience is None
        or audience.alert_webhook_url != webhook
        or audience.group_id != expected_audience.group_id
        or not getattr(audience, flag)
    ):
        return None
    refinery = (
        audience_refineries(audience, audiences)
        .filter(pk=structure_id, owner_id=notification.owner_id)
        .select_related("moon__eve_moon")
        .first()
    )
    return (refinery, audience.discord_role_ids) if refinery is not None else None


def _structure_id(details):
    value = details.get("structureID") if isinstance(details, dict) else None
    if not isinstance(value, (int, str)) or isinstance(value, bool):
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _claim(notification):
    delivery, created = DiscordAlertDelivery.objects.get_or_create(
        notification=notification
    )
    if created:
        return delivery
    current_time = now()
    claimed = DiscordAlertDelivery.objects.filter(
        pk=delivery.pk,
        status=DiscordAlertDelivery.Status.RETRY,
        retry_at__lte=current_time,
        attempts__lt=MAX_ATTEMPTS,
    ).update(
        status=DiscordAlertDelivery.Status.SENDING,
        retry_at=None,
        attempts=F("attempts") + 1,
        updated_at=current_time,
    )
    if claimed:
        delivery.refresh_from_db()
        return delivery
    return None


def _deliver(notification, refinery, webhook, configured_role_ids):
    """Return whether Discord rate-limited the destination."""
    delivery = _claim(notification)
    if delivery is None:
        return False

    _, title, color = EVENTS[notification.notif_type]
    fields = [{"name": "Refinery", "value": refinery.name}]
    if refinery.moon_id:
        fields.append({"name": "Moon", "value": refinery.moon.eve_moon.name})
    payload = {
        "allowed_mentions": {"parse": []},
        "embeds": [
            {
                "title": title,
                "color": color,
                "timestamp": notification.timestamp.isoformat(),
                "fields": fields,
            }
        ],
    }
    try:
        role_ids = parse_discord_role_ids(configured_role_ids)
    except ValidationError:
        logger.warning("Ignoring invalid Discord role IDs for refinery %s", refinery.pk)
    else:
        if role_ids:
            payload["content"] = " ".join(f"<@&{role_id}>" for role_id in role_ids)
            payload["allowed_mentions"]["roles"] = role_ids

    status = DiscordAlertDelivery.Status
    delivery.status = status.FAILED
    rate_limited = False
    try:
        response = requests.post(
            webhook,
            params={"wait": "true"},
            json=payload,
            timeout=(3, 10),
            allow_redirects=False,
        )
    except requests.RequestException:
        logger.warning(
            "Delivery could not be confirmed for mining notification %s",
            notification.pk,
        )
    else:
        if response.status_code in (HTTPStatus.OK, HTTPStatus.NO_CONTENT):
            delivery.status = status.SENT
        elif response.status_code == HTTPStatus.TOO_MANY_REQUESTS:
            rate_limited = True
            if delivery.attempts < MAX_ATTEMPTS:
                delivery.status = status.RETRY
                delivery.retry_at = now() + timedelta(seconds=_retry_delay(response))
        else:
            logger.warning(
                "Discord returned HTTP %s for mining notification %s",
                response.status_code,
                notification.pk,
            )
    delivery.save(update_fields=["status", "retry_at", "updated_at"])
    return rate_limited


def _retry_delay(response):
    try:
        seconds = float(response.headers.get("Retry-After", 60))
    except (TypeError, ValueError):
        return 60
    if not math.isfinite(seconds):
        return 60
    return max(1, min(seconds, ALERT_MAX_AGE.total_seconds()))
