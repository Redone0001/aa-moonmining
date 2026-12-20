"""Server-side refinery visibility shared by the dashboard and alert worker."""

from django.conf import settings
from django.db.models import Q

from moonmining.models import Refinery, RefineryAudience


def configured_audiences(*, for_alerts=False):
    """Load matching rules or the subset that can route Discord alerts."""
    rules = RefineryAudience.objects.all()
    if for_alerts:
        rules = rules.filter(name_contains__isnull=False)
    else:
        rules = rules.defer("webhook_url", "discord_role_ids")
    return [rule for rule in rules if rule.is_catch_all or rule.name_contains.strip()]


def audience_refineries(audience, audiences):
    """Return refineries matched by this visibility or alert rule."""
    refineries = Refinery.objects.filter(owner__is_enabled=True)
    if audience.is_catch_all:
        return refineries if audience.group_id is not None else refineries.none()

    other_matches = Q(pk__in=[])
    for other in audiences:
        if other.pk != audience.pk and not other.is_catch_all:
            other_matches |= Q(name__icontains=other.name_contains)
    return refineries.filter(name__icontains=audience.name_contains).exclude(
        other_matches
    )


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


def extraction_refinery_scope(user, lookup="refinery_id", *, include_unowned=False):
    """Apply the extraction visibility override to operational extraction views."""
    if user.has_perms(
        ["moonmining.extractions_access", "moonmining.view_all_extractions"]
    ):
        return Q()
    return legacy_refinery_scope(user, lookup, include_unowned=include_unowned)
