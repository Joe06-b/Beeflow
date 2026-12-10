import csv
import random
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from rucheapp.models import EtatPredit, RaceAbeilles, TypeRuche


DATASET_PATH = Path(__file__).resolve().parent / "data" / "ruches_synthetiques.csv"

CAPACITES_PAR_TYPE = {
    TypeRuche.DADANT: 50_000,
    TypeRuche.LANGSTROTH: 50_000,
    TypeRuche.WARRE: 40_000,
    TypeRuche.KENYANE: 30_000,
    TypeRuche.TRADITIONNELLE: 30_000,
    TypeRuche.AUTRE: 50_000,
}

CSV_COLUMNS = (
    "code_ruche",
    "type_ruche",
    "race_abeilles",
    "date_installation",
    "presence_reine",
    "nombre_abeilles",
    "anciennete_jours",
    "etat_ruche",
)


def _etat_synthetique(type_ruche, presence_reine, nombre_abeilles, anciennete_jours, rng):
    """Produit une cible plausible pour l'apprentissage, sans utiliser etat_predit."""
    capacite = CAPACITES_PAR_TYPE[type_ruche]
    occupation = nombre_abeilles / capacite
    risque = 0

    if not presence_reine:
        risque += 4
    if occupation < 0.20 or occupation > 1.45:
        risque += 4
    elif occupation < 0.35 or occupation > 1.10:
        risque += 2
    elif 0.50 <= occupation <= 0.95:
        risque -= 1

    if anciennete_jours > 2_500:
        risque += 2
    elif anciennete_jours > 1_800:
        risque += 1

    if risque >= 4:
        etat = EtatPredit.RISQUE_ELEVE
    elif risque >= 2:
        etat = EtatPredit.A_SURVEILLER
    else:
        etat = EtatPredit.BON

    # Un petit bruit rend le jeu moins artificiellement parfait.
    if rng.random() < 0.06:
        voisins = {
            EtatPredit.BON: [EtatPredit.A_SURVEILLER],
            EtatPredit.A_SURVEILLER: [EtatPredit.BON, EtatPredit.RISQUE_ELEVE],
            EtatPredit.RISQUE_ELEVE: [EtatPredit.A_SURVEILLER],
        }
        etat = rng.choice(voisins[etat])
    return str(etat)


def generer_dataset_synthetique(
    chemin=DATASET_PATH,
    taille=1_800,
    graine=42,
    date_reference=None,
):
    """Genere un CSV equilibre entre les trois classes et retourne son chemin."""
    if taille < 300:
        raise ValueError("La taille du jeu doit etre superieure ou egale a 300 lignes.")

    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    rng = random.Random(graine)
    date_reference = date_reference or date.today()
    classes = list(EtatPredit.values)
    quota_base, reste = divmod(taille, len(classes))
    quotas = {
        classe: quota_base + (1 if index < reste else 0)
        for index, classe in enumerate(classes)
    }
    compteurs = Counter()
    lignes = []

    while len(lignes) < taille:
        type_ruche = rng.choice(TypeRuche.values)
        race = rng.choice(RaceAbeilles.values)
        presence_reine = rng.random() < 0.82
        population = rng.randint(3_000, 95_000)
        anciennete = rng.randint(30, 3_200)
        etat = _etat_synthetique(
            type_ruche,
            presence_reine,
            population,
            anciennete,
            rng,
        )
        if compteurs[etat] >= quotas[etat]:
            continue

        index = len(lignes) + 1
        lignes.append(
            {
                "code_ruche": f"FAKE-{index:04d}",
                "type_ruche": type_ruche,
                "race_abeilles": race,
                "date_installation": (date_reference - timedelta(days=anciennete)).isoformat(),
                "presence_reine": int(presence_reine),
                "nombre_abeilles": population,
                "anciennete_jours": anciennete,
                "etat_ruche": etat,
            }
        )
        compteurs[etat] += 1

    rng.shuffle(lignes)
    with chemin.open("w", newline="", encoding="utf-8") as fichier:
        writer = csv.DictWriter(fichier, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(lignes)
    return chemin

