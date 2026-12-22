"""Keep refinery and notification links stable when AA renumbers corporations."""

from django.db import migrations, models


def copy_corporations(apps, schema_editor):
    Owner = apps.get_model("moonmining", "Owner")
    Owner.objects.using(schema_editor.connection.alias).update(
        corporation_id=models.F("pk")
    )


class Migration(migrations.Migration):
    dependencies = [
        ("moonmining", "0012_view_all_extractions"),
    ]

    operations = [
        # Keep every existing owner PK, including gaps. AA 6 rewrites direct
        # corporation FKs but cannot follow a PK through to its child rows.
        migrations.AlterField(
            model_name="owner",
            name="corporation",
            field=models.AutoField(
                db_column="corporation_id", primary_key=True, serialize=False
            ),
        ),
        migrations.RenameField(
            model_name="owner", old_name="corporation", new_name="id"
        ),
        migrations.AlterField(
            model_name="owner",
            name="id",
            field=models.AutoField(
                auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
            ),
        ),
        migrations.AddField(
            model_name="owner",
            name="corporation",
            field=models.OneToOneField(
                null=True,
                on_delete=models.CASCADE,
                related_name="+",
                to="eveonline.evecorporationinfo",
            ),
        ),
        migrations.RunPython(copy_corporations),
        migrations.AlterField(
            model_name="owner",
            name="corporation",
            field=models.OneToOneField(
                on_delete=models.CASCADE,
                related_name="+",
                to="eveonline.evecorporationinfo",
            ),
        ),
    ]
