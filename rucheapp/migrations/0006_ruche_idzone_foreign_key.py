import django.db.models.deletion
from django.db import migrations, models


def nettoyer_ids_zone_orphelins(apps, schema_editor):
    Ruche = apps.get_model("rucheapp", "Ruche")
    Environnement = apps.get_model("environnementapp", "Environnement")
    ids_valides = Environnement.objects.values_list("pk", flat=True)
    (
        Ruche.objects.exclude(idZone__isnull=True)
        .exclude(idZone__in=ids_valides)
        .update(idZone=None)
    )


class Migration(migrations.Migration):
    dependencies = [
        ("environnementapp", "0001_initial"),
        ("rucheapp", "0005_ruche_user_foreign_key"),
    ]

    operations = [
        migrations.RunPython(
            nettoyer_ids_zone_orphelins,
            migrations.RunPython.noop,
        ),
        migrations.AlterField(
            model_name="ruche",
            name="idZone",
            field=models.ForeignKey(
                blank=True,
                db_column="idZone",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="ruches",
                to="environnementapp.environnement",
                verbose_name="Zone environnementale",
            ),
        ),
    ]
