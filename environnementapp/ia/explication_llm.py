"""Reformulation FACULTATIVE d'une explication par Groq (API REST, sans SDK).

- Le score n'en dépend jamais : on ne reformule qu'une explication déjà
  calculée de façon déterministe.
- Désactivée si GROQ_API_KEY ou GROQ_MODEL est absente de l'environnement.
- Le texte proposé est REJETÉ s'il contient un nombre absent de l'explication
  d'origine (le LLM ne doit rien inventer). En cas d'erreur, de délai ou de
  rejet : None, et l'explication déterministe est conservée.
- La clé n'est jamais écrite dans les journaux.
"""

import json
import logging
import os
import re
from urllib.error import URLError
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

URL_GROQ = "https://api.groq.com/openai/v1/chat/completions"
DELAI_SECONDES = 10
LONGUEUR_MAX = 1200
_NOMBRE = re.compile(r"\d+(?:[.,]\d+)?")

CONSIGNE = (
    "Tu reformules en français simple, en 3 à 5 phrases, l'explication d'une "
    "évaluation de zone apicole. Règles strictes : n'ajoute aucun chiffre, "
    "aucun critère et aucune information absents du texte fourni ; ne donne "
    "aucun conseil nouveau ; ne modifie aucun nombre."
)


def groq_configure():
    return bool(os.environ.get("GROQ_API_KEY") and os.environ.get("GROQ_MODEL"))


def _nombres(texte):
    return {n.replace(",", ".") for n in _NOMBRE.findall(texte or "")}


_SCORE = re.compile(r"\d+(?:[.,]\d+)?/100")
# Libellés de classe, du plus long au plus court (« très favorable » avant
# « favorable ») pour ne pas confondre les classes.
_CLASSES = ("données insuffisantes", "très favorable", "peu favorable", "favorable", "moyenne")
# Mots entiers uniquement (« favorables au vol » n'est pas une classe).
_CLASSE = re.compile(r"\b(?:" + "|".join(re.escape(c) for c in _CLASSES) + r")\b")


def _classes(texte):
    return set(_CLASSE.findall((texte or "").lower()))


def texte_fidele(original, propose):
    """True si `propose` respecte les faits calculés de `original` :
    - aucun nombre absent de l'original ;
    - le score (« X/100 ») conservé s'il figurait dans l'original ;
    - exactement la même classe (aucune autre classe citée) ;
    - la mention du plafond critique conservée si elle existait."""
    if not propose or not _nombres(propose) <= _nombres(original):
        return False
    scores = {s.replace(",", ".") for s in _SCORE.findall(original)}
    if not scores <= {s.replace(",", ".") for s in _SCORE.findall(propose)}:
        return False
    if _classes(original) and _classes(propose) != _classes(original):
        return False
    if "plafonn" in original.lower() and "plafonn" not in propose.lower():
        return False
    return True


def reformuler(explication):
    """Retourne une reformulation vérifiée, ou None (repli déterministe)."""
    if not groq_configure() or not explication:
        return None
    corps = json.dumps({
        "model": os.environ["GROQ_MODEL"],
        "temperature": 0,
        "messages": [
            {"role": "system", "content": CONSIGNE},
            {"role": "user", "content": explication},
        ],
    }).encode("utf-8")
    requete = Request(
        URL_GROQ,
        data=corps,
        headers={
            "Authorization": f"Bearer {os.environ['GROQ_API_KEY']}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(requete, timeout=DELAI_SECONDES) as reponse:
            donnees = json.loads(reponse.read().decode("utf-8"))
        texte = donnees["choices"][0]["message"]["content"].strip()
    except (URLError, TimeoutError, OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        # Seul le type d'erreur est journalisé (jamais la clé ni la requête).
        logger.warning("Reformulation Groq indisponible (%s).", type(exc).__name__)
        return None
    if len(texte) > LONGUEUR_MAX or not texte_fidele(explication, texte):
        logger.warning("Reformulation Groq rejetée : faits calculés non conservés ou texte trop long.")
        return None
    return texte
