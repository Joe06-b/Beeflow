import os
from datetime import date
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_groq import ChatGroq

from .capacite import calculer_capacite_occupation


RACINE_PROJET = Path(__file__).resolve().parent.parent
FICHIER_ENV = RACINE_PROJET / ".env"
MODELE_GROQ_PAR_DEFAUT = "openai/gpt-oss-20b"
SECTIONS_FICHE = (
    ("Portrait de la ruche", "hive", "is-portrait"),
    ("Points d'attention", "eye", "is-watch"),
    ("Recommandations", "check", "is-advice"),
)


class FicheIntelligenteErreur(RuntimeError):
    """Erreur affichable sans exposer la clé ni les détails internes de Groq."""


PROMPT_FICHE = ChatPromptTemplate.from_messages(
    [
        (
            "human",
            """Tu es un assistant apicole prudent. Rédige en français une fiche descriptive
personnalisée, claire et utile à partir exclusivement des données fournies.

Contraintes obligatoires :
- N'invente aucune maladie, mesure sanitaire, production de miel ou donnée météo.
- Ne pose pas de diagnostic médical ou sanitaire.
- Si une information ne permet pas une conclusion, indique-le avec prudence.
- Produis entre 170 et 230 mots en texte simple.
- Utilise exactement ces trois titres, chacun sur sa propre ligne :
Portrait de la ruche
Points d'attention
Recommandations
- Donne des recommandations d'observation concrètes, sans présenter une estimation comme une certitude.

Données disponibles :
Code : {code_ruche}
Type : {type_ruche}
Race d'abeilles : {race_abeilles}
Date d'installation : {date_installation}
Ancienneté : {anciennete_jours} jours
Reine présente : {presence_reine}
Population estimée : {nombre_abeilles} abeilles
État enregistré ou prédit : {etat_predit}
État de capacité estimé : {etat_capacite}
Taux d'occupation estimé : {taux_occupation}
Marge avant le seuil estimé : {capacite_restante}""",
        ),
    ]
)


def donnees_descriptives_ruche(ruche):
    capacite = calculer_capacite_occupation(ruche)
    anciennete = max((date.today() - ruche.date_installation).days, 0)
    taux = capacite.get("taux_occupation")
    marge = capacite.get("capacite_restante")
    return {
        "code_ruche": ruche.code_ruche,
        "type_ruche": ruche.type_label,
        "race_abeilles": ruche.race_label,
        "date_installation": ruche.date_installation.strftime("%d/%m/%Y"),
        "anciennete_jours": anciennete,
        "presence_reine": "Oui" if ruche.presence_reine else "Non",
        "nombre_abeilles": ruche.nombre_abeilles,
        "etat_predit": ruche.get_etat_predit_display(),
        "etat_capacite": capacite["etat"],
        "taux_occupation": f"{taux:.1f} %" if taux is not None else "Non calculable",
        "capacite_restante": (
            f"{marge} abeilles" if marge is not None else "Non calculable"
        ),
    }


def structurer_fiche_intelligente(description):
    """Transforme la réponse texte de Groq en sections faciles à présenter."""
    sections = []
    titre_courant = None
    icone_courante = "note"
    classe_courante = "is-generic"
    contenu = []

    def ajouter_section():
        texte = "\n".join(contenu).strip()
        if titre_courant and texte:
            sections.append(
                {
                    "titre": titre_courant,
                    "icone": icone_courante,
                    "classe": classe_courante,
                    "contenu": texte,
                }
            )

    def normaliser_titre(valeur):
        valeur = valeur.strip("#* _:.-").replace("’", "'").replace("'", " ")
        return " ".join(valeur.split()).casefold()

    for ligne in description.replace("\r\n", "\n").split("\n"):
        ligne_nettoyee = ligne.strip()
        titre_normalise = normaliser_titre(ligne_nettoyee)
        section_trouvee = next(
            (
                (titre, icone, classe)
                for titre, icone, classe in SECTIONS_FICHE
                if titre_normalise == normaliser_titre(titre)
            ),
            None,
        )
        if section_trouvee:
            ajouter_section()
            titre_courant, icone_courante, classe_courante = section_trouvee
            contenu = []
        elif ligne_nettoyee:
            contenu.append(ligne_nettoyee)

    ajouter_section()
    if sections:
        return sections
    return [
        {
            "titre": "Description personnalisée",
            "icone": "note",
            "classe": "is-generic",
            "contenu": description.strip(),
        }
    ]


def generer_fiche_intelligente(ruche):
    """Génère à la demande une description sans l'enregistrer en base."""
    load_dotenv(FICHIER_ENV, override=False)
    cle_api = os.getenv("GROQ_API_KEY", "").strip()
    if not cle_api:
        raise FicheIntelligenteErreur(
            "La clé GROQ_API_KEY est absente. Ajoutez-la dans le fichier .env du projet."
        )

    modele = os.getenv("GROQ_MODEL", MODELE_GROQ_PAR_DEFAUT).strip()
    try:
        llm = ChatGroq(
            model=modele,
            api_key=cle_api,
            temperature=0.25,
            max_tokens=1_200,
            timeout=30,
            max_retries=2,
            reasoning_effort="low",
            model_kwargs={"include_reasoning": False},
        )
        chaine = PROMPT_FICHE | llm | StrOutputParser()
        description = chaine.invoke(donnees_descriptives_ruche(ruche)).strip()
    except Exception as erreur:
        raise FicheIntelligenteErreur(
            "La génération Groq est momentanément indisponible. Vérifiez la clé, la connexion et le quota."
        ) from erreur

    if not description:
        raise FicheIntelligenteErreur("Groq n'a retourné aucune description pour cette ruche.")
    return description

