"""
Résumé IA du rapport PDF (back office).

Gemini rédige 3 à 5 phrases d'analyse à partir des stocks exportés
(niveaux, alertes, prévisions). Si l'IA est indisponible, la fonction renvoie None
et le PDF utilise le résumé automatique par règles (pdf_export.resume_regles).
"""
import logging
import os
import re

from .chatbot import MODELE_PAR_DEFAUT, _ligne
from .prevision import prevoir_stock

logger = logging.getLogger(__name__)

DELAI_MS = 25000      # le PDF attend au maximum 25 s le résumé
MAX_STOCKS = 60
MAX_PHRASES = 5

CONSIGNES = """Tu es un analyste des stocks d'une exploitation apicole (application BeeFlow).
Rédige le résumé d'un rapport PDF à partir des données fournies.
Règles :
- En français, 3 à 5 phrases courtes, une phrase par ligne, sans titre, sans puces, sans markdown.
- Commence par l'état global (remplissage), puis les stocks à surveiller, puis les prévisions importantes,
  et termine par une recommandation concrète.
- Utilise uniquement les chiffres fournis (volumes en m³), n'invente rien.
- Cite les noms exacts des stocks."""

# Caractères que la police du PDF (Helvetica) ne sait pas afficher
REMPLACEMENTS = {
    "→": "->", "≈": "env.", "≥": ">=", "≤": "<=", "–": "-", "—": "-", "’": "'",
    "\u202f": " ", "\u00a0": " ",
}


def _nettoyer(ligne):
    ligne = ligne.replace("**", "").replace("__", "").replace("#", "")   # gras / titres markdown
    ligne = re.sub(r"^\s*([-*•]|\d+[.)])\s+", "", ligne).strip()      # puces / numéros
    for ancien, nouveau in REMPLACEMENTS.items():
        ligne = ligne.replace(ancien, nouveau)
    # on retire les caractères non affichables (emojis, etc.)
    return ligne.encode("cp1252", errors="ignore").decode("cp1252").strip()


def _donnees(stocks, kpi, filtres):
    fiches = []
    for s in list(stocks)[:MAX_STOCKS]:
        p = prevoir_stock(s)
        prochaine = None
        if p["disponible"]:
            futures = [e for e in p["echeances"] if not e["deja_atteint"] and e["jours"] is not None]
            prochaine = futures[0] if futures else None
        fiches.append({"stock": s, "prevision": p, "prochaine": prochaine})
    entete = (
        f"Filtres du rapport : {filtres}\n"
        f"Total : {kpi['total']} stock(s), {kpi['nb_alertes']} en alerte, "
        f"remplissage global {float(kpi['taux_global']):.1f} %, "
        f"{float(kpi['volume_occupe']):.4f} m³ occupés sur {float(kpi['capacite_totale']):.3f} m³.\n"
        "Détail :\n"
    )
    return entete + "\n".join(_ligne(f) for f in fiches)


def resume_ia(stocks, kpi, filtres=""):
    """Liste de phrases rédigées par Gemini, ou None si l'IA ne répond pas."""
    stocks = list(stocks)
    cle = os.environ.get("GEMINI_API_KEY", "").strip()
    if not stocks or not cle:
        return None
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=cle, http_options=types.HttpOptions(timeout=DELAI_MS))
        reponse = client.models.generate_content(
            model=os.environ.get("GEMINI_MODEL", MODELE_PAR_DEFAUT),
            contents=_donnees(stocks, kpi, filtres),
            config=types.GenerateContentConfig(
                system_instruction=CONSIGNES, temperature=0.3, max_output_tokens=1024,
            ),
        )
        texte = getattr(reponse, "text", None) or ""
        phrases = [p for p in (_nettoyer(l) for l in texte.splitlines()) if p]
        return phrases[:MAX_PHRASES] or None
    except Exception as erreur:
        logger.warning("Résumé IA du PDF indisponible (%s), résumé automatique utilisé.", erreur)
        return None