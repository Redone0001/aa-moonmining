"""Saved refinery audiences and Discord delivery records."""

from django.core.validators import MaxValueValidator
from django.db import models


class RefineryAudience(models.Model):
    """A refinery name rule and its dashboard and alert settings."""

    name = models.CharField(max_length=100, unique=True)
    name_contains = models.CharField(
        max_length=150,
        unique=True,
        help_text=(
            "Case-insensitive text in the refinery name. "
            "Multiple matches hide the refinery."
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
        blank=True, help_text="Destination key in MOONMINING_DISCORD_WEBHOOKS."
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

    def __str__(self):
        return self.name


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
