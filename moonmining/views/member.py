"""The member extraction dashboard."""

from datetime import timedelta
from math import inf

from django.contrib.auth.decorators import login_required, permission_required
from django.core.paginator import Paginator
from django.db.models import Prefetch, Q, prefetch_related_objects
from django.shortcuts import render
from django.utils.timezone import now
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from moonmining.audiences import audience_refineries, user_audiences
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


def dashboard_extractions(user, tab, current_time):
    """Apply each audience's time window only to its own refineries."""
    audiences, allowed = user_audiences(user)
    scope = Q(pk__in=[])
    for audience in allowed:
        refineries = audience_refineries(audience, audiences).values("pk")
        if tab == "fractured":
            window = Q(
                fractured_at__gte=current_time - timedelta(hours=audience.past_hours)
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


@login_required
@permission_required("moonmining.view_member_dashboard", raise_exception=True)
@require_safe
@never_cache
def dashboard(request):
    """Render a bounded page using data already stored by the extraction sync."""
    tab = request.GET.get("view", "upcoming")
    if tab not in TABS:
        tab = "upcoming"
    queryset = (
        dashboard_extractions(request.user, tab, now())
        .select_related("refinery", "refinery__moon__eve_moon")
        .prefetch_related(
            Prefetch(
                "products",
                queryset=ExtractionProduct.objects.select_related("ore_type").order_by(
                    "ore_type__name"
                ),
                to_attr="dashboard_products",
            )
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
        },
    )
