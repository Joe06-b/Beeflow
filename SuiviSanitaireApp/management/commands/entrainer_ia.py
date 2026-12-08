"""
python manage.py entrainer_ia [--n 20000] [--poids-reel 5] [--graine 42]

Ré-entraîne le modèle 2 (maladie probable + niveau de risque) :
  1. génère les visites simulées (données synthétiques, voir ia/generateur.py) ;
  2. ajoute les VRAIS suivis validés par les apiculteurs (analyses IA liées à un suivi) ;
  3. compare 3 modèles en validation croisée, garde le meilleur, l'exporte en ONNX
     dans SuiviSanitaireApp/ia/modeles/ (le serveur le recharge automatiquement).

Dépendances d'entraînement : pip install -r SuiviSanitaireApp/requirements-ia.txt
"""
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Ré-entraîne le modèle IA maladie + risque (données synthétiques + suivis validés)."

    def add_arguments(self, parser):
        parser.add_argument("--n", type=int, default=20000, help="Nombre de visites simulées (défaut 20000)")
        parser.add_argument("--poids-reel", type=float, default=5.0, help="Poids d'un vrai suivi validé (défaut 5)")
        parser.add_argument("--graine", type=int, default=42)

    def handle(self, *args, **opts):
        try:
            import sklearn  # noqa: F401
            import skl2onnx  # noqa: F401
        except ImportError as exc:
            raise CommandError("Installez d'abord : pip install -r SuiviSanitaireApp/requirements-ia.txt") from exc

        from SuiviSanitaireApp.ia.entrainement import entrainer_tout
        from SuiviSanitaireApp.ia.generateur import generer
        from SuiviSanitaireApp.ia.service import exemples_reels

        self.stdout.write(f"Génération de {opts['n']} visites simulées…")
        X, ym, yr = generer(opts["n"], graine=opts["graine"])
        Xr, ymr, yrr = exemples_reels()
        self.stdout.write(f"Suivis réels validés utilisables : {len(Xr)}")
        meta = entrainer_tout(X, ym, yr, Xr if len(Xr) else None, ymr, yrr,
                              poids_reel=opts["poids_reel"], graine=opts["graine"], journal=self.stdout.write)
        for tache, t in meta["taches"].items():
            self.stdout.write(self.style.SUCCESS(
                f"{tache} : {t['modele']} — F1-macro test {t['test']['f1_macro']:.3f}"))
        self.stdout.write(self.style.SUCCESS("Modèles enregistrés dans SuiviSanitaireApp/ia/modeles/"))
