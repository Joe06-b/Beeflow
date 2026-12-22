"""Comparaisons de zones et préparation de l'apprentissage des préférences.

Le juge compare deux zones et choisit la plus favorable. Chaque jugement est
une copie immuable (ComparaisonZones) : critères au moment du jugement, UUID
des zones, pseudonyme du juge (aucune donnée personnelle).

Contrôles de cohérence : toutes les PAS_CONTROLE comparaisons initiales, une
paire déjà jugée est reposée, affichée dans l'ordre inverse. Les contrôles
servent uniquement à mesurer la cohérence du juge ; ils sont EXCLUS des
données d'entraînement.

Apprentissage : le modèle expert reste la méthode active. Aucun modèle n'est
entraîné tant que les données sont insuffisantes, et l'algorithme
d'apprentissage n'est pas activé à cette étape (validation requise).
"""

import math
import random
import secrets
import uuid
from itertools import combinations

from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from ..models import ChoixComparaison, ComparaisonZones, Environnement
from . import climat as climat_service
from .evaluation import ORDRE_CRITERES, VERSION_CRITERES, noter_criteres
from .service_evaluation import entrees_zone

CLE_JUGE = "env_comparaison_juge"
CLE_SESSION = "env_comparaison_session"
CLE_EN_COURS = "env_comparaison_en_cours"
SEL_PSEUDONYME = "environnementapp.comparaisons.juge"

PAS_CONTROLE = 5          # un contrôle après chaque série de 5 jugements initiaux
MAX_CONTROLES = 5         # par session
# Conditions MINIMALES (validées) avant toute tentative d'entraînement.
# Ce sont des minimums, pas une garantie de qualité du modèle appris.
MIN_JUGEMENTS_ENTRAINEMENT = 30
MIN_ZONES_DISTINCTES = 8
MIN_JUGES_DISTINCTS = 2
MIN_TAUX_ACCORD = 0.70
# Nombre minimal de contrôles pour que le taux d'accord soit exploitable.
# PROVISOIRE (à valider) : 6 = ce que produisent 30 jugements initiaux avec
# un contrôle toutes les PAS_CONTROLE comparaisons.
MIN_CONTROLES = MIN_JUGEMENTS_ENTRAINEMENT // PAS_CONTROLE

FORMAT_SNAPSHOT = "pref-json-2"   # v2 : sans session, dates sans heure
REGLE_SELECTION = "dernier_jugement_initial_par_juge_et_paire"


# ---------------------------------------------------------------------------
# Juge et session (pseudonymes, stockés dans la session du navigateur)
# ---------------------------------------------------------------------------

def pseudonyme_juge(session, utilisateur=None):
    """Pseudonyme du juge, sans donnée personnelle.

    Utilisateur connecté : pseudonyme STABLE dérivé de son identifiant par
    HMAC (clé secrète du projet) — non réversible sans la clé, et identique
    d'une session à l'autre, ce qui permet de compter les juges distincts.
    Sinon : pseudonyme aléatoire propre à la session du navigateur.
    """
    if utilisateur is not None and getattr(utilisateur, "is_authenticated", False):
        empreinte = salted_hmac(SEL_PSEUDONYME, str(utilisateur.pk)).hexdigest()
        session[CLE_JUGE] = f"J-{empreinte[:12]}"
    elif not session.get(CLE_JUGE):
        session[CLE_JUGE] = f"J-{secrets.token_hex(3)}"
    return session[CLE_JUGE]


def session_comparaison(session, nouvelle=False):
    if nouvelle or not session.get(CLE_SESSION):
        session[CLE_SESSION] = str(uuid.uuid4())
        session.pop(CLE_EN_COURS, None)
    return uuid.UUID(session[CLE_SESSION])


# ---------------------------------------------------------------------------
# Copie des critères au moment du jugement
# ---------------------------------------------------------------------------

def snapshot_criteres(zone, references):
    """Notes (0 à 1, ou None) et valeurs de chaque critère, à cet instant."""
    entrees, _ = entrees_zone(zone, references)
    criteres = noter_criteres(entrees)
    return {
        "notes": {n: criteres[n]["note"] for n in ORDRE_CRITERES},
        "valeurs": {n: criteres[n]["valeur"] for n in ORDRE_CRITERES},
    }


# ---------------------------------------------------------------------------
# Choix de la paire à présenter
# ---------------------------------------------------------------------------

def prochaine_paire(juge, session_id, zones=None, aleatoire=None):
    """Paire à présenter : dict {gauche, droite, controle_de} ou None.

    `gauche`/`droite` sont des idZone dans l'ordre d'AFFICHAGE.
    """
    aleatoire = aleatoire or random.Random()
    jugements = list(
        ComparaisonZones.objects.filter(juge=juge, session=session_id).order_by("cree_le", "id")
    )
    initiaux = [j for j in jugements if not j.est_controle]
    controles = {j.controle_de_id for j in jugements if j.est_controle}

    # Contrôle : une paire déjà jugée, reposée dans l'ordre inverse.
    if len(controles) < MAX_CONTROLES and len(initiaux) // PAS_CONTROLE > len(controles):
        a_controler = [j for j in initiaux if j.pk not in controles
                       and j.zone_a_id is not None and j.zone_b_id is not None]
        if a_controler:
            initial = a_controler[0]
            # Affiché à l'inverse de la présentation initiale.
            if initial.affichage_inverse:
                gauche, droite = initial.zone_a_id, initial.zone_b_id
            else:
                gauche, droite = initial.zone_b_id, initial.zone_a_id
            return {"gauche": gauche, "droite": droite, "controle_de": str(initial.uuid)}

    if zones is None:
        zones = list(Environnement.objects.only("idZone", "uuidZone"))
    deja = {(j.zone_a_uuid, j.zone_b_uuid) for j in initiaux}
    paires = [
        (a, b) for a, b in (sorted(p, key=lambda z: z.uuidZone) for p in combinations(zones, 2))
        if (a.uuidZone, b.uuidZone) not in deja
    ]
    if not paires:
        return None
    a, b = aleatoire.choice(paires)
    if aleatoire.random() < 0.5:
        a, b = b, a
    return {"gauche": a.pk, "droite": b.pk, "controle_de": None}


# ---------------------------------------------------------------------------
# Enregistrement d'un jugement
# ---------------------------------------------------------------------------

def enregistrer_jugement(zone_gauche, zone_droite, choix_affiche, juge, session_id,
                         controle_de=None, references=None):
    """Enregistre un jugement dans l'ordre fixe (UUID A < UUID B).

    `choix_affiche` : « gauche », « droite » ou « equivalent » (ce que le juge
    a cliqué). Retourne la ComparaisonZones créée.
    """
    if zone_gauche.pk == zone_droite.pk:
        raise ValueError("Une zone ne peut pas être comparée à elle-même.")
    if choix_affiche not in ("gauche", "droite", "equivalent"):
        raise ValueError("Choix inconnu.")
    if references is None:
        references = climat_service.references_actives()

    a, b = sorted([zone_gauche, zone_droite], key=lambda z: z.uuidZone)
    affichage_inverse = zone_gauche.pk != a.pk
    if choix_affiche == "equivalent":
        choix = ChoixComparaison.EQUIVALENT
    else:
        choisie = zone_gauche if choix_affiche == "gauche" else zone_droite
        choix = ChoixComparaison.A if choisie.pk == a.pk else ChoixComparaison.B

    with transaction.atomic():
        return ComparaisonZones.objects.create(
            zone_a=a, zone_b=b,
            zone_a_uuid=a.uuidZone, zone_b_uuid=b.uuidZone,
            zone_a_ref=a.pk, zone_b_ref=b.pk,
            zone_a_nom=a.nomZone, zone_b_nom=b.nomZone,
            zone_a_latitude=a.latitude, zone_a_longitude=a.longitude,
            zone_b_latitude=b.latitude, zone_b_longitude=b.longitude,
            criteres_a=snapshot_criteres(a, references),
            criteres_b=snapshot_criteres(b, references),
            version_criteres=VERSION_CRITERES,
            choix=choix,
            affichage_inverse=affichage_inverse,
            juge=juge,
            session=session_id,
            est_controle=controle_de is not None,
            controle_de=controle_de,
        )


# ---------------------------------------------------------------------------
# Données d'entraînement, cohérence et état de l'apprentissage
# ---------------------------------------------------------------------------

def jugements_entrainement():
    """Jugements utilisables : initiaux uniquement (contrôles EXCLUS), le plus
    récent par (juge, paire). Retourne (retenus, exclus)."""
    retenus, exclus = {}, []
    for j in ComparaisonZones.objects.filter(est_controle=False).order_by("cree_le", "id"):
        cle = (j.juge, j.zone_a_uuid, j.zone_b_uuid)
        if cle in retenus:
            exclus.append(retenus[cle])
        retenus[cle] = j
    return list(retenus.values()), exclus


def coherence_juges():
    """Accord entre chaque contrôle et son jugement initial (k sur n), avec
    l'intervalle de Wilson à 95 % pour juger de la précision du taux."""
    controles = list(
        ComparaisonZones.objects.filter(est_controle=True).select_related("controle_de")
    )
    accords = sum(1 for c in controles if c.choix == c.controle_de.choix)
    n = len(controles)
    taux = accords / n if n else None
    return {"accords": accords, "controles": n, "taux": taux,
            "intervalle_95": intervalle_wilson(accords, n)}


def intervalle_wilson(k, n, z=1.96):
    """Intervalle de confiance de Wilson d'une proportion k/n (None si n = 0)."""
    if not n:
        return None
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    demi = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (round(max(0.0, centre - demi), 3), round(min(1.0, centre + demi), 3))


def etat_apprentissage():
    """Où en est l'apprentissage ? Chaque condition minimale est évaluée
    séparément ; une seule condition manquante bloque l'entraînement.
    La méthode active reste l'experte (aucune activation automatique)."""
    retenus, _ = jugements_entrainement()
    zones = {u for j in retenus for u in (j.zone_a_uuid, j.zone_b_uuid)}
    juges = {j.juge for j in retenus}
    coherence = coherence_juges()
    taux = coherence["taux"]
    conditions = [
        {"nom": "jugements", "libelle": "Jugements utilisables (contrôles exclus)",
         "valeur": len(retenus), "minimum": MIN_JUGEMENTS_ENTRAINEMENT,
         "ok": len(retenus) >= MIN_JUGEMENTS_ENTRAINEMENT},
        {"nom": "zones", "libelle": "Zones distinctes",
         "valeur": len(zones), "minimum": MIN_ZONES_DISTINCTES,
         "ok": len(zones) >= MIN_ZONES_DISTINCTES},
        {"nom": "juges", "libelle": "Juges distincts",
         "valeur": len(juges), "minimum": MIN_JUGES_DISTINCTS,
         "ok": len(juges) >= MIN_JUGES_DISTINCTS},
        {"nom": "controles", "libelle": "Contrôles de cohérence",
         "valeur": coherence["controles"], "minimum": MIN_CONTROLES,
         "ok": coherence["controles"] >= MIN_CONTROLES},
        {"nom": "accord", "libelle": "Accord aux contrôles",
         "valeur": None if taux is None else round(100 * taux, 1),
         "minimum": round(100 * MIN_TAUX_ACCORD),
         # Taux sans contrôle ou avec trop peu de contrôles : non exploitable.
         "ok": taux is not None and coherence["controles"] >= MIN_CONTROLES
               and taux >= MIN_TAUX_ACCORD},
    ]
    manques = [
        f"{c['libelle']} : {'non mesurable' if c['valeur'] is None else c['valeur']}"
        f"{' %' if c['nom'] == 'accord' and c['valeur'] is not None else ''}"
        f" (minimum {c['minimum']}{' %' if c['nom'] == 'accord' else ''})"
        for c in conditions if not c["ok"]
    ]
    return {
        "jugements": len(retenus),
        "zones": len(zones),
        "juges": len(juges),
        "controles": coherence["controles"],
        "accords": coherence["accords"],
        "taux_accord": taux,
        "intervalle_accord_95": coherence["intervalle_95"],
        "conditions": conditions,
        "donnees_suffisantes": not manques,
        "manques": manques,
        "methode_active": "experte",
    }


def construire_snapshot_preferences():
    """Snapshot JSON « pref-json-1 » des données d'entraînement (sans écriture).

    Contient uniquement des notes, des UUID de zones et des pseudonymes
    (J1, J2…) : aucun nom de zone, aucune coordonnée, aucun identifiant de juge,
    aucun identifiant de session ; les dates sont réduites au jour.
    La validation se fera zone par zone (« une zone écartée à la fois ») :
    les jugements d'évaluation sont ceux qui contiennent la zone écartée,
    jamais utilisés pour l'entraînement du même pli.
    """
    from ..models import empreinte_json

    retenus, exclus = jugements_entrainement()
    retenus.sort(key=lambda j: (str(j.zone_a_uuid), str(j.zone_b_uuid), j.cree_le, str(j.uuid)))
    controles = list(
        ComparaisonZones.objects.filter(est_controle=True)
        .select_related("controle_de").order_by("cree_le", "id")
    )
    juges, etats, index_etats = {}, {}, {}

    def juge(nom):
        return juges.setdefault(nom, f"J{len(juges) + 1}")

    def etat(zone_uuid, criteres):
        notes = [None if criteres["notes"].get(n) is None else round(criteres["notes"][n], 6)
                 for n in ORDRE_CRITERES]
        cle = (str(zone_uuid), tuple(notes))
        if cle not in index_etats:
            index_etats[cle] = f"e{len(index_etats) + 1}"
            etats[index_etats[cle]] = {"zone": str(zone_uuid), "s": notes}
        return index_etats[cle]

    def empreinte(j):
        return empreinte_json({
            "uuid": str(j.uuid), "a": str(j.zone_a_uuid), "b": str(j.zone_b_uuid),
            "choix": j.choix, "criteres_a": j.criteres_a, "criteres_b": j.criteres_b,
            "version": j.version_criteres, "controle": j.est_controle,
            "controle_de": str(j.controle_de.uuid) if j.controle_de_id else None,
        })

    return {
        "format": FORMAT_SNAPSHOT,
        "version_criteres": VERSION_CRITERES,
        "ordre_criteres": list(ORDRE_CRITERES),
        "regle_selection": REGLE_SELECTION,
        "validation": {"methode": "une_zone_ecartee_a_la_fois", "unite": "zone"},
        "jugements": [
            {"uuid": str(j.uuid), "empreinte": empreinte(j),
             "juge": juge(j.juge), "date": timezone.localtime(j.cree_le).date().isoformat(),
             "a": etat(j.zone_a_uuid, j.criteres_a), "b": etat(j.zone_b_uuid, j.criteres_b),
             "choix": j.choix, "inverse": j.affichage_inverse}
            for j in retenus
        ],
        "controles": [
            {"uuid": str(c.uuid), "empreinte": empreinte(c),
             "controle_de": str(c.controle_de.uuid), "choix": c.choix,
             "inverse": c.affichage_inverse}
            for c in controles
        ],
        "exclus": [{"uuid": str(j.uuid), "motif": "remplace_par_jugement_plus_recent"}
                   for j in exclus],
        "etats": etats,
    }


def entrainer_preferences():
    """Point d'entrée de l'apprentissage. Ne crée AUCUN modèle à cette étape.

    - Données insuffisantes : rien n'est entraîné, le modèle expert reste actif.
    - Données suffisantes : l'algorithme (Bradley-Terry contraint, validation
      « une zone écartée à la fois ») n'est pas encore activé ; il le sera
      après validation.
    """
    etat = etat_apprentissage()
    if not etat["donnees_suffisantes"]:
        return {"entraine": False, "motif": "donnees_insuffisantes", "etat": etat}
    return {"entraine": False, "motif": "algorithme_non_active", "etat": etat}
