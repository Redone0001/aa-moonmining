"""Forms."""

from collections import defaultdict

from django import forms
from django.http import QueryDict
from django.utils.translation import gettext_lazy as _

from moonmining.models import EveOreType, OreRarityClass, RefineryAudience
from moonmining.models.member import (
    parse_discord_role_ids,
    validate_discord_webhook_url,
)


class MoonScanForm(forms.Form):
    """A form for moon scanning."""

    scan = forms.CharField(widget=forms.Textarea)


class MemberDashboardFilters(forms.Form):
    """Validate filters against visible audiences and the local EVE ore catalog."""

    audience = forms.ChoiceField(
        label=_("Audience"),
        required=False,
        widget=forms.Select(attrs={"class": "form-select form-select-sm"}),
    )
    timeframe = forms.TypedChoiceField(
        label=_("Timeframe"),
        required=False,
        choices=[("", _("Max")), ("24", _("24h")), ("48", _("48h"))],
        coerce=int,
        empty_value=None,
        widget=forms.Select(attrs={"class": "form-select form-select-sm"}),
    )
    ore = forms.MultipleChoiceField(required=False)

    def __init__(self, data, audiences, *, view_all=False, **kwargs):
        super().__init__(data, **kwargs)
        all_label = _("All refineries") if view_all else _("All audiences")
        self.fields["audience"].choices = [("", all_label)] + [
            (str(audience.pk), audience.name) for audience in audiences
        ]
        self.ore_ids_by_choice = {}
        self.fields["ore"].choices = self._ore_choices()

    def _ore_choices(self):
        by_rarity = defaultdict(list)
        ores = EveOreType.objects.order_by("name", "pk").values_list(
            "pk", "name", "eve_group_id"
        )
        for ore_id, name, group_id in ores:
            by_rarity[OreRarityClass.from_eve_group_id(group_id)].append((ore_id, name))

        groups = []
        for rarity, members in sorted(by_rarity.items(), reverse=True):
            group_key = f"rarity-{rarity.value}"
            group_label = (
                _("R%(rarity)s ores") % {"rarity": rarity.value}
                if rarity
                else _("Other ores")
            )
            self.ore_ids_by_choice[group_key] = {ore_id for ore_id, _ in members}
            choices = [(group_key, group_label)]
            for ore_id, name in members:
                self.ore_ids_by_choice[str(ore_id)] = {ore_id}
                choices.append((str(ore_id), name))
            groups.append((group_label, choices))
        return groups

    def selected_ore_ids(self):
        """Expand selected groups and individual ores into a single set of IDs."""
        return set().union(
            *(
                self.ore_ids_by_choice[choice]
                for choice in self.cleaned_data.get("ore", [])
            )
        )

    def query_string(self):
        """Preserve validated filter choices in tab and pagination links."""
        query = QueryDict(mutable=True)
        for field in ("audience", "timeframe"):
            if value := self.cleaned_data.get(field):
                query[field] = value
        query.setlist("ore", self.cleaned_data.get("ore", []))
        return query.urlencode()


class RefineryAudienceAdminForm(forms.ModelForm):
    """Allow admins to replace or remove a webhook without displaying its token."""

    new_webhook_url = forms.CharField(
        label=_("Discord webhook URL"),
        max_length=255,
        required=False,
        validators=[validate_discord_webhook_url],
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text=_("Leave blank to keep the current destination."),
    )
    remove_webhook = forms.BooleanField(
        label=_("Remove webhook"),
        required=False,
        help_text=_("Stop sending Discord alerts for this audience."),
    )

    class Meta:
        model = RefineryAudience
        fields = (
            "name",
            "name_contains",
            "group",
            "future_hours",
            "past_hours",
            "discord_role_ids",
            "notify_finished",
            "notify_laser_fired",
            "notify_auto_fracture",
        )
        widgets = {"discord_role_ids": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "name_contains" in self.fields:
            self.fields["name_contains"].required = True
            if self.instance.pk and self.instance.is_catch_all:
                self.initial["name_contains"] = "*"

    def clean_name_contains(self):
        """Store the catch-all separately from pre-existing literal asterisks."""
        marker = self.cleaned_data["name_contains"]
        if marker == "*" and self.instance.name_contains != "*":
            return None
        return marker

    def clean_discord_role_ids(self):
        """Store role IDs one per line for easy editing."""
        return "\n".join(parse_discord_role_ids(self.cleaned_data["discord_role_ids"]))

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("new_webhook_url") and cleaned_data.get("remove_webhook"):
            self.add_error(
                "remove_webhook", _("Choose whether to replace or remove the webhook.")
            )
        if "name_contains" in cleaned_data and cleaned_data["name_contains"] is None:
            self._validate_catch_all(cleaned_data)
        return cleaned_data

    def _validate_catch_all(self, cleaned_data):
        if not cleaned_data.get("group"):
            self.add_error("group", _("Choose an Auth group for a catch-all rule."))
        if any(
            cleaned_data.get(field)
            for field in (
                "notify_finished",
                "notify_laser_fired",
                "notify_auto_fracture",
            )
        ):
            self.add_error(
                None, _("Clear the Discord event choices for a catch-all rule.")
            )
        existing_destination = self.instance.webhook_url or self.instance.webhook_key
        if cleaned_data.get("new_webhook_url") or (
            existing_destination and not cleaned_data.get("remove_webhook")
        ):
            self.add_error(
                "new_webhook_url", _("Remove the webhook for a catch-all rule.")
            )
        if cleaned_data.get("discord_role_ids"):
            self.add_error(
                "discord_role_ids",
                _("Clear the Discord role IDs for a catch-all rule."),
            )

    def save(self, commit=True):
        url = self.cleaned_data["new_webhook_url"]
        if url or self.cleaned_data["remove_webhook"]:
            self.instance.webhook_url = url
            self.instance.webhook_key = ""
        return super().save(commit=commit)
