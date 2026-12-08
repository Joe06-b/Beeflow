"""
Vues du MÉTIER IA (front office) : diagnostic d'une ruche par photo + symptômes.

    /suivis/diagnostic-ia/            formulaire (photo d'abeille + symptômes cochés)
    /suivis/diagnostic-ia/<pk>/       résultat : varroa sur la photo, maladie probable (top 3),
                                      niveau de risque, explication, puis « Créer le suivi »
"""
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l

from .forms import DiagnosticIAForm
from .ia import moteur
from .ia.catalogue import SYMPTOMES_LABELS
from .ia.contexte import resume_contexte
from .ia.service import IAIndisponible, lancer_analyse
from .maladies import fiche_par_slug
from .models import AnalyseIA

TEMPLATE_DIR = "frontoffice/suivi_sanitaire/"

LIBELLES_RISQUE = {"Faible": _l("Faible"), "Moyen": _l("Moyen"), "Eleve": _l("Élevé")}


def _etat_modeles():
    return {
        "photo": moteur.photo_disponible(),
        "diagnostic": moteur.modele2_disponible(),
        "meta_photo": moteur.meta("varroa"),
        "meta_diag": moteur.meta("maladie"),
    }


def diagnostic_ia(request):
    if request.method == "POST":
        form = DiagnosticIAForm(request.POST, request.FILES)
        if form.is_valid():
            try:
                analyse = lancer_analyse(
                    form.cleaned_data["ruche"], form.cleaned_data["symptomes"],
                    photo=form.cleaned_data.get("photo"), observation=form.cleaned_data["observation"],
                )
            except IAIndisponible as exc:
                messages.error(request, str(exc), extra_tags="son-erreur")
            else:
                return redirect("suivi_sanitaire:resultat_ia", pk=analyse.pk)
        else:
            messages.error(request, _("Le formulaire contient des erreurs. Veuillez les corriger."), extra_tags="son-erreur")
    else:
        initial = {}
        ruche = request.GET.get("ruche")
        if ruche and ruche.isdigit():
            initial["ruche"] = int(ruche)
        form = DiagnosticIAForm(initial=initial)

    return render(request, TEMPLATE_DIR + "diagnostic_ia.html", {
        "form": form,
        "modeles": _etat_modeles(),
        "dernieres": AnalyseIA.objects.select_related("ruche", "suivi")[:5],
    })


def _barres(probas, libelles=None):
    return [{"code": c, "libelle": (libelles or {}).get(c, c), "p": p, "pct": round(p * 100)} for c, p in probas.items()]


def resultat_ia(request, pk):
    analyse = get_object_or_404(AnalyseIA.objects.select_related("ruche", "suivi"), pk=pk)
    top3 = []
    for slug, p in analyse.top3:
        fiche = fiche_par_slug(slug)
        top3.append({"slug": slug, "nom": fiche["nom"] if fiche else _("Aucune maladie"), "fiche": fiche,
                     "p": p, "pct": round(p * 100)})
    fiche = fiche_par_slug(analyse.maladie_predite)
    return render(request, TEMPLATE_DIR + "resultat_ia.html", {
        "a": analyse,
        "top3": top3,
        "fiche": fiche,
        "risques": _barres(analyse.probas_risque, LIBELLES_RISQUE),
        "risque_libelle": LIBELLES_RISQUE.get(analyse.risque_predit, analyse.risque_predit),
        "symptomes": [_(SYMPTOMES_LABELS.get(s, s)) for s in analyse.symptomes],
        "contexte": resume_contexte(analyse.ruche, analyse.caracteristiques),
        "expl_maladie": analyse.explication.get("maladie", {}),
        "expl_risque": analyse.explication.get("risque", {}),
        "seuil_photo": moteur.meta("varroa").get("seuil", 0.5),
        "historique": AnalyseIA.objects.filter(ruche=analyse.ruche).exclude(pk=analyse.pk)[:5],
    })
