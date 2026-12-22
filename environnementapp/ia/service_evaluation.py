"""Évaluation des zones : enregistrement, historique et lecture (US 5.10).

- Chaque évaluation est une NOUVELLE ligne EvaluationZone (historique conservé).
- Si les entrées d'une zone n'ont pas changé depuis sa dernière évaluation
  (même empreinte, même version de formule), aucune ligne n'est ajoutée.
- `Environnement.scoreQualite` reçoit le dernier score (vide si les données
  sont insuffisantes) : EvaluationZone reste la source de vérité.
- Aucun appel réseau, sauf reformulation Groq explicitement demandée.
"""

import math

from django.db import transaction
from django.db.models import OuterRef, Subquery

from ..models import (
    ClasseEvaluation,
    Environnement,
    EvaluationZone,
    NiveauRisque,
    Ponderation,
    SourceExplication,
    TypeVegetation,
    empreinte_json,
)
from . import climat as climat_service
from . import explication_llm
from .resume_zone import resumer
from .evaluation import (
    LIBELLES,
    ORDRE_CRITERES,
    POIDS_EXPERTS,
    VERSION_CRITERES,
    VERSION_FORMULE,
    evaluer,
    expliquer,
)

# Classes CSS (couleurs de la charte) par classe d'évaluation.
CSS_CLASSES = {
    ClasseEvaluation.TRES_FAVORABLE: "tres-favorable",
    ClasseEvaluation.FAVORABLE: "favorable",
    ClasseEvaluation.MOYENNE: "moyenne",
    ClasseEvaluation.PEU_FAVORABLE: "peu-favorable",
    ClasseEvaluation.DONNEES_INSUFFISANTES: "insuffisante",
}
BADGES_CLASSES = {
    ClasseEvaluation.TRES_FAVORABLE: "is-good",
    ClasseEvaluation.FAVORABLE: "is-good",
    ClasseEvaluation.MOYENNE: "is-warn",
    ClasseEvaluation.PEU_FAVORABLE: "is-bad",
    ClasseEvaluation.DONNEES_INSUFFISANTES: "is-neutral",
}


def entrees_zone(zone, references):
    """Entrées de l'évaluation : relevé saisi + statistiques historiques."""
    donnees_climat = climat_service.donnees_climatiques(zone, references)
    entrees = {
        "zone_uuid": str(zone.uuidZone),
        "niveauFloraison": zone.niveauFloraison or None,
        "typeVegetation": zone.typeVegetation or None,
        "surface": zone.surface,
        "niveauRisque": zone.niveauRisque or None,
        "dateMesure": zone.dateMesure.isoformat() if zone.dateMesure else None,
        "age_releve_jours": zone.anciennete_releve_jours,
        "vol": donnees_climat["vol"],
        "extremes": donnees_climat["extremes"],
    }
    return entrees, donnees_climat["reference"]


def _empreinte_entrees(entrees):
    # L'ancienneté change chaque jour : elle n'invalide pas l'évaluation
    # (la date du relevé, elle, fait partie de l'empreinte).
    return empreinte_json({k: v for k, v in entrees.items() if k != "age_releve_jours"})


def evaluer_zone(zone, references=None, forcer=False, avec_groq=False, derniere=None):
    """Évalue une zone et enregistre le résultat.

    Retourne (evaluation, creee). `creee` vaut False si la dernière
    évaluation est encore à jour (rien n'est écrit).
    """
    if references is None:
        references = climat_service.references_actives()
    entrees, reference = entrees_zone(zone, references)
    empreinte = _empreinte_entrees(entrees)

    if derniere is None:
        derniere = derniere_evaluation(zone)
    if (
        not forcer
        and derniere is not None
        and derniere.version_formule == VERSION_FORMULE
        and derniere.facteurs.get("empreinte_entrees") == empreinte
    ):
        return derniere, False

    resultat = evaluer(entrees)
    explication = expliquer(resultat)
    source_explication = SourceExplication.AUTOMATIQUE
    if avec_groq:
        reformulee = explication_llm.reformuler(explication)
        if reformulee:
            explication, source_explication = reformulee, SourceExplication.GROQ

    with transaction.atomic():
        evaluation = EvaluationZone.objects.create(
            zone=zone,
            modele=None,              # modèle expert : pas de modèle appris
            climat=reference,
            score=resultat.score,
            classe=resultat.classe,
            fiabilite=resultat.fiabilite,
            completude=resultat.completude,
            ponderation=Ponderation.EXPERTE,
            poids_utilises={
                "methode": Ponderation.EXPERTE,
                "poids": dict(POIDS_EXPERTS),
                "poids_evalues": sum(
                    c["poids"] for c in resultat.criteres.values() if c["disponible"]
                ),
            },
            version_formule=VERSION_FORMULE,
            criteres=resultat.criteres,
            facteurs={
                "favorables": resultat.favorables,
                "defavorables": resultat.defavorables,
                "manquants": resultat.manquants,
                "plafond_critique": resultat.plafond_applique,
                "coefficient_fraicheur": resultat.coefficient_fraicheur,
                "version_criteres": VERSION_CRITERES,
                "entrees": entrees,
                "empreinte_entrees": empreinte,
            },
            risques=resultat.risques,
            explication=explication,
            source_explication=source_explication,
        )
        Environnement.objects.filter(pk=zone.pk).update(scoreQualite=resultat.score)
    zone.scoreQualite = resultat.score
    return evaluation, True


def evaluer_toutes_les_zones(forcer=False, avec_groq=False):
    """Évalue toutes les zones. Retourne un résumé (créées, à jour, total)."""
    references = climat_service.references_actives()
    zones = list(Environnement.objects.order_by("idZone"))
    dernieres = dernieres_evaluations(zones)
    creees = 0
    for zone in zones:
        _, creee = evaluer_zone(
            zone, references, forcer=forcer, avec_groq=avec_groq,
            derniere=dernieres.get(zone.pk),
        )
        creees += creee
    return {"total": len(zones), "creees": creees, "a_jour": len(zones) - creees}


def derniere_evaluation(zone):
    return (
        EvaluationZone.objects.filter(zone=zone)
        .order_by("-calculee_le", "-id")
        .first()
    )


def dernieres_evaluations(zones):
    """{idZone: dernière EvaluationZone} en deux requêtes (sans N+1)."""
    ids = [z.pk for z in zones]
    if not ids:
        return {}
    derniere = (
        EvaluationZone.objects.filter(zone=OuterRef("pk"))
        .order_by("-calculee_le", "-id")
        .values("id")[:1]
    )
    ids_eval = (
        Environnement.objects.filter(pk__in=ids)
        .annotate(derniere_id=Subquery(derniere))
        .exclude(derniere_id=None)
        .values_list("derniere_id", flat=True)
    )
    evaluations = EvaluationZone.objects.in_bulk(list(ids_eval))
    return {e.zone_id: e for e in evaluations.values()}


def est_a_jour(evaluation, zone, references):
    if evaluation is None:
        return False
    entrees, _ = entrees_zone(zone, references)
    return (
        evaluation.version_formule == VERSION_FORMULE
        and evaluation.facteurs.get("empreinte_entrees") == _empreinte_entrees(entrees)
    )


def presenter(evaluation):
    """Données d'affichage d'une évaluation (gabarits et carte)."""
    if evaluation is None:
        return None
    criteres = []
    for nom in ORDRE_CRITERES:
        critere = {"nom": nom, **evaluation.criteres.get(nom, {"libelle": LIBELLES[nom]})}
        note = critere.get("note")
        critere["note_pct"] = None if note is None else round(note * 100)
        criteres.append(critere)
    return {
        "id": evaluation.pk,
        "score": evaluation.score,
        "classe": evaluation.classe,
        "classe_libelle": evaluation.get_classe_display(),
        "classe_css": CSS_CLASSES.get(evaluation.classe, "insuffisante"),
        "badge": BADGES_CLASSES.get(evaluation.classe, "is-neutral"),
        "fiabilite": evaluation.fiabilite,
        "completude": evaluation.completude,
        # Score calculé sans tous les critères : il est renormalisé sur les
        # critères disponibles et doit être lu avec la complétude.
        "partielle": evaluation.score is not None and evaluation.completude < 100,
        "ponderation": evaluation.get_ponderation_display(),
        "version_formule": evaluation.version_formule,
        "calculee_le": evaluation.calculee_le,
        "criteres": criteres,
        "favorables": [LIBELLES[n] for n in evaluation.facteurs.get("favorables", [])],
        "defavorables": [LIBELLES[n] for n in evaluation.facteurs.get("defavorables", [])],
        "manquants": [LIBELLES[n] for n in evaluation.facteurs.get("manquants", [])],
        # Noms techniques des critères (résumé de présentation, ia/resume_zone.py).
        "noms_favorables": list(evaluation.facteurs.get("favorables", [])),
        "noms_defavorables": list(evaluation.facteurs.get("defavorables", [])),
        "noms_manquants": list(evaluation.facteurs.get("manquants", [])),
        "coefficient_fraicheur": evaluation.facteurs.get("coefficient_fraicheur"),
        "risques": evaluation.risques,
        # Référence climatique historique utilisée (None si aucune).
        "climat": (
            (evaluation.facteurs.get("entrees") or {}).get("vol")
            or (evaluation.facteurs.get("entrees") or {}).get("extremes")
        ),
        # Référence climatique de chaque critère climatique (sources possiblement différentes).
        "climat_criteres": {
            nom: (evaluation.facteurs.get("entrees") or {}).get(nom)
            for nom in ("vol", "extremes")
        },
        "plafond_critique": evaluation.facteurs.get("plafond_critique", False),
        "explication": evaluation.explication,
        "source_explication": evaluation.get_source_explication_display(),
    }


# ---------------------------------------------------------------------------
# Plan schématique : positions RELATIVES des zones (aucun fond de carte)
# ---------------------------------------------------------------------------
# Chaque zone est un POINT (latitude, longitude) : aucune géométrie n'est
# inventée. L'hexagone est un symbole de TAILLE FIXE, jamais un contour réel.
# Tout ce qui suit est de la présentation : aucun calcul de score ici.

LARGEUR_PLAN = 720
HAUTEUR_PLAN = 500          # hauteur maximale : la hauteur réelle s'adapte aux données
HAUTEUR_MIN_PLAN = 320
MARGE_PLAN = 76
RAYON_FORME = 56            # rayon du cercle circonscrit, identique pour toutes les zones
RAYON_HALO_ECART = 5        # le halo de sélection dépasse l'hexagone de cette distance
RAYON_HALO = RAYON_FORME + RAYON_HALO_ECART
ECART_FORMES = 18           # espace minimal entre deux hexagones (étiquette de classe comprise)
BORD_PLAN = 6
SEUIL_DEPLACEMENT = 3       # au-delà, la position réelle est marquée par un point
BANDE_ECHELLE = 34          # bande sous le plan réservée à l'échelle (aucun hexagone)

# Taille de l'hexagone selon le nombre de zones placées (texte intérieur lisible,
# plan qui reste lisible quand les zones sont nombreuses) : (nombre maximal, rayon).
RAYONS_SELON_NOMBRE = ((12, RAYON_FORME), (24, 44))
RAYON_MINIMAL = 36

# Texte intérieur de l'hexagone, en unités du viewBox pour le rayon de référence
# (mis à l'échelle avec le rayon). Le nom est coupé en 3 lignes au plus.
TAILLE_SCORE, TAILLE_NOM, TAILLE_CLASSE = 20, 12, 10
INTERLIGNE_NOM = 13
MAX_LIGNES_NOM = 3
MARGE_TEXTE = 5             # retrait du texte par rapport aux bords de l'hexagone
# Libellés courts des classes (étiquette sous l'hexagone ; libellé complet ailleurs).
LIBELLES_COURTS = {
    "tres-favorable": "Très favorable",
    "favorable": "Favorable",
    "moyenne": "Moyenne",
    "peu-favorable": "Peu favorable",
    "insuffisante": "Données insuff.",
    "non-evaluee": "Non évaluée",
}
# Largeur relative (× taille de police) des caractères de la police du site
# (Figtree), estimation prudente vérifiée dans le navigateur.
LARGEURS_ETROITES = {c: 0.28 for c in "il.,;:'’|!ıìíîï"} | {c: 0.36 for c in "fjrt()-/ "}
LARGEURS_LARGES = {c: 0.86 for c in "mwMWŒœ"}

# Échelle kilométrique : affichée seulement si elle reste fiable.
KM_PAR_DEGRE = 111.32
# Si un hexagone a dû être écarté de plus de cette distance (unités du plan)
# de sa position réelle, les distances lues entre hexagones ne sont plus
# exactes : l'échelle est alors masquée.
TOLERANCE_ECHELLE = RAYON_FORME / 2
ETENDUE_LAT_MAX_ECHELLE = 5.0   # au-delà, la projection locale déforme les distances
LONGUEURS_ECHELLE_KM = (0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 25, 50, 100, 200, 500, 1000)
LONGUEUR_ECHELLE_MIN, LONGUEUR_ECHELLE_MAX = 50, 160

# Ordre d'affichage des classes (répartition, légende).
ORDRE_CLASSES_PLAN = (
    ("tres-favorable", ClasseEvaluation.TRES_FAVORABLE.label),
    ("favorable", ClasseEvaluation.FAVORABLE.label),
    ("moyenne", ClasseEvaluation.MOYENNE.label),
    ("peu-favorable", ClasseEvaluation.PEU_FAVORABLE.label),
    ("insuffisante", ClasseEvaluation.DONNEES_INSUFFISANTES.label),
    ("non-evaluee", "Non évaluée"),
)


def cadrage_plan(zones):
    """Projection équirectangulaire locale, cadrée au plus près des zones.

    La même échelle s'applique aux deux axes (les positions relatives sont
    conservées) ; la hauteur du plan s'adapte à l'étendue réelle des zones
    pour limiter l'espace vide. Retourne :
    {"positions": {idZone: (x, y)}, "hauteur": h, "km_par_unite": k ou None,
     "etendue_lat": degrés}.
    """
    points = [(z.pk, z.latitude, z.longitude) for z in zones
              if z.latitude is not None and z.longitude is not None]
    if not points:
        return {"positions": {}, "hauteur": HAUTEUR_MIN_PLAN,
                "km_par_unite": None, "etendue_lat": 0.0}
    lat_moy = sum(p[1] for p in points) / len(points)
    echelle_lon = math.cos(math.radians(lat_moy)) or 1.0
    xs = [p[2] * echelle_lon for p in points]
    ys = [p[1] for p in points]
    etendue_x, etendue_y = max(xs) - min(xs), max(ys) - min(ys)
    rapports = []
    if etendue_x > 0:
        rapports.append((LARGEUR_PLAN - 2 * MARGE_PLAN) / etendue_x)
    if etendue_y > 0:
        rapports.append((HAUTEUR_PLAN - 2 * MARGE_PLAN) / etendue_y)
    echelle = min(rapports) if rapports else None
    if echelle is None:      # une seule position : point centré, pas d'échelle
        hauteur = HAUTEUR_MIN_PLAN
    else:
        hauteur = round(min(max(etendue_y * echelle + 2 * MARGE_PLAN, HAUTEUR_MIN_PLAN),
                            HAUTEUR_PLAN))
    cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    facteur = echelle or 0.0
    positions = {
        pk: (
            round(LARGEUR_PLAN / 2 + (lon * echelle_lon - cx) * facteur, 1),
            round(hauteur / 2 - (lat - cy) * facteur, 1),
        )
        for pk, lat, lon in points
    }
    return {
        "positions": positions,
        "hauteur": hauteur,
        "km_par_unite": KM_PAR_DEGRE / echelle if echelle else None,
        "etendue_lat": etendue_y,
    }


def plan_des_zones(zones):
    """{idZone: (x, y)} : positions réelles projetées sur le plan."""
    return cadrage_plan(zones)["positions"]


def tableau_evaluations(zones=None):
    """Lignes prêtes à afficher (zone, évaluation, position), triées par score."""
    if zones is None:
        zones = list(Environnement.objects.order_by("nomZone", "idZone"))
    dernieres = dernieres_evaluations(zones)
    references = climat_service.references_actives()
    positions = plan_des_zones(zones)
    lignes = []
    for zone in zones:
        evaluation = presenter(dernieres.get(zone.pk))
        a_jour = est_a_jour(dernieres.get(zone.pk), zone, references)
        if evaluation is not None:
            # Résumé de présentation (ia/resume_zone.py), partagé par le plan et le tableau.
            evaluation["resume"] = resumer(evaluation, a_jour)
        x, y = positions.get(zone.pk, (None, None))
        lignes.append({
            "zone": zone,
            "evaluation": evaluation,
            "a_jour": a_jour,
            "x": x,
            "y": y,
        })
    lignes.sort(key=lambda l: (
        l["evaluation"] is None or l["evaluation"]["score"] is None,
        -(l["evaluation"]["score"] or 0) if l["evaluation"] else 0,
        l["zone"].nomZone,
    ))
    return lignes


def _nombre_svg(valeur):
    """Nombre au format SVG : point décimal, jamais de virgule (la mise en
    forme française « 407,7 » est invalide dans un attribut SVG)."""
    texte = f"{valeur:.1f}".rstrip("0").rstrip(".")
    return "0" if texte == "-0" else texte


def _score_fr(score):
    """Score tel qu'il est enregistré (une décimale), virgule française."""
    return f"{score:.1f}".replace(".", ",")


def hexagone(x, y, rayon=RAYON_FORME):
    """Points d'un hexagone (pointe en haut) centré en (x, y)."""
    sommets = []
    for k in range(6):
        angle = math.radians(60 * k - 90)
        sommets.append(f"{_nombre_svg(x + rayon * math.cos(angle))},"
                       f"{_nombre_svg(y + rayon * math.sin(angle))}")
    return " ".join(sommets)


def ecarter_formes(points, largeur=LARGEUR_PLAN, hauteur=HAUTEUR_PLAN, rayon=RAYON_FORME, marge_bas=0):
    """Écarte, du strict nécessaire, les hexagones qui se chevauchent.

    `points` : [{"id", "x", "y"}] aux positions réelles. Retourne
    {id: (x, y)} : position d'affichage, dans le cadre. Le calcul est
    déterministe. Une zone déplacée garde sa position réelle marquée sur le
    plan (point relié à l'hexagone) : aucune coordonnée n'est modifiée.
    `marge_bas` : place à laisser sous l'hexagone (étiquette de classe).
    """
    distance_min = 2 * rayon + ECART_FORMES
    bas_x, haut_x = rayon + BORD_PLAN, largeur - rayon - BORD_PLAN
    bas_y, haut_y = rayon + BORD_PLAN, hauteur - rayon - BORD_PLAN - marge_bas

    def borner(p):
        p[0] = min(max(p[0], bas_x), haut_x)
        p[1] = min(max(p[1], bas_y), haut_y)

    ids = sorted(p["id"] for p in points)
    pos = {p["id"]: [p["x"], p["y"]] for p in points}
    for p in pos.values():
        borner(p)
    for _ in range(500):
        deplace = False
        for i, a in enumerate(ids):
            for j in range(i + 1, len(ids)):
                pa, pb = pos[a], pos[ids[j]]
                dx, dy = pb[0] - pa[0], pb[1] - pa[1]
                d = math.hypot(dx, dy)
                if d >= distance_min:
                    continue
                if d < 1e-6:     # positions confondues : direction fixe et reproductible
                    angle = (i + 1) * 2.399963 + j
                    dx, dy, d = math.cos(angle), math.sin(angle), 1.0
                poussee = (distance_min - d) / 2 + 0.05
                ux, uy = dx / d, dy / d
                pa[0] -= ux * poussee
                pa[1] -= uy * poussee
                pb[0] += ux * poussee
                pb[1] += uy * poussee
                borner(pa)
                borner(pb)
                deplace = True
        if not deplace:
            break
    return {k: (round(v[0], 1), round(v[1], 1)) for k, v in pos.items()}


def echelle_plan(cadrage, deplacement_max):
    """Barre d'échelle kilométrique, ou motif de son absence.

    Elle est calculée à partir de la projection des positions réelles et
    n'est affichée que si elle reste fiable : au moins deux positions
    distinctes, étendue en latitude limitée, et aucun hexagone écarté de
    plus de TOLERANCE_ECHELLE de sa position réelle.
    """
    km_par_unite = cadrage["km_par_unite"]
    if km_par_unite is None:
        return {"affichee": False, "motif": None}
    if cadrage["etendue_lat"] > ETENDUE_LAT_MAX_ECHELLE:
        return {"affichee": False, "motif": (
            "Échelle non affichée : les zones sont trop éloignées en latitude "
            "pour qu'une échelle unique reste exacte.")}
    if deplacement_max > TOLERANCE_ECHELLE:
        return {"affichee": False, "motif": (
            "Échelle non affichée : certains hexagones ont été écartés de leur position "
            "réelle pour rester lisibles, les distances entre hexagones ne sont donc pas exactes.")}
    for km in reversed(LONGUEURS_ECHELLE_KM):
        longueur = km / km_par_unite
        if LONGUEUR_ECHELLE_MIN <= longueur <= LONGUEUR_ECHELLE_MAX:
            return {"affichee": True, "motif": None, "km": km,
                    "libelle": f"{km:g} km".replace(".", ","),
                    "longueur": _nombre_svg(longueur),
                    "longueur_fond": _nombre_svg(longueur + 66)}
    return {"affichee": False, "motif": None}


def rayon_plan(nombre):
    """Rayon des hexagones selon le nombre de zones placées (identique pour toutes)."""
    for maximum, rayon in RAYONS_SELON_NOMBRE:
        if nombre <= maximum:
            return rayon
    return RAYON_MINIMAL


def largeur_texte(texte, taille):
    """Largeur estimée (unités du viewBox) d'un texte dans la police du site."""
    total = 0.0
    for c in texte:
        if c in LARGEURS_ETROITES:
            total += LARGEURS_ETROITES[c]
        elif c in LARGEURS_LARGES:
            total += LARGEURS_LARGES[c]
        elif c.isupper():
            total += 0.66
        elif c.isdigit():
            total += 0.58
        else:
            total += 0.55
    return total * taille


def _demi_largeur_hexagone(dy, rayon):
    """Demi-largeur intérieure d'un hexagone (pointe en haut) à la hauteur dy du centre."""
    dy = abs(dy)
    if dy >= rayon:
        return 0.0
    if dy <= rayon / 2:
        return rayon * math.sqrt(3) / 2
    return (rayon - dy) * math.sqrt(3)


def largeur_disponible(ligne_base, taille, rayon):
    """Largeur utilisable pour une ligne de texte (ligne de base à `ligne_base` du centre)."""
    haut, bas = ligne_base - 0.74 * taille, ligne_base + 0.24 * taille
    demi = min(_demi_largeur_hexagone(haut, rayon), _demi_largeur_hexagone(bas, rayon))
    return max(2 * demi - 2 * MARGE_TEXTE * rayon / RAYON_FORME, 0.0)


def _abreger(texte, largeur_max, taille):
    """Texte raccourci avec « … » pour tenir dans largeur_max (jamais vide)."""
    if largeur_texte(texte, taille) <= largeur_max:
        return texte
    while len(texte) > 1 and largeur_texte(texte.rstrip() + "…", taille) > largeur_max:
        texte = texte[:-1]
    return texte.rstrip() + "…"


def _couper(mots, largeurs, taille):
    """Répartit les mots sur len(largeurs) lignes au plus (glouton). None si impossible."""
    lignes, courante = [], ""
    for mot in mots:
        essai = f"{courante} {mot}".strip()
        if largeur_texte(essai, taille) <= largeurs[min(len(lignes), len(largeurs) - 1)]:
            courante = essai
            continue
        if not courante:          # mot seul trop long pour la ligne
            return None
        lignes.append(courante)
        courante = mot
        if largeur_texte(mot, taille) > largeurs[min(len(lignes), len(largeurs) - 1)]:
            return None
        if len(lignes) >= len(largeurs):
            return None
    if courante:
        lignes.append(courante)
    return lignes if len(lignes) <= len(largeurs) else None


def texte_hexagone(nom, a_un_score, rayon=RAYON_FORME):
    """Disposition du texte intérieur : score éventuel puis nom (3 lignes au plus).

    Retourne {"score_y", "taille_score", "taille_nom", "lignes": [(texte, dy)],
    "complet": bool}. `dy` est relatif au centre ; `complet` est faux si le nom
    a dû être abrégé (le nom complet reste dans l'infobulle et l'étiquette ARIA).
    """
    k = rayon / RAYON_FORME
    taille_nom, interligne = TAILLE_NOM * k, INTERLIGNE_NOM * k
    mots = nom.split() or [nom]
    for n in range(1, MAX_LIGNES_NOM + 1):
        if a_un_score:      # bloc du nom sous le score
            depart = {1: 10, 2: 6, 3: 2}[n] * k
        else:               # bloc du nom centré verticalement
            depart = -(n - 1) * interligne / 2 + 0.3 * taille_nom
        bases = [depart + i * interligne for i in range(n)]
        largeurs = [largeur_disponible(b, taille_nom, rayon) for b in bases]
        lignes = _couper(mots, largeurs, taille_nom)
        if lignes is not None and len(lignes) == n:
            return {"score_y": -15 * k, "taille_score": TAILLE_SCORE * k, "taille_nom": taille_nom,
                    "lignes": list(zip(lignes, bases)), "complet": True}
    # Trop long : lignes pleines, la dernière est abrégée.
    lignes, reste = [], list(mots)
    for i, (b, largeur) in enumerate(zip(bases, largeurs)):
        if i == len(bases) - 1:
            lignes.append(_abreger(" ".join(reste), largeur, taille_nom))
            break
        courante = ""
        while reste and largeur_texte(f"{courante} {reste[0]}".strip(), taille_nom) <= largeur:
            courante = f"{courante} {reste.pop(0)}".strip()
        if not courante:     # premier mot trop long : abrégé sur cette ligne
            courante = _abreger(reste.pop(0), largeur, taille_nom)
        lignes.append(courante)
        if not reste:
            break
    return {"score_y": -15 * k, "taille_score": TAILLE_SCORE * k, "taille_nom": taille_nom,
            "lignes": list(zip(lignes, bases[:len(lignes)])), "complet": False}


def _resume_zone(ligne):
    """Résumé d'une zone notée (indicateurs, classement compact)."""
    zone, e = ligne["zone"], ligne["evaluation"]
    return {"id": zone.pk, "nom": zone.nomZone, "score": e["score"],
            "classe": e["classe_libelle"], "css": e["classe_css"],
            "partielle": e["partielle"]}


def composer_plan(lignes, url_detail):
    """Tout ce qu'affiche le plan intelligent, à partir des résultats RÉELS.

    Aucune valeur n'est estimée ni simulée : une zone sans évaluation reste
    « non évaluée », une évaluation sans score reste « données insuffisantes ».
    """
    from django.urls import reverse

    largeur = LARGEUR_PLAN
    cadrage = cadrage_plan([l["zone"] for l in lignes])
    hauteur = cadrage["hauteur"]
    rayon = rayon_plan(len(cadrage["positions"]))
    k = rayon / RAYON_FORME

    points = []
    for ligne in lignes:
        position = cadrage["positions"].get(ligne["zone"].pk)
        if position is None:
            continue
        zone, evaluation = ligne["zone"], ligne["evaluation"]
        climat = evaluation["climat"] if evaluation else None
        resume = None
        if evaluation is not None:
            resume = evaluation.get("resume") or resumer(evaluation, ligne["a_jour"])
        points.append({
            "id": zone.pk,
            "nom": zone.nomZone,
            "x": position[0],
            "y": position[1],
            "url": reverse(url_detail, args=[zone.pk]),
            "a_jour": ligne["a_jour"],
            "surface": zone.surface,
            # Fiche rapide, recherche et filtres : valeurs RÉELLES de la zone.
            "vegetation": zone.get_typeVegetation_display() if zone.typeVegetation else None,
            "vegetation_code": zone.typeVegetation or "",
            "risque": zone.get_niveauRisque_display() if zone.niveauRisque else None,
            "risque_code": zone.niveauRisque or "",
            "etat": ("non-evaluee" if evaluation is None
                     else "complete" if evaluation["completude"] >= 100 else "partielle"),
            "css": evaluation["classe_css"] if evaluation else "non-evaluee",
            "partielle": bool(evaluation and evaluation["partielle"]),
            "evaluation": None if evaluation is None else {
                "score": evaluation["score"],
                "classe": evaluation["classe_libelle"],
                "css": evaluation["classe_css"],
                "fiabilite": evaluation["fiabilite"],
                "completude": evaluation["completude"],
                "partielle": evaluation["partielle"],
                "plafond_critique": bool(evaluation["plafond_critique"]),
                "favorables": evaluation["favorables"],
                "defavorables": evaluation["defavorables"],
                "manquants": evaluation["manquants"],
                "criteres": [
                    {"nom": c["nom"], "libelle": c["libelle"], "poids": c.get("poids"), "note": c["note_pct"],
                     # Valeur utilisée (ou motif d'absence) telle que décrite par le moteur.
                     "detail": c.get("detail") if c.get("disponible") else None,
                     "motif": None if c.get("disponible") else c.get("motif_absence")}
                    for c in evaluation["criteres"]
                ],
                "risques": evaluation["risques"],
                "explication": evaluation["explication"],
                "source_explication": evaluation["source_explication"],
                # Résumé déterministe construit à partir de ce résultat (ia/resume_zone.py).
                "resume": resume,
                "climat": None if not climat else {
                    "source": climat.get("source_libelle"),
                    "periode": climat.get("periode"),
                    "distance_km": climat.get("distance_km"),
                    "ancienne": bool(climat.get("ancienne")),
                },
            },
        })

    marge_bas = round(10 * k, 1)       # étiquette de classe sous la pointe basse
    affichage = ecarter_formes(points, largeur, hauteur, rayon, marge_bas)
    deplacement_max = 0.0
    for p in points:
        x, y = affichage[p["id"]]
        p["deplacement"] = math.hypot(x - p["x"], y - p["y"])
        deplacement_max = max(deplacement_max, p["deplacement"])
    echelle = echelle_plan(cadrage, deplacement_max)

    # Bande sous le plan pour l'échelle : elle ne recouvre jamais un hexagone.
    hauteur_svg = hauteur + (BANDE_ECHELLE if echelle["affichee"] else 0)
    for rang, p in enumerate(points):
        x, y = affichage[p["id"]]
        e = p["evaluation"]
        # Score enregistré uniquement : aucun score pour une zone non évaluée
        # ou aux données insuffisantes (jamais assimilé à zéro).
        texte = _score_fr(e["score"]) if e and e["score"] is not None else None
        disposition = texte_hexagone(p["nom"], texte is not None, rayon)
        classe = LIBELLES_COURTS[p["css"]]
        taille_classe = TAILLE_CLASSE * k
        largeur_pastille = largeur_texte(classe, taille_classe) + 14 * k
        p["svg"] = {
            "cx": _nombre_svg(x), "cy": _nombre_svg(y),
            "forme": hexagone(x, y, rayon),
            "halo": hexagone(x, y, rayon + RAYON_HALO_ECART),
            "score": texte,
            "sy": _nombre_svg(y + disposition["score_y"]),
            "taille_score": _nombre_svg(disposition["taille_score"]),
            "taille_nom": _nombre_svg(disposition["taille_nom"]),
            "nom_lignes": [{"texte": t, "y": _nombre_svg(y + dy)} for t, dy in disposition["lignes"]],
            "nom_complet": disposition["complet"],
            # Étiquette de classe posée sur la pointe basse de l'hexagone.
            "classe": classe,
            "classe_x": _nombre_svg(x - largeur_pastille / 2),
            "classe_y": _nombre_svg(y + rayon - 8 * k),
            "classe_l": _nombre_svg(largeur_pastille),
            "classe_h": _nombre_svg(16 * k),
            "classe_ty": _nombre_svg(y + rayon + 3.4 * k),
            "taille_classe": _nombre_svg(taille_classe),
            # Position réelle, marquée si l'hexagone a été écarté.
            "deplace": p["deplacement"] > SEUIL_DEPLACEMENT,
            "ax": _nombre_svg(p["x"]), "ay": _nombre_svg(p["y"]),
            "rang": rang,
        }
        del p["deplacement"]

    evaluees = [l for l in lignes if l["evaluation"]]
    notees = [l for l in evaluees if l["evaluation"]["score"] is not None]
    comptes = {css: 0 for css, _ in ORDRE_CLASSES_PLAN}
    for l in lignes:
        comptes[l["evaluation"]["classe_css"] if l["evaluation"] else "non-evaluee"] += 1
    indicateurs = {
        "nb_zones": len(lignes),
        "nb_evaluees": len(evaluees),
        "nb_notees": len(notees),
        "nb_non_evaluees": len(lignes) - len(evaluees),
        # Moyenne des derniers scores enregistrés (zones notées uniquement).
        "score_moyen": (round(sum(l["evaluation"]["score"] for l in notees) / len(notees), 1)
                        if notees else None),
        "nb_partielles": sum(1 for l in evaluees if l["evaluation"]["partielle"]),
        # `lignes` est déjà trié par score décroissant puis par nom.
        "meilleure": _resume_zone(notees[0]) if notees else None,
    }
    return {
        "largeur": largeur,
        "hauteur": hauteur_svg,
        "rayon": rayon,
        "points": points,
        "echelle": echelle,
        "nord": {"x": _nombre_svg(largeur - 26), "y": "32"},
        "deco_bas": _nombre_svg(hauteur_svg - 18),
        "deco_droite": _nombre_svg(largeur - 70),
        "indicateurs": indicateurs,
        "repartition": [
            {"css": css, "libelle": libelle, "nombre": comptes[css]}
            for css, libelle in ORDRE_CLASSES_PLAN if comptes[css]
        ],
        # Toutes les classes, même vides (boutons de filtre de la légende).
        "legende": [
            {"css": css, "libelle": libelle, "nombre": comptes[css]}
            for css, libelle in ORDRE_CLASSES_PLAN
        ],
        "meilleures": [_resume_zone(l) for l in notees[:3]],
        # Options des filtres combinés : uniquement les valeurs présentes sur le plan.
        "filtres": _options_filtres(points),
        "nb_deplacees": sum(1 for p in points if p["svg"]["deplace"]),
    }


def _options_filtres(points):
    """Végétation, risque et état d'évaluation présents sur le plan, avec leur nombre."""
    def options(cle_code, ordre, libelle_vide):
        comptes = {}
        for p in points:
            comptes[p[cle_code]] = comptes.get(p[cle_code], 0) + 1
        resultat = [{"valeur": code, "libelle": libelle, "nombre": comptes[code]}
                    for code, libelle in ordre if comptes.get(code)]
        if comptes.get(""):
            resultat.append({"valeur": "-", "libelle": libelle_vide, "nombre": comptes[""]})
        return resultat

    return {
        "vegetation": options("vegetation_code", TypeVegetation.choices, "Non renseignée"),
        "risque": options("risque_code", NiveauRisque.choices, "Non renseigné"),
        "etat": options("etat", (("complete", "Évaluation complète"),
                                         ("partielle", "Évaluation partielle ou insuffisante"),
                                         ("non-evaluee", "Non évaluée")), ""),
    }


def snapshot_plan(lignes, url_detail):
    """Données JSON des points du plan (pour json_script, sans HTML)."""
    return composer_plan(lignes, url_detail)["points"]
