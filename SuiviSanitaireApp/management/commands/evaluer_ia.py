"""
python manage.py evaluer_ia [--photos DOSSIER] [--n 5000]

Évaluation complète des métiers IA du Suivi sanitaire, sur des données JAMAIS VUES à l'entraînement :

  1. Modèle photo (varroa)     : chaque image du dossier --photos doit contenir « varroa » ou « saine »
                                 dans son nom (vraie réponse). Accuracy, précision, rappel, matrice de confusion.
  2. Modèle maladie + risque   : 5 000 nouvelles visites simulées avec une AUTRE graine aléatoire que
                                 l'entraînement (2026 au lieu de 42). Accuracy, F1-macro, top-3, rappel par classe.
  3. Cas cliniques typiques    : un ou deux signes caractéristiques -> la bonne maladie doit sortir en tête.
  4. Butineuse                 : un apiculteur simulé répond aux questions pour chaque maladie.

Seulement numpy + onnxruntime (pas besoin de scikit-learn).
"""
import os

import numpy as np
from django.core.management.base import BaseCommand


def _f1_macro(vrai, pred, classes):
    f1s = []
    for c in classes:
        tp = np.sum((pred == c) & (vrai == c))
        fp = np.sum((pred == c) & (vrai != c))
        fn = np.sum((pred != c) & (vrai == c))
        p = tp / (tp + fp) if tp + fp else 0.0
        r = tp / (tp + fn) if tp + fn else 0.0
        f1s.append(2 * p * r / (p + r) if p + r else 0.0)
    return float(np.mean(f1s))


class Command(BaseCommand):
    help = "Évalue les modèles IA du suivi sanitaire sur des données jamais vues."

    def add_arguments(self, parser):
        parser.add_argument("--photos", help="Dossier d'images dont le nom contient 'varroa' ou 'saine'")
        parser.add_argument("--n", type=int, default=5000, help="Nombre de visites simulées pour le modèle 2")

    def titre(self, texte):
        self.stdout.write("\n" + self.style.MIGRATE_HEADING("=" * 70 + f"\n{texte}\n" + "=" * 70))

    def ok(self, condition):
        return self.style.SUCCESS("OK  ") if condition else self.style.ERROR("RATÉ")

    def handle(self, *args, **opts):
        from SuiviSanitaireApp.ia import moteur

        bilan = []
        # ------------------------------------------------------------------ 1. photo
        self.titre("1. MODÈLE PHOTO (varroa) — images jamais vues")
        if not moteur.photo_disponible():
            self.stdout.write("Modèle photo non installé (ia/modeles/varroa.onnx) : étape ignorée.")
        elif not opts["photos"]:
            meta = moteur.meta("varroa").get("metriques_test", {})
            self.stdout.write("Pas de dossier --photos : rappel des résultats du notebook sur les 3 202 images de test :")
            self.stdout.write("   " + "  ".join(f"{k} = {v:.3f}" for k, v in meta.items()))
        else:
            from PIL import Image

            vrais, preds = [], []
            for nom in sorted(os.listdir(opts["photos"])):
                n = nom.lower()
                if not n.endswith((".png", ".jpg", ".jpeg")) or ("varroa" not in n and "saine" not in n):
                    continue
                r = moteur.analyser_photo(Image.open(os.path.join(opts["photos"], nom)), avec_carte=False)
                if r["proba_varroa"] is None:
                    continue
                vrai = 1 if "varroa" in n else 0
                pred = 1 if r["varroa"] else 0
                vrais.append(vrai)
                preds.append(pred)
                self.stdout.write(f"  {self.ok(vrai == pred)} {nom:40s} P(varroa) = {r['proba_varroa']:.3f}")
            v, p = np.array(vrais), np.array(preds)
            if len(v):
                tp, tn = int(((p == 1) & (v == 1)).sum()), int(((p == 0) & (v == 0)).sum())
                fp, fn = int(((p == 1) & (v == 0)).sum()), int(((p == 0) & (v == 1)).sum())
                acc = (tp + tn) / len(v)
                self.stdout.write(f"\n  Accuracy  = {acc:.3f}   ({tp + tn}/{len(v)})")
                self.stdout.write(f"  Précision = {tp / (tp + fp) if tp + fp else 0:.3f}   Rappel = {tp / (tp + fn) if tp + fn else 0:.3f}")
                self.stdout.write(f"  Matrice   : vrais varroa détectés {tp} | varroa ratés {fn} | fausses alertes {fp} | saines OK {tn}")
                bilan.append(("Modèle photo", f"accuracy {acc:.1%} sur {len(v)} images"))

        # ------------------------------------------------------------------ 2. modèle 2
        self.titre("2. MODÈLE MALADIE + RISQUE — 5 000 visites jamais vues (autre graine)")
        from SuiviSanitaireApp.ia.catalogue import MALADIES_CLASSES, RISQUES_CLASSES
        from SuiviSanitaireApp.ia.generateur import generer

        X, ym, yr = generer(opts["n"], graine=2026)
        cm, pm = moteur._probas("maladie", X)
        cr, pr = moteur._probas("risque", X)
        cm, cr = np.array(cm), np.array(cr)
        pred_m, pred_r = cm[pm.argmax(1)], cr[pr.argmax(1)]
        top3 = np.mean([ym[i] in cm[np.argsort(-pm[i])[:3]] for i in range(len(ym))])
        acc_m, f1_m = float(np.mean(pred_m == ym)), _f1_macro(ym, pred_m, MALADIES_CLASSES)
        acc_r, f1_r = float(np.mean(pred_r == yr)), _f1_macro(yr, pred_r, RISQUES_CLASSES)
        self.stdout.write(f"  Maladie : accuracy = {acc_m:.3f} | F1-macro = {f1_m:.3f} | bonne maladie dans le top 3 = {top3:.3f}")
        for c in MALADIES_CLASSES:
            m = ym == c
            self.stdout.write(f"      rappel {c:18s} {np.mean(pred_m[m] == c):.2f}  ({m.sum()} visites)")
        self.stdout.write(f"  Risque  : accuracy = {acc_r:.3f} | F1-macro = {f1_r:.3f}")
        grave = np.mean([(a == "Faible" and b == "Eleve") or (a == "Eleve" and b == "Faible") for a, b in zip(yr, pred_r)])
        self.stdout.write(f"      erreurs graves (Faible <-> Élevé) : {grave:.1%}")
        bilan.append(("Modèle maladie", f"top-3 {top3:.1%}, F1-macro {f1_m:.2f}"))
        bilan.append(("Modèle risque", f"accuracy {acc_r:.1%}, erreurs graves {grave:.1%}"))

        # ------------------------------------------------------------------ 3. cas cliniques
        self.titre("3. CAS CLINIQUES TYPIQUES (ruche moyenne, fin d'été, sans photo)")
        from SuiviSanitaireApp.ia.catalogue import saison, vecteur

        s, c = saison(8)
        ctx = {"photo_dispo": 0, "proba_varroa": 0, "presence_reine": 1, "force_colonie": 0.7, "age_ruche": 2,
               "mois_sin": s, "mois_cos": c, "env_dispo": 1, "temperature": 26, "humidite": 60,
               "nb_critiques_90j": 0, "controle_en_retard": 0, "traitement_recent": 0}
        cas = [
            (["larves_filantes"], {}, "loque-americaine"),
            (["opercules_perces", "larves_filantes", "odeur_anormale"], {}, "loque-americaine"),
            (["larves_tordues", "odeur_anormale"], {}, "loque-europeenne"),
            (["traces_diarrhee", "abeilles_rampantes"], {}, "nosemose"),
            (["momies"], {}, "couvain-platre"),
            (["ailes_deformees", "abeilles_rampantes"], {}, "ailes-deformees"),
            (["acariens_visibles", "couvain_mosaique"], {}, "varroase"),
            ([], {"photo_dispo": 1, "proba_varroa": 0.98}, "varroase"),
            (["frelons_entree", "activite_faible"], {}, "frelon-asiatique"),
            (["coleopteres_cadres", "miel_fermente"], {}, "petit-coleoptere"),
            ([], {"photo_dispo": 1, "proba_varroa": 0.02}, "aucune"),
        ]
        reussis = 0
        for symptomes, extra, attendu in cas:
            r = moteur.predire(vecteur(symptomes, {**ctx, **extra}))
            top = list(r["probas_maladies"].items())
            bon = top[0][0] == attendu
            reussis += bon
            entree = " + ".join(symptomes) or ("photo varroa" if extra.get("proba_varroa", 0) > 0.5 else "photo saine")
            self.stdout.write(f"  {self.ok(bon)} {entree:58s} -> {top[0][0]} {top[0][1]:.0%} (attendu {attendu})")
        bilan.append(("Cas cliniques", f"{reussis}/{len(cas)}"))

        # ------------------------------------------------------------------ 4. Butineuse
        self.titre("4. BUTINEUSE — apiculteur simulé (répond oui aux signes typiques)")
        from rucheapp.models import Ruche
        from SuiviSanitaireApp.ia import butineuse
        from SuiviSanitaireApp.ia.generateur import SENSIBILITE
        from SuiviSanitaireApp.models import AnalyseIA

        ruche = Ruche.objects.first()
        if ruche is None:
            self.stdout.write("Aucune ruche en base : étape ignorée.")
        else:
            class SansFichier:
                def garder(self, f): return None
                def ouvrir(self, n): return None
                def supprimer(self, n): return None

            avant = set(AnalyseIA.objects.values_list("pk", flat=True))
            trouves = 0
            for maladie in SENSIBILITE:
                session = {}
                butineuse.repondre(f"diagnostic {ruche.code_ruche}", session, SansFichier())
                butineuse.repondre("photo:passer", session, SansFichier())
                n = 0
                while session.get("etat"):
                    q = session["etat"]["question"]
                    n += 1
                    r = butineuse.repondre("rep:oui" if SENSIBILITE[maladie].get(q, 0) >= 0.5 else "rep:non",
                                           session, SansFichier())
                trouve = r["barres"][0]["label"] == butineuse._nom(maladie)
                trouves += trouve
                self.stdout.write(f"  {self.ok(trouve)} {maladie:18s} -> {r['barres'][0]['label']} {r['barres'][0]['pct']} % en {n} questions")
            AnalyseIA.objects.exclude(pk__in=avant).delete()      # on ne garde pas les analyses de test
            bilan.append(("Butineuse", f"{trouves}/{len(SENSIBILITE)} situations trouvées"))

        # ------------------------------------------------------------------ bilan
        self.titre("BILAN")
        for nom, res in bilan:
            self.stdout.write(f"  {nom:16s} {res}")