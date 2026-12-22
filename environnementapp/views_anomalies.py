"""Vues de la détection des anomalies environnementales (US 5.11).

Politique d'accès identique à l'US 5.10 : consultation libre (front et
back-office) ; toute écriture (décision, adoption ou rejet d'un modèle,
lancement d'une détection ou d'un contrôle) est réservée aux
ADMINISTRATEURS et vérifiée côté serveur, en POST avec jeton CSRF.

Les vues ne contiennent aucun calcul : tout passe par ia/anomalies/.
Une anomalie est une situation inhabituelle, jamais une alerte de danger.
"""

from datetime import date

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Max, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .ia.anomalies import (
    controle_saisies,
    decisions,
    detection,
    ingestion_era5,
    modele_if,
    suivi,
    variables as var,
)
from .ia.anomalies.constantes import DELAI_REANALYSE_JOURS, LIBELLES_JOUR
from .ia.anomalies.explication import centile_tronque
from .models import (
    AnomalieEnvironnementale,
    DecisionModele,
    Environnement,
    EtatExecution,
    ExecutionDetection,
    FamilleAnomalie,
    GraviteAnomalie,
    MesureAnomalie,
    MethodeDetection,
    ModeleIA,
    StatutAnomalie,
    TypeModeleIA,
)
from .views_evaluation import ecriture_admin, est_administrateur

FO_DIR = "frontoffice/environnementapp/"
BO_DIR = "backoffice/environnementapp/"
PAR_PAGE_FO = 12
PAR_PAGE_BO = 20

CSS_GRAVITE = {
    GraviteAnomalie.INFORMATION: "is-neutral",
    GraviteAnomalie.A_VERIFIER: "is-warn",
    GraviteAnomalie.IMPORTANTE: "is-bad",
}
CSS_STATUT = {
    StatutAnomalie.NOUVELLE: "is-warn",
    StatutAnomalie.CONFIRMEE: "is-good",
    StatutAnomalie.ARTEFACT: "is-neutral",
    StatutAnomalie.NON_VERIFIABLE: "is-neutral",
    StatutAnomalie.TRAITEE: "is-good",
}
# Libellés côté front-office (« nouvelle » = pas encore examinée).
LIBELLE_STATUT_FO = {
    StatutAnomalie.NOUVELLE: "À examiner",
    StatutAnomalie.CONFIRMEE: "Confirmée",
    StatutAnomalie.NON_VERIFIABLE: "Non vérifiable",
    StatutAnomalie.TRAITEE: "Traitée",
}
LIBELLES_CATEGORIES_SAISIE = {k: v[0] for k, v in controle_saisies.CATEGORIES.items()}


# ---------------------------------------------------------------------------
# Préparation de l'affichage
# ---------------------------------------------------------------------------

def _date_iso(texte):
    try:
        return date.fromisoformat(texte)
    except (TypeError, ValueError):
        return None


def presenter(anomalie):
    """Données d'affichage d'une anomalie (sans calcul métier)."""
    valeurs = anomalie.valeurs or {}
    debut = _date_iso(valeurs.get("debut_local")) or timezone.localtime(anomalie.moment_concerne).date()
    fin = _date_iso(valeurs.get("fin_locale")) or (
        timezone.localtime(anomalie.fin_periode).date() if anomalie.fin_periode else debut)
    variables = valeurs.get("variables") or {}
    contributions = []
    for groupe, part in sorted((anomalie.contributions or {}).items(), key=lambda kv: -kv[1]):
        detail = variables.get(groupe, {})
        contributions.append({
            "groupe": groupe,
            "libelle": var.LIBELLES_GROUPES.get(groupe, groupe),
            "part": part,
            "largeur": max(0.0, min(100.0, float(part))),
            "detail": detail,
            "centile_saisonnier": centile_tronque(detail.get("centile_saisonnier")),
        })
    return {
        "objet": anomalie,
        "debut": debut,
        "fin": fin,
        "episode": fin != debut,
        "nb_jours": (fin - debut).days + 1,
        "css_gravite": CSS_GRAVITE.get(anomalie.gravite, "is-neutral"),
        "css_statut": CSS_STATUT.get(anomalie.statut, "is-neutral"),
        "libelle_statut_fo": LIBELLE_STATUT_FO.get(anomalie.statut, anomalie.get_statut_display()),
        "centile": centile_tronque(anomalie.centile),
        "contributions": contributions,
        "principales": [c for c in contributions if c["part"] >= 10][:3],
        "categorie_saisie": valeurs.get("categorie_libelle"),
        "est_meteo": anomalie.famille == FamilleAnomalie.METEO,
        "jour_pic": _date_iso(valeurs.get("jour_pic")),
        "jours": [{"date": _date_iso(j.get("date")), "score": j.get("score"),
                   "centile": centile_tronque(j.get("centile")),
                   "pic": j.get("date") == valeurs.get("jour_pic")}
                  for j in valeurs.get("jours") or []],
        "cellule": valeurs.get("cellule"),
        "sources": [{"libelle": LIBELLES_JOUR.get(nom, nom),
                     "source": "ERA5-Land" if s.get("source") == "era5_land" else "ERA5",
                     "latitude": s.get("latitude"), "longitude": s.get("longitude")}
                    for nom, s in (valeurs.get("sources_variables") or {}).items()],
        "source_explication": valeurs.get("source_explication", "automatique"),
        "annees_apprentissage": valeurs.get("annees_apprentissage"),
    }


def _graphiques(anomalie):
    """Données JSON des graphiques (contexte ±15 jours autour de l'épisode)."""
    contexte = (anomalie.valeurs or {}).get("contexte")
    if not contexte:
        return None
    valeurs = anomalie.valeurs
    return {
        "dates": contexte["dates"],
        "debut": valeurs.get("debut_local"),
        "fin": valeurs.get("fin_locale"),
        "seuil": contexte.get("seuil"),
        "scores": contexte.get("scores"),
        "variables": contexte.get("variables"),
        "libelles": {"t_max": var.LIBELLES_GROUPES["t_max"], "t_min": var.LIBELLES_GROUPES["t_min"],
                     "hr_moy": var.LIBELLES_GROUPES["hr_moy"], "precip": var.LIBELLES_GROUPES["precip"],
                     "vent_max": var.LIBELLES_GROUPES["vent_max"]},
        "unites": {"t_max": "°C", "t_min": "°C", "hr_moy": "%", "precip": "mm", "vent_max": "km/h"},
    }


def _etat_zones():
    """Pour chaque zone : cellule, modèle actif, dernière analyse."""
    actifs = {m.cle_cellule: m for m in ModeleIA.objects.filter(
        type=TypeModeleIA.ISOLATION_FOREST, actif=True).defer("jeu_donnees_binaire", "fichier")}
    dernieres = dict(ExecutionDetection.objects.filter(etat=EtatExecution.TERMINEE)
                     .values_list("cle_cellule").annotate(d=Max("lancee_le")))
    etats = []
    for zone in Environnement.objects.order_by("nomZone"):
        cle = ingestion_era5.cle_cellule_de_zone(zone)
        modele = actifs.get(cle) if cle else None
        if cle is None:
            etat, raison = "insuffisant", "Aucune série climatique importée pour la cellule de cette zone."
        elif modele is None:
            etat, raison = "insuffisant", "Aucun modèle adopté pour la cellule de cette zone."
        else:
            etat, raison = "suivie", ""
        etats.append({"zone": zone, "cellule": cle, "modele": modele, "etat": etat,
                      "raison": raison, "derniere_analyse": dernieres.get(cle)})
    return etats


# ---------------------------------------------------------------------------
# Filtres
# ---------------------------------------------------------------------------

def _filtrer(request, anomalies, avec_statut=True):
    g = request.GET
    filtres = {}
    zone = g.get("zone", "").strip()
    if zone.isdigit():
        anomalies = anomalies.filter(zone_id=int(zone))
        filtres["zone"] = int(zone)
    q = g.get("q", "").strip()
    if q:
        anomalies = anomalies.filter(zone__nomZone__icontains=q)
        filtres["q"] = q
    for cle, champ, choix in (("famille", "famille", FamilleAnomalie),
                              ("gravite", "gravite", GraviteAnomalie),
                              ("methode", "methode", MethodeDetection),
                              ("mesure", "mesure", MesureAnomalie)):
        valeur = g.get(cle, "")
        if valeur in choix.values:
            anomalies = anomalies.filter(**{champ: valeur})
            filtres[cle] = valeur
    if avec_statut and g.get("statut", "") in StatutAnomalie.values:
        anomalies = anomalies.filter(statut=g["statut"])
        filtres["statut"] = g["statut"]
    modele = g.get("modele", "")
    if modele.isdigit():
        anomalies = anomalies.filter(modele_id=int(modele))
        filtres["modele"] = int(modele)
    debut, fin = _date_iso(g.get("debut")), _date_iso(g.get("fin"))
    if debut and fin and debut > fin:
        debut, fin = fin, debut
    if debut:
        anomalies = anomalies.filter(Q(fin_periode__date__gte=debut)
                                     | Q(fin_periode__isnull=True, moment_concerne__date__gte=debut))
        filtres["debut"] = debut.isoformat()
    if fin:
        anomalies = anomalies.filter(moment_concerne__date__lte=fin)
        filtres["fin"] = fin.isoformat()
    return anomalies, filtres


def _params(filtres):
    from urllib.parse import urlencode
    return urlencode({k: v for k, v in filtres.items() if v not in ("", None)})


def _options():
    return {
        "zones": Environnement.objects.order_by("nomZone").only("pk", "nomZone"),
        "familles": FamilleAnomalie.choices,
        "gravites": GraviteAnomalie.choices,
        "methodes": MethodeDetection.choices,
        "statuts": StatutAnomalie.choices,
        "mesures": MesureAnomalie.choices,
    }


def _page(request, queryset, par_page):
    page = Paginator(queryset, par_page).get_page(request.GET.get("page"))
    page.lignes = [presenter(a) for a in page.object_list]
    return page


# ---------------------------------------------------------------------------
# Front-office
# ---------------------------------------------------------------------------

def _visibles_fo():
    """Le front-office ne montre pas les anomalies rejetées (artefacts)."""
    return (AnomalieEnvironnementale.objects.exclude(statut=StatutAnomalie.ARTEFACT)
            .select_related("zone", "modele", "execution")
            .defer("modele__jeu_donnees_binaire", "modele__fichier")
            .order_by("-moment_concerne", "-id"))


def fo_anomalies(request):
    toutes = _visibles_fo()
    anomalies, filtres = _filtrer(request, toutes, avec_statut=False)
    etats = _etat_zones()
    zone_filtree = next((e for e in etats if e["zone"].pk == filtres.get("zone")), None)
    contexte = {
        "page": _page(request, anomalies, PAR_PAGE_FO),
        "filtres": filtres,
        "params": _params(filtres),
        "nb_resultats": anomalies.count(),
        "nb_total": toutes.count(),
        "nb_importantes": toutes.filter(gravite=GraviteAnomalie.IMPORTANTE).count(),
        "nb_a_examiner": toutes.filter(statut=StatutAnomalie.NOUVELLE).count(),
        "nb_zones_concernees": toutes.values("zone").distinct().count(),
        "etats": etats,
        "nb_zones_suivies": sum(1 for e in etats if e["etat"] == "suivie"),
        "zones_insuffisantes": [e for e in etats if e["etat"] != "suivie"],
        "zone_filtree": zone_filtree,
        "derniere_analyse": ExecutionDetection.objects.filter(
            etat=EtatExecution.TERMINEE).aggregate(d=Max("lancee_le"))["d"],
        "delai_reanalyse": DELAI_REANALYSE_JOURS,
        **_options(),
    }
    return render(request, FO_DIR + "anomalies.html", contexte)


def fo_anomalie_detail(request, pk):
    anomalie = get_object_or_404(_visibles_fo(), pk=pk)
    return render(request, FO_DIR + "anomalie_detail.html", {
        "a": presenter(anomalie),
        "graphiques": _graphiques(anomalie),
        "delai_reanalyse": DELAI_REANALYSE_JOURS,
    })


# ---------------------------------------------------------------------------
# Back-office
# ---------------------------------------------------------------------------

def _contexte_bo(page_title, **extra):
    return {"page_title": page_title, "active_page": "environnement", **extra}


def _toutes_bo():
    return (AnomalieEnvironnementale.objects.select_related("zone", "modele", "execution")
            .defer("modele__jeu_donnees_binaire", "modele__fichier")
            .order_by("-moment_concerne", "-id"))


def bo_anomalies(request):
    toutes = _toutes_bo()
    anomalies, filtres = _filtrer(request, toutes)
    par_statut = dict(toutes.values_list("statut").annotate(n=Count("id")))
    modeles = ModeleIA.objects.filter(type=TypeModeleIA.ISOLATION_FOREST).defer(
        "jeu_donnees_binaire", "fichier")
    etats = _etat_zones()
    contexte = _contexte_bo(
        "Anomalies environnementales",
        page=_page(request, anomalies, PAR_PAGE_BO),
        filtres=filtres, params=_params(filtres),
        nb_resultats=anomalies.count(), nb_total=toutes.count(),
        statuts_compte=[(v, l, par_statut.get(v, 0), CSS_STATUT[v]) for v, l in StatutAnomalie.choices],
        nb_importantes=toutes.filter(gravite=GraviteAnomalie.IMPORTANTE).count(),
        nb_meteo=toutes.filter(famille=FamilleAnomalie.METEO).count(),
        nb_saisie=toutes.filter(famille=FamilleAnomalie.SAISIE).count(),
        nb_modeles_actifs=modeles.filter(actif=True).count(),
        nb_candidats=modeles.filter(decision=DecisionModele.CANDIDAT).count(),
        executions=ExecutionDetection.objects.select_related("modele").defer(
            "modele__jeu_donnees_binaire", "modele__fichier")[:8],
        zones_insuffisantes=[e for e in etats if e["etat"] != "suivie"],
        modeles_choix=modeles.order_by("cle_cellule", "-version"),
        peut_ecrire=est_administrateur(request.user),
        **_options(),
    )
    return render(request, BO_DIR + "anomalies.html", contexte)


def bo_anomalie_detail(request, pk):
    anomalie = get_object_or_404(_toutes_bo(), pk=pk)
    return render(request, BO_DIR + "anomalie_detail.html", _contexte_bo(
        "Détail d'une anomalie",
        a=presenter(anomalie),
        graphiques=_graphiques(anomalie),
        decisions=anomalie.decisions.all(),
        statuts=[(v, l) for v, l in StatutAnomalie.choices if v != anomalie.statut],
        suites=anomalie.suites.select_related("execution").order_by("-detectee_le")[:5],
        delai_reanalyse=DELAI_REANALYSE_JOURS,
        peut_ecrire=est_administrateur(request.user),
    ))


@require_POST
@ecriture_admin("environnement_bo:anomalies")
def bo_decider(request, pk):
    anomalie = get_object_or_404(AnomalieEnvironnementale, pk=pk)
    try:
        decisions.changer_statut(anomalie, request.POST.get("statut", ""), request.user,
                                 request.POST.get("commentaire", ""))
        messages.success(request, "Décision enregistrée et ajoutée à l'historique.")
    except decisions.DecisionRefusee as exc:
        messages.error(request, str(exc))
    return redirect(reverse("environnement_bo:anomalie_detail", args=[pk]) + "#decision")


@require_POST
@ecriture_admin("environnement_bo:anomalies")
def bo_detecter(request):
    executions = detection.detecter_tout(auteur=request.user.get_username(), importer=True,
                                         groq=request.POST.get("groq") == "1")
    creees = sum((e.resume or {}).get("anomalies_creees", 0) for e in executions)
    terminees = sum(1 for e in executions if e.etat == EtatExecution.TERMINEE)
    if not executions:
        messages.info(request, "Aucune cellule climatique importée : aucune détection possible.")
    else:
        messages.success(request, f"Détection terminée : {terminees} cellule(s) analysée(s) sur "
                                  f"{len(executions)}, {creees} nouvelle(s) anomalie(s).")
    return redirect("environnement_bo:anomalies")


@require_POST
@ecriture_admin("environnement_bo:anomalies")
def bo_controler_saisies(request):
    execution = controle_saisies.controler_saisies(auteur=request.user.get_username())
    resume = execution.resume or {}
    messages.success(request, f"Contrôle des relevés terminé : {resume.get('anomalies_creees', 0)} "
                              f"nouvelle(s) anomalie(s) de saisie, {resume.get('deja_connues', 0)} déjà connue(s).")
    return redirect("environnement_bo:anomalies")


def bo_modeles(request):
    return render(request, BO_DIR + "anomalies_modeles.html", _contexte_bo(
        "Modèles de détection des anomalies",
        lignes=suivi.tableau_modeles(),
        peut_ecrire=est_administrateur(request.user),
    ))


def bo_modele_detail(request, pk):
    modele = get_object_or_404(ModeleIA.objects.defer("jeu_donnees_binaire", "fichier"),
                               pk=pk, type=TypeModeleIA.ISOLATION_FOREST)
    ind = suivi.indicateurs(modele)
    evaluation = (modele.metriques or {}).get("evaluation", {})
    noms_methodes = {
        "isolation_forest": "Isolation Forest (modèle)",
        "lof": "Local Outlier Factor",
        "enveloppe_elliptique": "Enveloppe elliptique",
        "ecart_saisonnier_univarie": "Écart saisonnier, variable par variable",
    }
    libelles_injections = {
        "vague_de_chaleur": "Vague de chaleur (+7 °C)",
        "froid_inhabituel": "Froid inhabituel (−7 °C)",
        "pluie_extreme": "Pluie extrême",
        "vent_violent": "Vent violent",
        "combinaison_atypique": "Combinaison atypique",
    }
    methodes = []
    for nom, resultat in (evaluation.get("methodes") or {}).items():
        methodes.append({"nom": noms_methodes.get(nom, nom), "cle": nom, **resultat,
                         "rappels": [(libelles_injections.get(k, k), v) for k, v in resultat["rappel"].items()]})
    return render(request, BO_DIR + "anomalies_modele_detail.html", _contexte_bo(
        "Modèle de détection",
        modele=modele, ind=ind, proposition=suivi.proposition(modele, ind),
        evaluation=evaluation, methodes=methodes,
        injections=[libelles_injections.get(t, t) for t in evaluation.get("types_injection", [])],
        journal=modele.journal.all(),
        executions=modele.executions.all()[:10],
        peut_ecrire=est_administrateur(request.user),
    ))


@require_POST
@ecriture_admin("environnement_bo:anomalies_modeles")
def bo_modele_action(request, pk):
    modele = get_object_or_404(ModeleIA.objects.defer("jeu_donnees_binaire", "fichier"),
                               pk=pk, type=TypeModeleIA.ISOLATION_FOREST)
    action = request.POST.get("action")
    commentaire = request.POST.get("commentaire", "")
    try:
        if action == "adopter":
            decisions.adopter_modele(modele, request.user, commentaire)
            messages.success(request, f"Modèle v{modele.version} adopté : il sera utilisé pour les prochaines détections.")
        elif action == "rejeter":
            decisions.rejeter_modele(modele, request.user, commentaire)
            messages.success(request, f"Modèle v{modele.version} rejeté.")
        elif action == "desactiver":
            decisions.desactiver_modele(modele, request.user, commentaire)
            messages.success(request, f"Modèle v{modele.version} désactivé.")
        elif action == "recalibrer":
            nouveau = suivi.creer_version_recalibree(modele, request.user.get_username())
            messages.success(request, f"Version recalibrée v{nouveau.version} créée comme candidate ; "
                                      "elle doit être examinée puis adoptée explicitement.")
            return redirect("environnement_bo:anomalies_modele_detail", pk=nouveau.pk)
        else:
            messages.error(request, "Action inconnue.")
    except decisions.DecisionRefusee as exc:
        messages.error(request, str(exc))
    except modele_if.DonneesInsuffisantes as exc:
        messages.error(request, f"Recalibrage impossible : {exc}")
    return redirect("environnement_bo:anomalies_modele_detail", pk=pk)

