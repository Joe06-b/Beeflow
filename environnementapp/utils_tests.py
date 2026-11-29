"""Outils partagés par les tests du module Environnement.

Le projet intégré remplace le modèle utilisateur de Django par
UtilisateursApp.Utilisateur, qui impose des champs supplémentaires
(date de naissance, e-mail et téléphone uniques, rôle...). Ce helper
complète ces champs uniquement s'ils existent sur le modèle actif :
les tests fonctionnent ainsi avec le User par défaut comme avec le
modèle personnalisé, sans dépendre d'un autre module.
"""

from datetime import date
from itertools import count

from django.contrib.auth import get_user_model

_compteur = count(1)


def creer_utilisateur(username, password, is_staff=False, **champs):
    """Crée un utilisateur de test valide pour le modèle utilisateur actif."""
    modele = get_user_model()
    noms_champs = {champ.name for champ in modele._meta.get_fields()}
    numero = next(_compteur)

    valeurs_par_defaut = {
        "email": f"{username}@beeflow.test",
        "date_naissance": date(1990, 1, 1),
        "telephone": f"+216{numero:08d}",
        "sexe": "homme",
        "role": "admin" if is_staff else "apiculteur",
    }
    for nom, valeur in valeurs_par_defaut.items():
        if nom in noms_champs:
            champs.setdefault(nom, valeur)

    return modele.objects.create_user(
        username=username,
        password=password,
        is_staff=is_staff,
        **champs,
    )
