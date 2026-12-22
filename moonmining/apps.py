from django.apps import AppConfig
from django.core.management import CommandError
from django.db.models.signals import pre_migrate

from moonmining import __version__


class MoonMiningConfig(AppConfig):
    default_auto_field = "django.db.models.AutoField"
    name = "moonmining"
    label = "moonmining"
    verbose_name = f"Moon Mining v{__version__}"

    def ready(self):
        pre_migrate.connect(check_owner_migration_order, sender=self)


def check_owner_migration_order(*, apps, plan, using, **kwargs):
    """Stop before AA 6 changes a legacy Owner PK and orphans its children."""
    for migration, backwards in plan:
        if backwards:
            continue
        key = migration.app_label, migration.name
        if key == ("moonmining", "0013_stable_owner_key"):
            return
        if key == ("eveonline", "0027_change_pk"):
            try:
                owner = apps.get_model("moonmining", "Owner")
            except LookupError:  # Fresh installation.
                return
            if (
                owner._meta.pk.name == "corporation"
                and owner.objects.using(using).exists()
            ):
                raise CommandError(
                    "Before upgrading corporation keys, run "
                    "'python manage.py migrate moonmining 0013' to preserve refinery "
                    "and notification links. Then run migrate again."
                )
            return
