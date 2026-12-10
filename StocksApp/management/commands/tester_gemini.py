"""
Vérifie la connexion à Gemini et liste les modèles disponibles avec votre clé.
Usage : python manage.py tester_gemini
"""
import os

from django.core.management.base import BaseCommand

from StocksApp.ia import chatbot  # charge aussi le fichier .env


class Command(BaseCommand):
    help = "Teste la clé GEMINI_API_KEY et le modèle utilisé par le chatbot Abeille."

    def handle(self, *args, **options):
        cle = os.environ.get("GEMINI_API_KEY", "").strip()
        if not cle:
            self.stdout.write(self.style.ERROR("GEMINI_API_KEY introuvable : vérifiez le fichier .env à côté de manage.py."))
            return
        self.stdout.write(f"Clé trouvée : {cle[:4]}…{cle[-3:]}")

        from google import genai
        client = genai.Client(api_key=cle)
        try:
            noms = [m.name.replace("models/", "") for m in client.models.list()
                    if "generateContent" in (getattr(m, "supported_actions", None) or [])]
        except Exception as erreur:
            self.stdout.write(self.style.ERROR(f"Impossible de lister les modèles : {erreur}"))
            return
        self.stdout.write("Modèles utilisables (texte) :")
        for nom in noms:
            self.stdout.write(f"  - {nom}")

        modele = os.environ.get("GEMINI_MODEL", chatbot.MODELE_PAR_DEFAUT)
        self.stdout.write(f"\nTest du modèle « {modele} »…")
        texte, source = chatbot.repondre("Quels stocks sont en alerte ?")
        couleur = self.style.SUCCESS if source == "gemini" else self.style.WARNING
        self.stdout.write(couleur(f"[{source}] {texte}"))
        if source != "gemini":
            self.stdout.write(self.style.WARNING(
                "Gemini n'a pas répondu : choisissez un modèle de la liste ci-dessus et ajoutez "
                "GEMINI_MODEL=nom_du_modele dans le fichier .env."
            ))