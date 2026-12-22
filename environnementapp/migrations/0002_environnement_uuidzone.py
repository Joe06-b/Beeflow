"""Ajout de l'identifiant permanent `uuidZone` aux zones existantes.

Trois temps, pour que chaque zone reçoive un UUID DISTINCT :
1. ajout du champ, vide autorisé et SANS valeur par défaut (sous SQLite : un
   simple ALTER TABLE ADD COLUMN ; une valeur par défaut donnerait le même
   UUID à toutes les lignes existantes) ;
2. remplissage ligne par ligne avec uuid4 ;
3. passage en unique et obligatoire (sous SQLite : reconstruction de la table
   « environnement », mêmes idZone ; la clé étrangère de rucheapp vers
   idZone n'est pas modifiée).

Aucune dépendance vers une autre application.
"""

import uuid

from django.db import migrations, models


def remplir_uuid_zones(apps, schema_editor):
    Environnement = apps.get_model("environnementapp", "Environnement")
    base = schema_editor.connection.alias
    for pk in (
        Environnement.objects.using(base)
        .filter(uuidZone__isnull=True)
        .values_list("pk", flat=True)
    ):
        Environnement.objects.using(base).filter(pk=pk).update(uuidZone=uuid.uuid4())


class Migration(migrations.Migration):

    dependencies = [
        ("environnementapp", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="environnement",
            name="uuidZone",
            field=models.UUIDField(
                editable=False,
                null=True,
                verbose_name="Identifiant permanent (UUID)",
            ),
        ),
        migrations.RunPython(remplir_uuid_zones, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="environnement",
            name="uuidZone",
            field=models.UUIDField(
                default=uuid.uuid4,
                editable=False,
                unique=True,
                verbose_name="Identifiant permanent (UUID)",
            ),
        ),
    ]
