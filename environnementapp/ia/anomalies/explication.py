"""P4 — Explication d'une anomalie, fidèle aux calculs.

1. Contributions par ablation : pour chaque groupe de variables, on remplace
   ses caractéristiques par leur valeur neutre (0 = jour normal), on recalcule
   le score du modèle et on mesure la baisse. Les baisses positives sont
   ramenées à 100 %. C'est le modèle lui-même qui est interrogé : aucune
   règle extérieure ne décide de l'importance d'une variable.
2. Comparaison avec la normale saisonnière (P2) : valeur observée, médiane,
   intervalle p10–p90, rang centile saisonnier.
3. Texte automatique construit uniquement à partir de ces nombres.
4. Reformulation Groq FACULTATIVE : refusée si elle ajoute un nombre, perd le
   score ou présente l'anomalie comme un danger. Groq ne décide jamais qu'une
   anomalie existe ; sans Groq, le texte automatique est utilisé.
"""

import json
import logging
import math
import os
import re
from urllib.error import URLError
from urllib.request import Request, urlopen

import numpy as np

from .. import explication_llm
from . import reference_saisonniere as ref
from . import variables as var

logger = logging.getLogger(__name__)

MESURE_GROUPE = {
    "t_max": "temperature", "t_min": "temperature", "t_moy": "temperature",
    "amplitude": "temperature", "delta_t": "temperature",
    "hr_moy": "humidite", "precip": "precipitation", "vent_max": "vent",
}
PART_MESURE_DOMINANTE = 60.0
PHRASE_PRUDENCE = "Une anomalie est une situation inhabituelle, pas nécessairement dangereuse."


def centile_tronque(valeur):
    """Centile tronqué à une décimale : 99,99 s'affiche 99,9 (jamais 100,0
    par arrondi), pour ne jamais exagérer."""
    if valeur is None:
        return None
    return math.floor(float(valeur) * 10) / 10


def _nombre_fr(valeur, decimales=1):
    if valeur is None:
        return "—"
    valeur = round(float(valeur), decimales) + 0.0   # pas de « -0,0 »
    return f"{valeur:.{decimales}f}".replace(".", ",")


# ---------------------------------------------------------------------------
# Contributions
# ---------------------------------------------------------------------------

def contributions(foret, x):
    """Contribution (%) de chaque groupe au score d'un jour (vecteur x)."""
    X = np.asarray(x, dtype=float).reshape(1, -1)
    base = float(-foret.score_samples(X)[0])
    baisses = {}
    for groupe in var.GROUPES:
        neutre = float(-foret.score_samples(var.neutraliser(X, groupe))[0])
        baisses[groupe] = max(0.0, base - neutre)
    total = sum(baisses.values())
    if total <= 1e-12:
        # Cas limite : aucune neutralisation isolée ne fait baisser le score.
        # Répartition selon l'ampleur des écarts (méthode signalée).
        ecarts = {g: float(max(abs(X[0, var.INDEX[n]]) for n in noms))
                  for g, noms in var.GROUPES.items()}
        total_e = sum(ecarts.values()) or 1.0
        return {g: round(100 * e / total_e, 1) for g, e in ecarts.items()}, "ampleur_des_ecarts"
    return {g: round(100 * b / total, 1) for g, b in baisses.items()}, "ablation"


def mesure_dominante(parts):
    """Mesure de l'anomalie : celle qui porte au moins 60 % du score, sinon
    « combinaison »."""
    par_mesure = {}
    for groupe, part in parts.items():
        par_mesure[MESURE_GROUPE[groupe]] = par_mesure.get(MESURE_GROUPE[groupe], 0.0) + part
    mesure, part = max(par_mesure.items(), key=lambda kv: kv[1])
    return mesure if part >= PART_MESURE_DOMINANTE else "combinaison"


# ---------------------------------------------------------------------------
# Comparaison avec la normale saisonnière
# ---------------------------------------------------------------------------

def details_variables(reference, jour, valeurs_jour):
    """Valeur observée et normale saisonnière de chaque groupe."""
    clim = ref.jour_climatologique(jour)
    details = {}
    for groupe, variable in var.VARIABLE_GROUPE.items():
        observee = valeurs_jour.get(variable)
        observee = None if observee is None or not np.isfinite(observee) else round(float(observee), 2)
        normale = ref.normale(reference, variable, clim)
        details[groupe] = {
            "libelle": var.LIBELLES_GROUPES[groupe],
            "unite": var.UNITES_GROUPES[groupe],
            "observee": observee,
            "mediane": normale["mediane"],
            "p10": normale["p10"],
            "p90": normale["p90"],
            "p1": normale["p1"],
            "p99": normale["p99"],
            "centile_saisonnier": ref.rang_centile(reference, variable, clim, observee),
            "ecart_robuste": (round(ref.ecart_robuste(reference, variable, clim, observee), 2)
                              if variable in ref.VARIABLES_SYMETRIQUES and observee is not None
                              and ref.ecart_robuste(reference, variable, clim, observee) is not None
                              else None),
        }
    return details


# ---------------------------------------------------------------------------
# Texte
# ---------------------------------------------------------------------------

def texte_automatique(debut, fin, score, centile, annees, parts, details, version_modele,
                      jour_pic=None):
    """Explication fidèle : uniquement des nombres calculés."""
    if debut == fin:
        periode = f"Le {debut:%d/%m/%Y}, la combinaison des conditions météorologiques est inhabituelle pour la saison."
    else:
        periode = (f"Du {debut:%d/%m/%Y} au {fin:%d/%m/%Y}, la combinaison des conditions "
                   "météorologiques est inhabituelle pour la saison.")
    phrases = [
        periode,
        f"Score d'anomalie : {_nombre_fr(score, 3)}, supérieur à {_nombre_fr(centile_tronque(centile), 1)} % "
        f"des jours de la période d'apprentissage ({annees[0]}–{annees[-1]}) "
        f"du modèle Isolation Forest v{version_modele}.",
    ]
    if jour_pic is not None and debut != fin:
        phrases.append(f"Jour le plus atypique : {jour_pic:%d/%m/%Y}.")
    principaux = [g for g, p in sorted(parts.items(), key=lambda kv: -kv[1]) if p >= 10][:3]
    for groupe in principaux:
        d = details[groupe]
        phrase = (f"{d['libelle']} : {_nombre_fr(d['observee'])} {d['unite']} "
                  f"(normale saisonnière {_nombre_fr(d['mediane'])} {d['unite']}")
        if d["centile_saisonnier"] is not None:
            phrase += f", centile saisonnier {_nombre_fr(centile_tronque(d['centile_saisonnier']))}"
        phrase += f") ; contribution {_nombre_fr(parts[groupe], 0)} %."
        phrases.append(phrase)
    phrases.append(PHRASE_PRUDENCE)
    return " ".join(phrases)


CONSIGNE_ANOMALIE = (
    "Tu reformules en français simple, en 3 à 5 phrases, l'explication d'une "
    "situation météorologique INHABITUELLE détectée par un modèle. Règles "
    "strictes : conserve tous les nombres sans en ajouter ; ne dis jamais que la "
    "situation est dangereuse ; conserve l'idée qu'une anomalie n'est pas "
    "nécessairement dangereuse ; n'ajoute aucun conseil ni aucune cause."
)
_DANGER = re.compile(r"\b(dangereu\w*|danger|alerte|risque)\b", re.IGNORECASE)


def reformulation_fidele(original, propose):
    if not propose or len(propose) > explication_llm.LONGUEUR_MAX:
        return False
    if not explication_llm._nombres(propose) <= explication_llm._nombres(original):
        return False
    # Le score doit rester cité.
    score = re.search(r"Score d'anomalie : (\d+(?:,\d+)?)", original)
    if score and score.group(1).replace(",", ".") not in explication_llm._nombres(propose):
        return False
    bas = propose.lower()
    if "inhabituel" not in bas or "pas nécessairement dangereu" not in bas:
        return False
    # Aucune mention de danger en dehors de la phrase de prudence.
    return not _DANGER.search(bas.replace("pas nécessairement dangereuse", "").replace(
        "pas nécessairement dangereux", ""))


def reformuler(texte):
    """Reformulation Groq vérifiée, ou None (texte automatique conservé)."""
    if not explication_llm.groq_configure() or not texte:
        return None
    corps = json.dumps({
        "model": os.environ["GROQ_MODEL"], "temperature": 0,
        "messages": [{"role": "system", "content": CONSIGNE_ANOMALIE},
                     {"role": "user", "content": texte}],
    }).encode("utf-8")
    requete = Request(explication_llm.URL_GROQ, data=corps, method="POST", headers={
        "Authorization": f"Bearer {os.environ['GROQ_API_KEY']}",
        "Content-Type": "application/json",
    })
    try:
        with urlopen(requete, timeout=explication_llm.DELAI_SECONDES) as reponse:
            propose = json.loads(reponse.read().decode("utf-8"))["choices"][0]["message"]["content"].strip()
    except (URLError, TimeoutError, OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        logger.warning("Reformulation Groq indisponible (%s).", type(exc).__name__)
        return None
    if not reformulation_fidele(texte, propose):
        logger.warning("Reformulation Groq rejetée : faits non conservés.")
        return None
    return propose
