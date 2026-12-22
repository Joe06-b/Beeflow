"""
Vues de l'évaluation automatique des zones (US 5.10).

Les vues ne contiennent aucun calcul : tout passe par environnementapp/ia/.
Le score ne dépend d'aucun service externe ; la reformulation Groq n'est
utilisée que si elle est configurée ET explicitement demandée.
"""

from functools import wraps

from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from .ia import explication_llm
from .ia import preferences as pref
from .ia.evaluation import (
    COMPLETUDE_MINIMALE,
    LIBELLES,
    ORDRE_CRITERES,
    PLAFOND_RISQUE_CRITIQUE,
    POIDS_EXPERTS,
    SEUILS_CLASSES,
    VERSION_FORMULE,
)
from .ia.service_evaluation import (
    composer_plan,
    evaluer_toutes_les_zones,
    tableau_evaluations,
)
from .models import ClasseEvaluation, ComparaisonZones, Environnement

FO_DIR = "frontoffice/environnementapp/"
BO_DIR = "backoffice/environnementapp/"


def _contexte_evaluation(url_detail):
    lignes = tableau_evaluations()
    plan = composer_plan(lignes, url_detail)
    return {
        "lignes": lignes,
        "plan": plan,
        "points_plan": plan["points"],
        "largeur_plan": plan["largeur"],
        "hauteur_plan": plan["hauteur"],
        "nb_evaluees": sum(1 for l in lignes if l["evaluation"]),
        "nb_a_recalculer": sum(1 for l in lignes if not l["a_jour"]),
        "nb_sans_position": sum(1 for l in lignes if l["x"] is None),
        "poids": [(LIBELLES[n], POIDS_EXPERTS[n]) for n in ORDRE_CRITERES],
        "seuils": [(seuil, ClasseEvaluation(classe).label) for seuil, classe in SEUILS_CLASSES],
        "completude_minimale": COMPLETUDE_MINIMALE,
        "plafond_critique": PLAFOND_RISQUE_CRITIQUE,
        "version_formule": VERSION_FORMULE,
        "groq_disponible": explication_llm.groq_configure(),
    }


def _message_recalcul(request, resume):
    if not resume["total"]:
        messages.info(request, "Aucune zone à évaluer.")
    elif resume["creees"]:
        messages.success(
            request,
            f"{resume['creees']} nouvelle(s) évaluation(s) enregistrée(s) ; "
            f"{resume['a_jour']} zone(s) déjà à jour.",
        )
    else:
        messages.info(request, "Toutes les évaluations sont déjà à jour.")


# ---------------------------------------------------------------------------
# Politique d'accès : consultation LIBRE (front et back-office) ; toute
# écriture de l'US 5.10 (calcul, recalcul forcé, Groq, comparaisons) est
# réservée aux ADMINISTRATEURS et vérifiée côté serveur.
# ---------------------------------------------------------------------------

def est_administrateur(user):
    """Même définition que le projet (UtilisateursApp.mixins.AdminRequisMixin :
    role == 'admin'), plus le superutilisateur Django."""
    return bool(
        user.is_authenticated
        and (getattr(user, "role", None) == "admin" or user.is_superuser)
    )


def _refuser(request, page):
    """Visiteur : connexion puis retour sur `page`. Connecté non
    administrateur : 403. Dans les deux cas, rien n'est écrit."""
    if not request.user.is_authenticated:
        return redirect_to_login(reverse(page))
    raise PermissionDenied("Action réservée aux administrateurs.")


def ecriture_admin(page):
    def decorateur(vue):
        @wraps(vue)
        def enveloppe(request, *args, **kwargs):
            if not est_administrateur(request.user):
                return _refuser(request, page)
            return vue(request, *args, **kwargs)
        return enveloppe
    return decorateur


# ---------------------------------------------------------------------------
# Front-office
# ---------------------------------------------------------------------------

def fo_evaluation(request):
    """Consultation libre : plan, classement, scores et détails. Aucun
    bouton de calcul (les calculs se font depuis le tableau de bord)."""
    contexte = _contexte_evaluation("environnement:detail")
    contexte["peut_calculer"] = False
    return render(request, FO_DIR + "evaluation.html", contexte)


@require_POST
@ecriture_admin("environnement:evaluation")
def fo_recalculer(request):
    # Plus aucun bouton n'y mène depuis le front-office ; la route reste
    # protégée (administrateurs seulement). Ni recalcul forcé ni Groq ici.
    resume = evaluer_toutes_les_zones()
    _message_recalcul(request, resume)
    return redirect("environnement:evaluation")


# ---------------------------------------------------------------------------
# Back-office
# ---------------------------------------------------------------------------

def _contexte_bo(page_title, **extra):
    return {"page_title": page_title, "active_page": "environnement", **extra}


def bo_evaluation(request):
    contexte = _contexte_evaluation("environnement_bo:detail")
    contexte["apprentissage"] = pref.etat_apprentissage()
    contexte["peut_calculer"] = est_administrateur(request.user)
    return render(
        request, BO_DIR + "evaluation.html",
        _contexte_bo("Évaluation des zones", **contexte),
    )


@require_POST
@ecriture_admin("environnement_bo:evaluation")
def bo_recalculer(request):
    resume = evaluer_toutes_les_zones(
        forcer=request.POST.get("forcer") == "1",
        avec_groq=request.POST.get("groq") == "1",
    )
    _message_recalcul(request, resume)
    return redirect("environnement_bo:evaluation")


def _zones_paire(en_cours):
    zones = Environnement.objects.in_bulk([en_cours["gauche"], en_cours["droite"]])
    return zones.get(en_cours["gauche"]), zones.get(en_cours["droite"])


def bo_comparer(request):
    """Comparaison de deux zones par un juge (préparation de l'apprentissage)."""
    session = request.session

    if not est_administrateur(request.user):
        # Consultation seule : ni paire proposée, ni écriture.
        if request.method == "POST":
            return _refuser(request, "environnement_bo:comparer")
        return render(
            request, BO_DIR + "comparer.html",
            _contexte_bo("Comparer des zones", reserve_admin=True,
                         apprentissage=pref.etat_apprentissage()),
        )

    juge = pref.pseudonyme_juge(session, request.user)

    if request.method == "POST":
        if request.POST.get("action") == "nouvelle_serie":
            pref.session_comparaison(session, nouvelle=True)
            messages.info(request, "Nouvelle série de comparaisons démarrée.")
            return redirect("environnement_bo:comparer")

        session_id = pref.session_comparaison(session)
        en_cours = session.get(pref.CLE_EN_COURS)
        choix = request.POST.get("choix")
        if not en_cours or choix not in ("gauche", "droite", "equivalent"):
            messages.warning(request, "Comparaison expirée ou choix invalide : une nouvelle paire est proposée.")
            session.pop(pref.CLE_EN_COURS, None)
            return redirect("environnement_bo:comparer")

        # Le formulaire renvoie la paire qu'il affichait : si elle ne correspond
        # plus à la paire en cours (autre onglet, double envoi), on refuse
        # plutôt que d'attribuer le choix à une autre paire.
        if (request.POST.get("gauche"), request.POST.get("droite")) != (
            str(en_cours["gauche"]), str(en_cours["droite"])
        ):
            messages.warning(request, "Cette paire n'est plus celle en cours : jugement non enregistré.")
            return redirect("environnement_bo:comparer")

        gauche, droite = _zones_paire(en_cours)
        if gauche is None or droite is None:
            messages.warning(request, "Une des zones a été supprimée entre-temps : jugement non enregistré.")
        else:
            controle_de = None
            if en_cours.get("controle_de"):
                controle_de = ComparaisonZones.objects.filter(
                    uuid=en_cours["controle_de"]
                ).first()
            try:
                pref.enregistrer_jugement(
                    gauche, droite, choix, juge, session_id, controle_de=controle_de,
                )
                messages.success(request, "Jugement enregistré.")
            except (IntegrityError, ValidationError):
                # Paire déjà jugée dans cette série (envoi simultané) ou
                # contrôle incohérent : les contraintes du modèle protègent
                # les données, rien n'est ajouté.
                messages.warning(request, "Jugement refusé : cette paire a déjà été jugée dans cette série.")
        session.pop(pref.CLE_EN_COURS, None)
        return redirect("environnement_bo:comparer")

    session_id = pref.session_comparaison(session)
    en_cours = session.get(pref.CLE_EN_COURS)
    gauche = droite = None
    if en_cours:
        gauche, droite = _zones_paire(en_cours)
    if gauche is None or droite is None:
        en_cours = pref.prochaine_paire(juge, session_id)
        if en_cours:
            session[pref.CLE_EN_COURS] = en_cours
            gauche, droite = _zones_paire(en_cours)
        else:
            session.pop(pref.CLE_EN_COURS, None)

    return render(
        request, BO_DIR + "comparer.html",
        _contexte_bo(
            "Comparer des zones",
            juge=juge,
            gauche=gauche,
            droite=droite,
            nb_jugements_session=ComparaisonZones.objects.filter(
                juge=juge, session=session_id
            ).count(),
            apprentissage=pref.etat_apprentissage(),
        ),
    )
