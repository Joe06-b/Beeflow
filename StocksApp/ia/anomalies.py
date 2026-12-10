"""
Détection d'anomalies dans l'historique des stocks (Machine Learning NON supervisé).

Principe :
  1. Pour chaque stock, on transforme l'historique en MOUVEMENTS : variation de volume entre
     deux mesures consécutives (en part de la capacité) et vitesse de cette variation (par jour).
  2. Un Isolation Forest (scikit-learn) apprend à quoi ressemblent les mouvements « normaux »
     de ce stock, sans étiquettes : les points faciles à isoler sont considérés comme rares.
  3. Pour éviter les fausses alertes, un mouvement n'est retenu que s'il est AUSSI très éloigné
     de l'habitude selon un score robuste (z-score basé sur la médiane, |z| >= 3,5).
Exemples détectés : baisse brutale (perte, vol, fuite, erreur de saisie), hausse incohérente.
"""
from datetime import timedelta

import numpy as np
from django.utils import timezone
from sklearn.ensemble import IsolationForest

FENETRE_JOURS = 180
MIN_MOUVEMENTS = 15       # il faut assez de mouvements pour apprendre « l'habitude »
CONTAMINATION = 0.05      # part maximale de mouvements considérés comme rares
Z_MIN = 3.5               # seuil du score robuste
Z_GRAVE = 8.0             # au-delà : gravité élevée


def detecter_anomalies(stock, fenetre_jours=FENETRE_JOURS):
    """
    Retourne {disponible, raison, nb_mouvements, anomalies:[{date, variation, avant, apres,
    sens, libelle, gravite, score}]} (anomalies de la plus récente à la plus ancienne).
    """
    debut = timezone.now() - timedelta(days=fenetre_jours)
    lignes = list(stock.historique.filter(date__gte=debut).order_by("date", "id")
                  .values_list("date", "volume", "evenement"))
    # Les mesures réelles enregistrées AVANT la dernière donnée de démonstration sont remplacées
    # par la simulation : on les ignore pour ne pas créer de faux mouvements.
    dates_demo = [d for d, _, e in lignes if e == "DEMO"]
    fin_demo = max(dates_demo) if dates_demo else None
    points = [(d, v) for d, v, e in lignes if e == "DEMO" or fin_demo is None or d > fin_demo]
    resultat = {"disponible": False, "raison": "", "nb_mouvements": max(len(points) - 1, 0), "anomalies": []}

    capacite = float(stock.capacite_max or 0)
    if capacite <= 0 or len(points) - 1 < MIN_MOUVEMENTS:
        resultat["raison"] = "Historique insuffisant pour détecter des anomalies."
        return resultat

    # --- Mouvements entre deux mesures consécutives -------------------------
    mouvements = []
    for (d1, v1), (d2, v2) in zip(points, points[1:]):
        jours = max((d2 - d1).total_seconds() / 86400, 1 / 24)     # au moins 1 heure
        variation = float(v2) - float(v1)
        mouvements.append({"date": d2, "avant": float(v1), "apres": float(v2),
                           "variation": variation, "vitesse": variation / jours})

    X = np.array([[m["variation"] / capacite, m["vitesse"] / capacite] for m in mouvements])

    # --- Modèle non supervisé ----------------------------------------------
    modele = IsolationForest(n_estimators=200, contamination=CONTAMINATION, random_state=42)
    predictions = modele.fit_predict(X)            # -1 = rare, 1 = normal
    scores = -modele.score_samples(X)              # plus grand = plus anormal

    # --- Score robuste (médiane / écart absolu médian) ----------------------
    vitesses = X[:, 1]
    mediane = np.median(vitesses)
    mad = np.median(np.abs(vitesses - mediane))
    mad = mad if mad > 0 else 1e-9
    z = 0.6745 * (vitesses - mediane) / mad

    anormal = [predictions[i] == -1 and abs(z[i]) >= Z_MIN for i in range(len(mouvements))]
    i = 0
    while i < len(mouvements):
        if not anormal[i]:
            i += 1
            continue
        m = mouvements[i]
        baisse = m["variation"] < 0
        anomalie = {
            **m,
            "sens": "baisse" if baisse else "hausse",
            "libelle": "Baisse brutale" if baisse else "Hausse inhabituelle",
            "explication": "perte, vol ou fuite possible" if baisse else "entrée non prévue ou erreur de saisie",
            "gravite": "élevée" if abs(z[i]) >= Z_GRAVE else "moyenne",
            "score": round(float(scores[i]), 3),
            "part_capacite": round(abs(m["variation"]) / capacite * 100, 1),
        }
        # Baisse suivie aussitôt d'une remontée équivalente -> une seule anomalie « ponctuelle »
        suivant = mouvements[i + 1] if i + 1 < len(mouvements) else None
        if (baisse and suivant and anormal[i + 1] and suivant["variation"] > 0
                and abs(m["variation"] + suivant["variation"]) <= 0.3 * abs(m["variation"])):
            anomalie.update({
                "libelle": "Chute ponctuelle",
                "explication": "baisse brutale puis retour : erreur de saisie ou perte temporaire",
                "apres_retour": suivant["apres"],
            })
            i += 1
        resultat["anomalies"].append(anomalie)
        i += 1

    resultat["anomalies"].sort(key=lambda a: a["date"], reverse=True)
    resultat["disponible"] = True
    resultat["courbe"] = _courbe(points, resultat["anomalies"])
    return resultat

def _courbe(points, anomalies):
    """Données du graphique : volume dans le temps + points rouges sur les anomalies."""
    par_date = {a["date"]: a for a in anomalies}
    labels, volumes, rouges, messages = [], [], [], []
    for d, v in points:
        labels.append(timezone.localtime(d).strftime("%d/%m/%y"))
        volumes.append(round(float(v), 5))
        a = par_date.get(d)
        rouges.append(round(float(v), 5) if a else None)
        messages.append(f"{a['libelle']} : {a['variation']:+.4f} m³ ({a['explication']})".replace(".", ",", 1) if a else "")
    return {"labels": labels, "volumes": volumes, "anomalies": rouges, "messages": messages}

def anomalies_recentes(stocks, jours=FENETRE_JOURS, limite=10):
    """Anomalies de tous les stocks, les plus récentes d'abord (back office)."""
    lignes = []
    for stock in stocks:
        r = detecter_anomalies(stock, fenetre_jours=jours)
        lignes += [{"stock": stock, **a} for a in r["anomalies"]]
    lignes.sort(key=lambda l: l["date"], reverse=True)
    return lignes[:limite]