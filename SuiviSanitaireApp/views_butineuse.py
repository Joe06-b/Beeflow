"""
API de Butineuse, l'abeille assistante (front office).

    GET  /suivis/butineuse/   -> message d'accueil (et remise à zéro de la conversation)
    POST /suivis/butineuse/   -> message (texte ou valeur d'un bouton) ou photo ; réponse JSON

La conversation est gardée dans la session (clé "butineuse"). Une photo envoyée pendant un
diagnostic guidé est stockée provisoirement dans media/suivi_sanitaire/butineuse_tmp/ puis
supprimée quand l'analyse complète est enregistrée.
"""
import os
import uuid

from django.core.files.storage import default_storage
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from .ia import butineuse
from .ia.service import IAIndisponible

TAILLE_MAX_PHOTO = 8 * 1024 * 1024
DOSSIER_TMP = "suivi_sanitaire/butineuse_tmp/"


class StockageTemporaire:
    def garder(self, fichier):
        extension = os.path.splitext(getattr(fichier, "name", "") or "")[1].lower() or ".jpg"
        fichier.seek(0)
        return default_storage.save(f"{DOSSIER_TMP}{uuid.uuid4().hex}{extension}", fichier)

    def ouvrir(self, nom):
        if nom and default_storage.exists(nom):
            return default_storage.open(nom, "rb")
        return None

    def supprimer(self, nom):
        if nom and default_storage.exists(nom):
            default_storage.delete(nom)


@require_http_methods(["GET", "POST"])
def butineuse_api(request):
    session = request.session.get("butineuse") or {}
    stockage = StockageTemporaire()
    if request.method == "GET":
        if session.get("etat"):
            stockage.supprimer((session["etat"] or {}).get("photo_tmp"))
        session = {"etat": None}
        reponse = butineuse.accueil()
    else:
        try:
            photo = request.FILES.get("photo")
            if photo:
                if photo.size > TAILLE_MAX_PHOTO:
                    reponse = butineuse._reponse(["La photo dépasse 8 Mo. Envoyez une image plus légère."])
                else:
                    reponse = butineuse.recevoir_photo(photo, session, stockage)
            else:
                reponse = butineuse.repondre(request.POST.get("message", "")[:500], session, stockage)
        except IAIndisponible:
            session["etat"] = None
            reponse = butineuse._reponse(["Le modèle de diagnostic n'est pas installé : lancez « python manage.py entrainer_ia »."])
    request.session["butineuse"] = session
    return JsonResponse(reponse)
