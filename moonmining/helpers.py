"""Helpers."""

import datetime as dt
from collections import defaultdict
from typing import List

from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import models
from django.utils.html import format_html
from django.utils.text import slugify
from esi.exceptions import HTTPError
from eveuniverse.models import EveEntity

from allianceauth.notifications import notify

from moonmining.app_settings import APP_UTILS_NOTIFY_THROTTLED_TIMEOUT


class BootstrapStyleBS5(models.TextChoices):
    """Bootstrap colours used for badges and buttons."""

    DEFAULT = "secondary"
    PRIMARY = "primary"
    SUCCESS = "success"
    INFO = "info"
    WARNING = "warning"
    DANGER = "danger"


def link_html(url, label):
    """Link to the solar system map in a new tab."""
    return format_html('<a href="{}" target="_blank" rel="noopener">{}</a>', url, label)


def notify_admins(*, message, title, level="info"):
    """Send an Alliance Auth notification to each administrator."""
    for user in User.objects.filter(is_superuser=True):
        notify(user, title=title, message=message, level=level)


def notify_admins_throttled(*, message_id, message, title, level):
    """Limit repeated ESI failure notifications for the same refinery."""
    key = f"moonmining:alert:{slugify(message_id)}"
    if cache.add(key, True, timeout=APP_UTILS_NOTIFY_THROTTLED_TIMEOUT):
        notify_admins(message=message, title=title, level=level)


class EnumToDict:
    """Adds ability to an Enum class to be converted to a ordinary dict.

    This e.g. allows using Enums in Django templates.
    """

    @classmethod
    def to_dict(cls) -> dict:
        """Convert this enum to dict."""
        return {k: elem.value for k, elem in cls.__members__.items()}


# pylint: disable = redefined-builtin
def eve_entity_get_or_create_esi_safe(id):
    """Get or Create EveEntity with given ID safely and return it. Else return None."""
    if id:
        try:
            entity, _ = EveEntity.objects.get_or_create_esi(id=id)
            return entity
        except HTTPError:
            pass
    return None


def round_seconds(obj: dt.datetime) -> dt.datetime:
    """Return copy rounded to full seconds."""
    if obj.microsecond >= 500_000:
        obj += dt.timedelta(seconds=1)
    return obj.replace(microsecond=0)


def user_perms_lookup(user: User, selected_permissions: List[str]) -> dict:
    """Create a lookup for user permissions.

    Allows to create a perms object in Javascript
    that looks like it's namesake in templates.
    """
    all_permissions = user.get_all_permissions()
    user_perms = defaultdict(dict)
    for permission in selected_permissions:
        app_name, perm_name = permission.split(".")
        user_perms[app_name][perm_name] = permission in all_permissions
    return user_perms


def bootstrap5_label_html(text: str, label: str = "default") -> str:
    """Return HTML for a Bootstrap 5 label."""
    return format_html('<span class="badge text-bg-{}">{}</span>', label, text)
