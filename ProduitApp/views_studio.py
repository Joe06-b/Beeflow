"""Vues du Studio de conception 3D BeeFlow (front office, module Produits)."""
import json
from io import BytesIO

from django.core.files.base import ContentFile
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST
from PIL import Image, UnidentifiedImageError

from .forms_studio import FicheTextesForm, LogoForm, ProduitInfosForm
from .models import Produit
from .models_3d import FicheProduit3D, StatutFiche
from .services_config3d import SCHEMA, config_depuis_fiche, config_initiale, nettoyer_config, options_interface
from .services_fiche import generer_proposition

TEMPLATE_DIR = "frontoffice/produits/"
RENDU_MAX_OCTETS = 6 * 1024 * 1024
RENDU_MAX_COTE = 2400


def _erreurs(*forms_ou_dicts):
    erreurs = {}
    for f in forms_ou_dicts:
        source = f.errors if hasattr(f, "errors") else f
        for champ, messages in source.items():
            erreurs[champ] = [str(m) for m in messages]
    return erreurs


def _donnees_fiche(fiche):
    if not fiche:
        return None
    champs = FicheTextesForm.Meta.fields
    data = {}
    for c in champs:
        v = getattr(fiche, c)
        data[c] = v.isoformat() if hasattr(v, "isoformat") else v
    data.update({
        "statut": fiche.statut, "logo_url": fiche.logo.url if fiche.logo else "",
        "rendu_url": fiche.rendu.url if fiche.rendu else "",
        "valide_le": fiche.valide_le.isoformat() if fiche.valide_le else None,
    })
    return data


def _donnees_produit(produit):
    return {
        "id": produit.pk, "categorie_produit": produit.categorie_produit,
        "categorie_libelle": produit.get_categorie_produit_display(), "origine_florale": produit.origine_florale,
        "quantite": f"{produit.quantite.normalize():f}", "unite": produit.unite, "unite_libelle": produit.get_unite_display(),
        "prix": str(produit.prix), "code_barre": produit.code_barre or "", "description_sensorielle": produit.description_sensorielle,
        "photo_url": produit.photo_produit.url if produit.photo_produit else "", "etat": produit.etat,
    }


@require_GET
def studio(request, pk):
    produit = get_object_or_404(Produit, pk=pk)
    fiche = FicheProduit3D.objects.filter(produit=produit).first()
    config = config_depuis_fiche(fiche) if fiche else config_initiale(produit)
    contexte_js = {
        "produit": _donnees_produit(produit), "fiche": _donnees_fiche(fiche), "config": config,
        "options": options_interface(),
        "choix_produit": {
            "categories": list(Produit._meta.get_field("categorie_produit").choices),
            "unites": list(Produit._meta.get_field("unite").choices),
            "etats": list(Produit._meta.get_field("etat").choices),
        },
        "urls": {
            "generer": reverse("produits_front:studio_generer", args=[pk]),
            "sauvegarder": reverse("produits_front:studio_sauvegarder", args=[pk]),
            "logo": reverse("produits_front:studio_logo", args=[pk]),
            "galerie": reverse("produits_front:galerie_3d"),
            "fiche": reverse("produits_front:fiche_3d", args=[pk]),
            "detail": reverse("produits_front:detail", args=[pk]),
        },
    }
    return render(request, TEMPLATE_DIR + "studio_3d.html", {"produit": produit, "fiche": fiche, "studio_data": contexte_js})


def _lire_json(request):
    try:
        data = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


@require_POST
def generer(request, pk):
    produit = get_object_or_404(Produit, pk=pk)
    data = _lire_json(request)
    if data is None:
        return JsonResponse({"ok": False, "message": "Requête invalide."}, status=400)
    try:
        variante = int(data.get("variante", 0))
    except (TypeError, ValueError):
        variante = 0
    actuelle = nettoyer_config(data.get("config") or {}, base=config_initiale(produit))
    proposition = generer_proposition(produit, variante, actuelle)
    return JsonResponse({"ok": True, **proposition})


def _lire_rendu(fichier):
    if not fichier:
        return None
    if fichier.size > RENDU_MAX_OCTETS:
        raise ValueError("Rendu 3D trop volumineux.")
    contenu = fichier.read()
    try:
        with Image.open(BytesIO(contenu)) as im:
            im.verify()
        with Image.open(BytesIO(contenu)) as im:
            if im.format not in ("PNG", "JPEG", "WEBP") or max(im.size) > RENDU_MAX_COTE:
                raise ValueError("Rendu 3D invalide.")
            extension = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}[im.format]
    except (UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise ValueError("Rendu 3D illisible.") from exc
    return contenu, extension


@require_POST
def sauvegarder(request, pk):
    produit = get_object_or_404(Produit, pk=pk)
    try:
        payload = json.loads(request.POST.get("payload", "{}"))
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        return JsonResponse({"ok": False, "message": "Données de conception invalides."}, status=400)
    action = payload.get("action")
    if action not in ("brouillon", "valider"):
        return JsonResponse({"ok": False, "message": "Action inconnue."}, status=400)
    try:
        rendu = _lire_rendu(request.FILES.get("rendu"))  # (octets, extension) ou None
    except ValueError as exc:
        return JsonResponse({"ok": False, "message": str(exc)}, status=400)

    fiche = FicheProduit3D.objects.filter(produit=produit).first() or FicheProduit3D(produit=produit)
    base = config_depuis_fiche(fiche) if fiche.pk else config_initiale(produit)
    produit_form = ProduitInfosForm(payload.get("produit") or {}, instance=produit)
    textes_form = FicheTextesForm(payload.get("fiche") or {}, instance=fiche)
    if not (produit_form.is_valid() & textes_form.is_valid()):
        return JsonResponse({"ok": False, "message": "Certaines informations sont invalides.",
                             "erreurs": _erreurs(produit_form, textes_form)}, status=400)
    fiche = textes_form.save(commit=False)
    config = nettoyer_config(payload.get("config") or {}, base=base)
    for section in SCHEMA:
        setattr(fiche, section, config[section])
    fiche.statut = StatutFiche.VALIDEE if action == "valider" else StatutFiche.BROUILLON
    fiche.valide_le = timezone.now() if action == "valider" else None
    try:
        fiche.full_clean(exclude=["produit", "logo", "rendu"])
    except Exception as exc:  # ValidationError
        details = getattr(exc, "message_dict", {"__all__": [str(exc)]})
        return JsonResponse({"ok": False, "message": "La fiche ne peut pas être enregistrée.", "erreurs": details}, status=400)

    with transaction.atomic():
        produit_form.save()
        fiche.save()
        if rendu:
            if fiche.rendu:  # l'ancien rendu est remplacé (pas de fichiers orphelins)
                fiche.rendu.delete(save=False)
            fiche.rendu.save(f"produit_{produit.pk}.{rendu[1]}", ContentFile(rendu[0]), save=True)
    message = ("Conception validée : la fiche est disponible dans la galerie 3D." if action == "valider"
               else "Brouillon enregistré. Vous pourrez reprendre la conception plus tard.")
    return JsonResponse({"ok": True, "message": message, "fiche": _donnees_fiche(fiche), "produit": _donnees_produit(produit)})


@require_POST
def televerser_logo(request, pk):
    produit = get_object_or_404(Produit, pk=pk)
    form = LogoForm(request.POST, request.FILES)
    if not form.is_valid():
        return JsonResponse({"ok": False, "message": " ".join(m for ms in form.errors.values() for m in ms)}, status=400)
    fiche = FicheProduit3D.objects.filter(produit=produit).first()
    if not fiche:
        cfg = config_initiale(produit)
        fiche = FicheProduit3D.objects.create(produit=produit, **{s: cfg[s] for s in SCHEMA})
    if fiche.logo:
        fiche.logo.delete(save=False)
    fiche.logo = form.cleaned_data["logo"]
    fiche.save(update_fields=["logo", "updated_at"])
    return JsonResponse({"ok": True, "logo_url": fiche.logo.url, "message": "Logo importé."})


@require_POST
def supprimer_fiche(request, pk):
    fiche = get_object_or_404(FicheProduit3D, produit_id=pk)
    for f in (fiche.logo, fiche.rendu):
        if f:
            f.delete(save=False)
    fiche.delete()
    return JsonResponse({"ok": True, "message": "La fiche 3D a été supprimée. Le produit est inchangé."})
