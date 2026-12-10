"""
Chatbot « Abeille » (front office) : assistante du module Gestion du stock.

- Elle répond en français aux questions sur les stocks (niveaux, alertes, place libre, prévisions).
- Elle LIT les données (instantané envoyé à Gemini) mais ne peut RIEN modifier.
- La clé API est lue dans le fichier .env (GEMINI_API_KEY), jamais écrite dans le code.
- Si Gemini est indisponible (pas de clé, pas d'Internet, quota, délai dépassé),
  une réponse de secours est construite sans IA à partir des mêmes données.
"""
import logging
import os
import re
import unicodedata

from django.conf import settings

from ..models import UNITE, Stock, formater
from .prevision import prevoir_stock

logger = logging.getLogger(__name__)

# Lecture du .env propre au module (sans modifier settings.py du groupe)
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(settings.BASE_DIR, ".env"), override=False)
except ImportError:  # python-dotenv absent : on utilise seulement les variables d'environnement
    pass

MODELE_PAR_DEFAUT = "gemini-3.5-flash-lite"
DELAI_MS = 45000          # 45 s maximum pour une réponse
MAX_TOURS = 6             # nombre d'échanges gardés en mémoire (session)
MAX_STOCKS = 60           # taille maximale de l'instantané envoyé à l'IA
MAX_MESSAGE = 500         # longueur maximale d'une question

CONSIGNES = """Tu es « Abeille », l'assistante du module Gestion des stocks de l'application apicole BeeFlow.
Règles :
- Réponds en français, de façon courte et claire (5 phrases maximum ou une petite liste).
- Utilise UNIQUEMENT les données ci-dessous. Si une information n'y est pas, dis-le simplement.
- Les volumes sont en m³. Cite les noms exacts des stocks.
- Tu ne peux rien modifier : pour ajouter, modifier ou supprimer, indique le bouton à utiliser dans l'application.
- Si la question n'a rien à voir avec les stocks ou l'apiculture, recentre poliment la conversation.
- N'invente jamais de chiffres.

Données actuelles des stocks :
{donnees}"""


# ---------------------------------------------------------------------------
# Instantané des données (lecture seule)
# ---------------------------------------------------------------------------
def _fiches_stocks():
    fiches = []
    for s in Stock.objects.order_by("nom_stock")[:MAX_STOCKS]:
        p = prevoir_stock(s)
        prochaine = None
        if p["disponible"]:
            futures = [e for e in p["echeances"] if not e["deja_atteint"] and e["jours"] is not None]
            if futures:
                prochaine = futures[0]
        fiches.append({"stock": s, "prevision": p, "prochaine": prochaine})
    return fiches


def _ligne(f):
    s, p, e = f["stock"], f["prevision"], f["prochaine"]
    texte = (
        f"- {s.nom_stock} | type {s.get_type_stock_display()} | emplacement {s.emplacement or '-'} | "
        f"{formater(s.quantite_actuelle or 0)} / {formater(s.capacite_max)} {UNITE} "
        f"({formater(s.taux_remplissage or 0)} %) | statut {s.get_statut_display()} | "
        f"seuils {formater(s.seuil_alerte_min)} à {formater(s.seuil_alerte_max)} {UNITE} | "
        f"libre {formater(s.espace_libre)} {UNITE} | {s.nb_produits} produit(s)"
    )
    if p["disponible"]:
        texte += f" | tendance {p['tendance_libelle'].lower()} ({p['vitesse_texte']})"
    if e:
        texte += f" | prévision : {e['libelle'].lower()} dans {e['jours']} jours ({e['date']:%d/%m/%Y})"
    return texte


def instantane():
    fiches = _fiches_stocks()
    if not fiches:
        return [], "Aucun stock n'est enregistré."
    return fiches, "\n".join(_ligne(f) for f in fiches)


# ---------------------------------------------------------------------------
# Réponse avec Gemini
# ---------------------------------------------------------------------------
def _appeler_gemini(message, historique, donnees):
    cle = os.environ.get("GEMINI_API_KEY", "").strip()
    if not cle:
        raise RuntimeError("GEMINI_API_KEY absente du fichier .env")

    from google import genai
    from google.genai import errors, types

    client = genai.Client(
        api_key=cle,
        http_options=types.HttpOptions(
            timeout=DELAI_MS,
            # nouvelle tentative automatique si Google est surchargé (429 / 503)
            retry_options=types.HttpRetryOptions(attempts=2, initial_delay=1.0, http_status_codes=[429, 503]),
        ),
    )
    contenus = [
        types.Content(role=t["role"], parts=[types.Part(text=t["texte"])])
        for t in historique
    ]
    contenus.append(types.Content(role="user", parts=[types.Part(text=message)]))

    def generer(reflexion_courte):
        config = {
            "system_instruction": CONSIGNES.format(donnees=donnees),
            "temperature": 0.3,
            "max_output_tokens": 2048,
        }
        if reflexion_courte:
            # réflexion minimale : réponse beaucoup plus rapide (questions simples sur les stocks)
            config["thinking_config"] = types.ThinkingConfig(thinking_level=types.ThinkingLevel.MINIMAL)
        return client.models.generate_content(
            model=os.environ.get("GEMINI_MODEL", MODELE_PAR_DEFAUT),
            contents=contenus,
            config=types.GenerateContentConfig(**config),
        )

    try:
        reponse = generer(reflexion_courte=True)
    except errors.ClientError as erreur:
        if erreur.code != 400:          # 400 = ce modèle ne gère pas le réglage de réflexion
            raise
        reponse = generer(reflexion_courte=False)

    texte = (reponse.text or "").strip()
    if not texte:
        raise RuntimeError("Réponse vide de Gemini")
    return texte

# ---------------------------------------------------------------------------
# Réponse de secours (sans IA)
# ---------------------------------------------------------------------------
def _normaliser(texte):
    texte = unicodedata.normalize("NFD", texte.lower())
    return "".join(c for c in texte if unicodedata.category(c) != "Mn")


def repondre_sans_ia(message, fiches):
    if not fiches:
        return "Aucun stock n'est enregistré pour le moment. Utilisez « Nouveau stock » pour en créer un."
    q = _normaliser(message)

    for f in fiches:                                    # question sur un stock précis
        if _normaliser(f["stock"].nom_stock) in q:
            return "Voici ce que je sais :\n" + _ligne(f)[2:].replace(" | ", "\n")

    if re.search(r"alerte|probleme|attention|surveill", q):
        alertes = [f for f in fiches if f["stock"].statut != Stock.Statut.NORMAL]
        if not alertes:
            return "Aucun stock n'est en alerte : tout est dans la zone normale."
        return "Stocks en alerte :\n" + "\n".join(
            f"• {f['stock'].nom_stock} : {f['stock'].get_statut_display()} "
            f"({formater(f['stock'].quantite_actuelle or 0)} / {formater(f['stock'].capacite_max)} {UNITE})"
            for f in alertes
        )

    if re.search(r"place|libre|espace|ranger|plein", q):
        tri = sorted(fiches, key=lambda f: f["stock"].espace_libre, reverse=True)[:3]
        return "Stocks avec le plus de place libre :\n" + "\n".join(
            f"• {f['stock'].nom_stock} : {formater(f['stock'].espace_libre)} {UNITE} libres" for f in tri
        )

    if re.search(r"prevision|prevoir|quand|bientot|vide|futur|echeance", q):
        futures = sorted([f for f in fiches if f["prochaine"]], key=lambda f: f["prochaine"]["jours"])[:3]
        if not futures:
            return "Aucune échéance n'est prévue dans les 6 prochains mois."
        return "Prochaines échéances prévues :\n" + "\n".join(
            f"• {f['stock'].nom_stock} : {f['prochaine']['libelle'].lower()} dans {f['prochaine']['jours']} jours"
            for f in futures
        )

    total_occupe = sum((f["stock"].quantite_actuelle or 0) for f in fiches)
    total_capacite = sum(f["stock"].capacite_max for f in fiches)
    return (
        f"Vous avez {len(fiches)} stock(s) : {formater(total_occupe)} {UNITE} occupés sur "
        f"{formater(total_capacite)} {UNITE}. Demandez-moi par exemple : « Quels stocks sont en alerte ? », "
        "« Où reste-t-il de la place ? » ou « Quand un stock sera-t-il vide ? »."
    )


# ---------------------------------------------------------------------------
# Point d'entrée
# ---------------------------------------------------------------------------
def repondre(message, historique=None):
    """Retourne (texte, source) avec source = "gemini" ou "secours"."""
    message = (message or "").strip()[:MAX_MESSAGE]
    historique = (historique or [])[-2 * MAX_TOURS:]
    fiches, donnees = instantane()
    try:
        return _appeler_gemini(message, historique, donnees), "gemini"
    except Exception as erreur:  # pas de clé, réseau, quota, délai, modèle inconnu...
        logger.warning("Abeille : Gemini indisponible (%s), réponse de secours.", erreur)
        return repondre_sans_ia(message, fiches), "secours"