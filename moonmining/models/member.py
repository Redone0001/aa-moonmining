"""Saved refinery audiences and Discord delivery records."""

import re

from django import VERSION as DJANGO_VERSION
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, RegexValidator
from django.db import models
from django.utils.translation import gettext_lazy as _

validate_discord_webhook_url = RegexValidator(
    regex=r"\Ahttps://discord\.com/api/(?:v[0-9]+/)?webhooks/[0-9]+/[A-Za-z0-9_-]+\Z",
    message=_("Enter an HTTPS Discord incoming webhook URL."),
)


def parse_discord_role_ids(value: str) -> list[str]:
    """Return unique Discord role IDs in the order entered."""
    role_ids = list(dict.fromkeys(value.replace(",", " ").split()))
    if any(
        not re.fullmatch(r"[1-9][0-9]{0,19}", role_id) or int(role_id) >= 2**64
        for role_id in role_ids
    ):
        raise ValidationError(_("Enter numeric Discord role IDs only."))
    # Each mention adds four markup characters, plus a space between mentions.
    if len(role_ids) > 100 or sum(len(role_id) + 5 for role_id in role_ids) - 1 > 2000:
        raise ValidationError(_("Too many role IDs for one Discord message."))
    return role_ids


class RefineryAudience(models.Model):
    """A refinery name rule and its dashboard and alert settings."""

    name = models.CharField(max_length=100, unique=True)
    name_contains = models.CharField(
        max_length=150,
        unique=True,
        null=True,
        blank=True,
        default="",
        help_text=(
            "Case-insensitive text in the refinery name. "
            "Enter * to show every refinery from an enabled owner to the selected group."
        ),
    )
    group = models.ForeignKey(
        "auth.Group",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        help_text="Leave blank to share with all members who can access the page.",
    )
    future_hours = models.PositiveSmallIntegerField(
        default=168, validators=[MaxValueValidator(8760)]
    )
    past_hours = models.PositiveSmallIntegerField(
        default=72, validators=[MaxValueValidator(8760)]
    )
    webhook_key = models.SlugField(
        blank=True,
        editable=False,
        help_text="Legacy destination key in MOONMINING_DISCORD_WEBHOOKS.",
    )
    webhook_url = models.CharField(
        max_length=255, blank=True, validators=[validate_discord_webhook_url]
    )
    discord_role_ids = models.CharField(
        _("Discord role IDs"),
        blank=True,
        max_length=2000,
        help_text=_(
            "Enter role IDs separated by commas or spaces, or one per line. "
            "Leave blank to send without pings."
        ),
    )
    notify_finished = models.BooleanField(
        "Notify when the chunk arrives", default=False
    )
    notify_laser_fired = models.BooleanField("Notify on manual fracture", default=False)
    notify_auto_fracture = models.BooleanField(
        "Notify on automatic fracture", default=False
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.CheckConstraint(
                name="moonmining_catch_all_group",
                **{
                    "condition" if DJANGO_VERSION >= (5, 1) else "check": (
                        models.Q(name_contains__isnull=False)
                        | models.Q(group__isnull=False)
                    )
                },
            ),
        ]

    def __str__(self):
        return self.name

    @property
    def is_catch_all(self) -> bool:
        """Return whether the audience grants catch-all refinery visibility."""
        return self.name_contains is None

    @property
    def alert_webhook_url(self) -> str:
        """Use the saved URL or the configured destination for a legacy key."""
        if self.webhook_url or not self.webhook_key:
            return self.webhook_url
        legacy_webhooks = getattr(settings, "MOONMINING_DISCORD_WEBHOOKS", {}) or {}
        return legacy_webhooks.get(self.webhook_key, "")


class DiscordAlertDelivery(models.Model):
    """Record a delivery claim before making a Discord request."""

    class Status(models.TextChoices):  # pylint: disable=too-many-ancestors
        """The current outcome of a webhook delivery."""

        SENDING = "sending", "Sending"
        SENT = "sent", "Sent"
        RETRY = "retry", "Waiting to retry"
        FAILED = "failed", "Failed"

    notification = models.OneToOneField(
        "Notification", on_delete=models.CASCADE, related_name="discord_alert"
    )
    status = models.CharField(
        max_length=8, choices=Status.choices, default=Status.SENDING
    )
    attempts = models.PositiveSmallIntegerField(default=1)
    retry_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
