"""Server-side refinery visibility shared by the dashboard and alert worker."""

from django.conf import settings
from django.db.models import Q

from moonmining.models import Refinery, RefineryAudience


def configured_audiences(*, include_webhook_urls=False):
    """Read the current configuration, excluding empty match strings."""
    rules = RefineryAudience.objects.all()
    if not include_webhook_urls:
        rules = rules.defer("webhook_url")
    return [rule for rule in rules if rule.name_contains.strip()]


def audience_refineries(audience, audiences):
    """Return refineries that match exactly this audience's rule."""
    other_matches = Q(pk__in=[])
    for other in audiences:
        if other.pk != audience.pk:
            other_matches |= Q(name__icontains=other.name_contains)
    return Refinery.objects.filter(
        owner__is_enabled=True, name__icontains=audience.name_contains
    ).exclude(other_matches)


def user_audiences(user):
    """Return the saved rules and the subset available to the current user."""
    audiences = configured_audiences()
    group_ids = set(user.groups.values_list("pk", flat=True))
    allowed = [
        rule
        for rule in audiences
        if rule.group_id in group_ids or rule.group_id is None
    ]
    return audiences, allowed


def legacy_refinery_scope(user, lookup="refinery_id", *, include_unowned=False):
    """Filter operational views by audience in addition to their existing permissions."""
    if not getattr(settings, "MOONMINING_ENFORCE_REFINERY_AUDIENCES", True):
        return Q()

    audiences, allowed = user_audiences(user)
    scope = (
        Q(**{f"{lookup}__isnull": True})
        if include_unowned
        else Q(**{f"{lookup}__in": []})
    )
    for audience in allowed:
        refineries = audience_refineries(audience, audiences).values("pk")
        scope |= Q(**{f"{lookup}__in": refineries})
    return scope
