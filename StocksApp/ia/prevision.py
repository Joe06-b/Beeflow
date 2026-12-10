"""
Prévision du remplissage des stocks (Machine Learning).

Principe :
  1. On prend l'historique récent d'un stock (HistoriqueStock) : couples (date, volume).
  2. On entraîne une régression linéaire (scikit-learn) : volume = a * jours + b.
     - a (la pente) = vitesse de remplissage en m³ par jour (> 0 : il se remplit, < 0 : il se vide)
     - R² = qualité de l'ajustement -> indice de confiance de la prévision
  3. On projette la droite dans le futur pour estimer QUAND le stock atteindra
     son seuil d'alerte haute, sa capacité maximale (plein), son seuil bas ou zéro (vide).
"""
from datetime import timedelta

import numpy as np
from django.utils import timezone
from sklearn.linear_model import LinearRegression

FENETRE_JOURS = 60        # historique utilisé pour apprendre la tendance
HORIZON_JOURS = 180       # au-delà, on ne donne pas de date (trop incertain)
MIN_POINTS = 4            # nombre minimal de mesures pour entraîner le modèle
MIN_ETENDUE_JOURS = 7     # les mesures doivent couvrir au moins une semaine
SEUIL_STABLE = 0.01       # variation < 1 % de la capacité par mois -> "stable"
DELAI_ALERTE_JOURS = 30   # alerte anticipée si une échéance arrive dans moins de 30 jours
TENDANCES = {"hausse": "En hausse", "baisse": "En baisse", "stable": "Stable"}


def _serie(stock, fenetre_jours):
    """Points (date, volume) de l'historique récent + l'état actuel du stock."""
    maintenant = timezone.now()
    debut = maintenant - timedelta(days=fenetre_jours)
    points = [
        (d, float(v))
        for d, v in stock.historique.filter(date__gte=debut, date__lte=maintenant)
        .order_by("date").values_list("date", "volume")
    ]
    actuel = float(stock.quantite_actuelle or 0)
    if not points or points[-1][1] != actuel or (maintenant - points[-1][0]).days >= 1:
        points.append((maintenant, actuel))
    return points, maintenant


def _niveau_confiance(r2, nb_points):
    if nb_points >= 10 and r2 >= 0.8:
        return "élevée"
    if r2 >= 0.5:
        return "moyenne"
    return "faible"


def _echeance(libelle, cible, actuel, pente_jour, en_hausse, maintenant, horizon):
    """Date à laquelle le volume atteint `cible`, en suivant la pente."""
    deja = actuel >= cible if en_hausse else actuel <= cible
    if deja:
        return {"libelle": libelle, "cible": cible, "deja_atteint": True, "jours": 0, "date": None}
    jours = (cible - actuel) / pente_jour
    if jours > horizon:
        return {"libelle": libelle, "cible": cible, "deja_atteint": False, "jours": None, "date": None}
    return {
        "libelle": libelle, "cible": cible, "deja_atteint": False,
        "jours": int(round(jours)), "date": (maintenant + timedelta(days=jours)).date(),
    }


def prevoir_stock(stock, fenetre_jours=FENETRE_JOURS, horizon_jours=HORIZON_JOURS):
    """
    Retourne un dictionnaire :
      disponible, raison, tendance (hausse/baisse/stable), pente_jour, pente_semaine (m³),
      r2, confiance, nb_points, echeances (liste), alerte (texte ou None), courbe (pour le graphique)
    """
    points, maintenant = _serie(stock, fenetre_jours)
    resultat = {"stock": stock, "disponible": False, "raison": "", "nb_points": len(points)}

    etendue = (points[-1][0] - points[0][0]).days
    if len(points) < MIN_POINTS or etendue < MIN_ETENDUE_JOURS:
        resultat["raison"] = "Historique insuffisant pour une prévision (il faut au moins une semaine de mesures)."
        return resultat

    # --- Entraînement du modèle --------------------------------------------
    t0 = points[0][0]
    x = np.array([[(d - t0).total_seconds() / 86400] for d, _ in points])   # jours depuis le 1er point
    y = np.array([v for _, v in points])                                     # volume en m³
    modele = LinearRegression().fit(x, y)
    pente = float(modele.coef_[0])                                           # m³ / jour
    r2 = float(modele.score(x, y)) if np.var(y) > 0 else 1.0

    capacite = float(stock.capacite_max or 0)
    actuel = float(stock.quantite_actuelle or 0)
    variation_mois = abs(pente) * 30

    if capacite == 0 or variation_mois < SEUIL_STABLE * capacite:
        tendance = "stable"
    else:
        tendance = "hausse" if pente > 0 else "baisse"

    # --- Échéances ---------------------------------------------------------
    echeances = []
    if tendance == "hausse":
        echeances = [
            _echeance("Seuil d'alerte haute", float(stock.seuil_alerte_max), actuel, pente, True, maintenant, horizon_jours),
            _echeance("Stock plein", capacite, actuel, pente, True, maintenant, horizon_jours),
        ]
    elif tendance == "baisse":
        echeances = [
            _echeance("Seuil d'alerte basse", float(stock.seuil_alerte_min), actuel, pente, False, maintenant, horizon_jours),
            _echeance("Stock vide", 0.0, actuel, pente, False, maintenant, horizon_jours),
        ]

    alerte = None
    for e in echeances:
        if not e["deja_atteint"] and e["jours"] is not None and e["jours"] <= DELAI_ALERTE_JOURS:
            alerte = f"{e['libelle']} : prévu dans {e['jours']} jour(s), vers le {e['date']:%d/%m/%Y}."
            break

    # --- Courbe pour le graphique (historique + prévision sur 8 semaines) --
    labels, historique, prevision = [], [], []
    for d, v in points:
        labels.append(timezone.localtime(d).strftime("%d/%m"))
        historique.append(round(v, 5))
        prevision.append(None)
    prevision[-1] = round(actuel, 5)                    # la prévision part du volume actuel
    for semaine in range(1, 9):
        jours = semaine * 7
        v = min(max(actuel + pente * jours, 0.0), capacite)
        labels.append((timezone.localtime(maintenant) + timedelta(days=jours)).strftime("%d/%m"))
        historique.append(None)
        prevision.append(round(v, 5))

    resultat.update({
        "disponible": True,
        "tendance": tendance,
        "tendance_libelle": TENDANCES[tendance],
        "pente_jour": pente,
        "pente_semaine": pente * 7,
        "vitesse_texte": f"{pente * 7:+.4f}".replace(".", ",") + " m³ / semaine",
        "r2": r2,
        "r2_pct": round(r2 * 100),
        "confiance": _niveau_confiance(r2, len(points)),
        "echeances": echeances,
        "alerte": alerte,
        "courbe": {
            "labels": labels,
            "historique": historique,
            "prevision": prevision,
            "seuil_min": float(stock.seuil_alerte_min),
            "seuil_max": float(stock.seuil_alerte_max),
            "capacite": capacite,
        },
    })
    return resultat


def prochaines_echeances(stocks, limite=10):
    """Prochaine échéance de chaque stock, de la plus proche à la plus lointaine (back office)."""
    lignes = []
    for stock in stocks:
        p = prevoir_stock(stock)
        if not p["disponible"]:
            continue
        futures = [e for e in p["echeances"] if not e["deja_atteint"] and e["jours"] is not None]
        if futures:
            lignes.append({"stock": stock, "tendance": p["tendance"], "confiance": p["confiance"], **futures[0]})
    lignes.sort(key=lambda l: l["jours"])
    return lignes[:limite]