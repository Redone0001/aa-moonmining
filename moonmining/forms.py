"""Forms."""

from django import forms
from django.utils.translation import gettext_lazy as _

from moonmining.models import RefineryAudience
from moonmining.models.member import validate_discord_webhook_url


class MoonScanForm(forms.Form):
    """A form for moon scanning."""

    scan = forms.CharField(widget=forms.Textarea)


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
            "notify_finished",
            "notify_laser_fired",
            "notify_auto_fracture",
        )

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("new_webhook_url") and cleaned_data.get("remove_webhook"):
            self.add_error(
                "remove_webhook", _("Choose whether to replace or remove the webhook.")
            )
        return cleaned_data

    def save(self, commit=True):
        url = self.cleaned_data["new_webhook_url"]
        if url or self.cleaned_data["remove_webhook"]:
            self.instance.webhook_url = url
            self.instance.webhook_key = ""
        return super().save(commit=commit)
