"""The member extraction dashboard."""

from datetime import timedelta
from math import inf
from sys import float_info

from django.contrib.auth.decorators import login_required, permission_required
from django.core.paginator import Paginator
from django.db.models import Exists, OuterRef, Prefetch, Q, prefetch_related_objects
from django.shortcuts import render
from django.utils.timezone import now
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from moonmining.audiences import (
    audience_refineries,
    configured_audiences,
    user_audiences,
)
from moonmining.forms import MemberDashboardFilters
from moonmining.models import Extraction, ExtractionProduct, MoonProduct

TABS = {
    "upcoming": _("Upcoming"),
    "awaiting": _("Awaiting fracture"),
    "fractured": _("Recently fractured"),
}


def ore_distribution(products, *, amount_field="volume"):
    """Calculate relative ore shares from volumes or moon composition fractions."""
    amounts = []
    for product in products:
        amount = getattr(product, amount_field)
        if 0 < amount < inf:
            amounts.append((product.ore_type, amount))
    total = sum(amount for _, amount in amounts)
    return [
        {
            "name": ore_type.name,
            "color": ore_type.rarity_class.bootstrap_style.value,
            "percent": amount / total * 100,
        }
        for ore_type, amount in amounts
    ]


def _load_ore_distributions(extractions):
    needs_estimate = []
    for extraction in extractions:
        extraction.ore_distribution = ore_distribution(extraction.dashboard_products)
        extraction.ore_distribution_estimated = False
        if not extraction.ore_distribution and extraction.refinery.moon_id:
            needs_estimate.append(extraction)

    prefetch_related_objects(
        needs_estimate,
        Prefetch(
            "refinery__moon__products",
            queryset=MoonProduct.objects.select_related("ore_type").order_by(
                "ore_type__name"
            ),
            to_attr="dashboard_moon_products",
        ),
    )
    for extraction in needs_estimate:
        extraction.ore_distribution = ore_distribution(
            extraction.refinery.moon.dashboard_moon_products, amount_field="amount"
        )
        extraction.ore_distribution_estimated = bool(extraction.ore_distribution)


def dashboard_extractions(audiences, allowed, tab, current_time, *, view_all=False):
    """Apply each audience's time window only to its own refineries."""
    scope = Q()
    if not view_all:
        scope = Q(pk__in=[])
        for audience in allowed:
            refineries = audience_refineries(audience, audiences).values("pk")
            if tab == "fractured":
                window = Q(
                    fractured_at__gte=current_time
                    - timedelta(hours=audience.past_hours)
                )
            elif tab == "awaiting":
                window = Q(
                    auto_fracture_at__lte=current_time
                    + timedelta(hours=audience.future_hours)
                )
            else:
                window = Q(
                    chunk_arrival_at__lte=current_time
                    + timedelta(hours=audience.future_hours)
                )
            scope |= Q(refinery_id__in=refineries) & window

    extractions = Extraction.objects.filter(scope).exclude(
        status=Extraction.Status.CANCELED
    )
    if tab == "fractured":
        return extractions.filter(fractured_at__lte=current_time).order_by(
            "-fractured_at", "pk"
        )

    scheduled = extractions.filter(fractured_at__isnull=True, canceled_at__isnull=True)
    if tab == "awaiting":
        return scheduled.filter(
            chunk_arrival_at__lt=current_time, auto_fracture_at__gte=current_time
        ).order_by("auto_fracture_at", "pk")
    return scheduled.filter(chunk_arrival_at__gte=current_time).order_by(
        "chunk_arrival_at", "pk"
    )


def _filter_extractions(queryset, filters, tab, current_time):
    if hours := filters.cleaned_data["timeframe"]:
        window = timedelta(hours=hours)
        if tab == "upcoming":
            queryset = queryset.filter(chunk_arrival_at__lte=current_time + window)
        elif tab == "awaiting":
            queryset = queryset.filter(chunk_arrival_at__gte=current_time - window)
        else:
            queryset = queryset.filter(fractured_at__gte=current_time - window)

    if ore_ids := filters.selected_ore_ids():
        # Match the ore source used by the distribution bar.
        recorded = ExtractionProduct.objects.filter(
            extraction_id=OuterRef("pk"), volume__gt=0, volume__lte=float_info.max
        )
        matching_scan = MoonProduct.objects.filter(
            moon_id=OuterRef("refinery__moon_id"),
            amount__gt=0,
            amount__lte=float_info.max,
            ore_type_id__in=ore_ids,
        )
        queryset = queryset.filter(
            Exists(recorded.filter(ore_type_id__in=ore_ids))
            | (~Exists(recorded) & Exists(matching_scan))
        )
    return queryset


@login_required
@permission_required("moonmining.view_member_dashboard", raise_exception=True)
@require_safe
@never_cache
def dashboard(request):
    """Render a bounded page using data already stored by the extraction sync."""
    tab = request.GET.get("view", "upcoming")
    if tab not in TABS:
        tab = "upcoming"
    current_time = now()
    view_all = request.user.has_perm("moonmining.view_all_extractions")
    if view_all:
        audiences = allowed = configured_audiences()
    else:
        audiences, allowed = user_audiences(request.user)
    filters = MemberDashboardFilters(request.GET, allowed, view_all=view_all)
    queryset = Extraction.objects.none()
    if filters.is_valid():
        if audience_id := filters.cleaned_data["audience"]:
            allowed = [rule for rule in allowed if str(rule.pk) == audience_id]
        queryset = _filter_extractions(
            dashboard_extractions(
                audiences,
                allowed,
                tab,
                current_time,
                view_all=view_all and not audience_id,
            ),
            filters,
            tab,
            current_time,
        )
    queryset = queryset.select_related(
        "refinery", "refinery__moon__eve_moon"
    ).prefetch_related(
        Prefetch(
            "products",
            queryset=ExtractionProduct.objects.select_related("ore_type").order_by(
                "ore_type__name"
            ),
            to_attr="dashboard_products",
        )
    )
    page = Paginator(queryset, 25).get_page(request.GET.get("page"))
    _load_ore_distributions(page)
    return render(
        request,
        "moonmining/member_dashboard.html",
        {
            "tab": tab,
            "tabs": TABS,
            "page": page,
            "filters": filters,
            "filter_query": filters.query_string(),
            "selected_ores": filters.cleaned_data.get("ore", []),
        },
    )
