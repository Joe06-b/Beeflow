"""
Entraînement du modèle 2 (maladie probable + niveau de risque) et export ONNX.
Utilisé par le notebook 2 et par la commande `python manage.py entrainer_ia`.

Dépendances d'entraînement seulement (pas nécessaires pour faire tourner le site) :
    pip install scikit-learn skl2onnx onnx
Ce module n'importe pas Django.
"""
import json
from datetime import datetime
from pathlib import Path

import numpy as np

from .catalogue import CARACTERISTIQUES, MALADIES_CLASSES, N_CARACTERISTIQUES, RISQUES_CLASSES, VERSION_CARACTERISTIQUES

DOSSIER_MODELES = Path(__file__).resolve().parent / "modeles"


def candidats(graine=42):
    """Trois familles de modèles comparées en validation croisée.
    Le déséquilibre des classes est corrigé par des poids d'exemples (voir poids_exemples)."""
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.neural_network import MLPClassifier
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    return {
        "Régression logistique": make_pipeline(
            StandardScaler(), LogisticRegression(max_iter=2000, random_state=graine)),
        "Random Forest": RandomForestClassifier(
            n_estimators=150, max_depth=12, min_samples_leaf=5, n_jobs=-1, random_state=graine),
        "Réseau de neurones (MLP)": make_pipeline(
            StandardScaler(), MLPClassifier(hidden_layer_sizes=(64, 32), alpha=1e-3, early_stopping=True,
                                            max_iter=300, random_state=graine)),
    }


def poids_exemples(y, poids_source):
    """Poids = équilibrage des classes (classes rares plus lourdes) x poids de la source (vrais suivis plus lourds)."""
    from sklearn.utils.class_weight import compute_sample_weight

    return compute_sample_weight("balanced", y) * poids_source


def comparer(X, y, poids=None, cv=5, graine=42):
    """F1-macro moyen (± écart-type) de chaque candidat en validation croisée stratifiée."""
    from sklearn.model_selection import StratifiedKFold, cross_validate

    resultats = {}
    for nom, modele in candidats(graine).items():
        params = {}
        if poids is not None:
            params = {"sample_weight": poids} if not hasattr(modele, "steps") else {f"{modele.steps[-1][0]}__sample_weight": poids}
        sc = cross_validate(modele, X, y, cv=StratifiedKFold(cv, shuffle=True, random_state=graine),
                            scoring=["f1_macro", "accuracy"], params=params or None, n_jobs=1)
        resultats[nom] = {"f1_macro": float(sc["test_f1_macro"].mean()), "f1_macro_std": float(sc["test_f1_macro"].std()),
                          "accuracy": float(sc["test_accuracy"].mean())}
    return resultats


def evaluer(modele, X_test, y_test, classes):
    from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score, top_k_accuracy_score

    pred = modele.predict(X_test)
    proba = modele.predict_proba(X_test)
    ordre = list(modele.classes_)
    res = {
        "accuracy": float(accuracy_score(y_test, pred)),
        "f1_macro": float(f1_score(y_test, pred, average="macro")),
        "rapport": classification_report(y_test, pred, labels=classes, output_dict=True, zero_division=0),
        "matrice_confusion": confusion_matrix(y_test, pred, labels=classes).tolist(),
        "classes": classes,
    }
    if len(classes) > 3:
        res["top3_accuracy"] = float(top_k_accuracy_score(y_test, proba, k=3, labels=ordre))
    return res


def exporter_onnx(modele, chemin):
    """Export ONNX : entrée 'X' float32 (n, 29) ; sortie 'probabilities' (n, nb_classes) dans l'ordre de modele.classes_."""
    from skl2onnx import to_onnx
    from skl2onnx.common.data_types import FloatTensorType

    onx = to_onnx(modele, initial_types=[("X", FloatTensorType([None, N_CARACTERISTIQUES]))],
                  options={id(modele): {"zipmap": False}}, target_opset={"": 17, "ai.onnx.ml": 3})
    Path(chemin).write_bytes(onx.SerializeToString())


def verifier_onnx(modele, chemin, X):
    """Compare les probabilités sklearn et onnxruntime (écart maximal)."""
    import onnxruntime as ort

    sess = ort.InferenceSession(str(chemin), providers=["CPUExecutionProvider"])
    sorties = sess.run(None, {"X": X[:500].astype(np.float32)})
    proba_onnx = [s for s in sorties if getattr(s, "ndim", 0) == 2][0]
    return float(np.abs(proba_onnx - modele.predict_proba(X[:500])).max())


def entrainer_tout(X_synth, y_maladie_synth, y_risque_synth, X_reel=None, y_maladie_reel=None, y_risque_reel=None,
                   poids_reel=5.0, dossier=DOSSIER_MODELES, graine=42, journal=print):
    """Pipeline complet : comparaison des modèles, choix du meilleur, test, export ONNX + fiche JSON.
    Les vrais suivis validés (X_reel…) sont ajoutés avec un poids plus fort que les données synthétiques."""
    from sklearn.base import clone
    from sklearn.model_selection import train_test_split

    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    n_reel = 0 if X_reel is None else len(X_reel)
    meta = {
        "date_entrainement": datetime.now().isoformat(timespec="seconds"),
        "version_caracteristiques": VERSION_CARACTERISTIQUES,
        "caracteristiques": CARACTERISTIQUES,
        "n_synthetiques": int(len(X_synth)),
        "n_reels": int(n_reel),
        "poids_reel": poids_reel,
        "taches": {},
    }

    for tache, y_s, y_r, classes in (
        ("maladie", y_maladie_synth, y_maladie_reel, MALADIES_CLASSES),
        ("risque", y_risque_synth, y_risque_reel, RISQUES_CLASSES),
    ):
        # Le jeu de TEST est purement synthétique et mis de côté AVANT tout choix de modèle.
        X_tr, X_te, y_tr, y_te = train_test_split(X_synth, y_s, test_size=0.2, stratify=y_s, random_state=graine)
        source = np.ones(len(X_tr))
        if n_reel:
            X_tr = np.vstack([X_tr, X_reel])
            y_tr = np.concatenate([y_tr, y_r])
            source = np.concatenate([source, np.full(n_reel, poids_reel)])
        poids = poids_exemples(y_tr, source)

        journal(f"[{tache}] comparaison des modèles (validation croisée 5 plis)…")
        comparaison = comparer(X_tr, y_tr, poids=poids, graine=graine)
        for nom, r in comparaison.items():
            journal(f"    {nom:<26} F1-macro = {r['f1_macro']:.3f} ± {r['f1_macro_std']:.3f}")
        # Du meilleur au moins bon : on garde le premier modèle qui s'exporte correctement en ONNX
        # (certaines versions de skl2onnx ne savent pas convertir tous les modèles).
        chemin = dossier / f"{tache}.onnx"
        for meilleur_nom in sorted(comparaison, key=lambda k: -comparaison[k]["f1_macro"]):
            modele = clone(candidats(graine)[meilleur_nom])
            fit_params = {"sample_weight": poids} if not hasattr(modele, "steps") else {f"{modele.steps[-1][0]}__sample_weight": poids}
            modele.fit(X_tr, y_tr, **fit_params)
            try:
                exporter_onnx(modele, chemin)
                ecart = verifier_onnx(modele, chemin, X_te)
                if ecart > 1e-3:
                    raise ValueError(f"écart sklearn/ONNX trop grand ({ecart:.1e})")
                break
            except Exception as exc:          # noqa: BLE001
                journal(f"[{tache}] {meilleur_nom} : export ONNX impossible ({type(exc).__name__}), modèle suivant")
        else:
            raise RuntimeError(f"Aucun modèle exportable en ONNX pour la tâche {tache}")
        test = evaluer(modele, X_te, y_te, classes)
        journal(f"[{tache}] retenu : {meilleur_nom} — test : F1-macro = {test['f1_macro']:.3f}, accuracy = {test['accuracy']:.3f}"
                + (f", top-3 = {test['top3_accuracy']:.3f}" if "top3_accuracy" in test else ""))
        journal(f"[{tache}] export ONNX : {chemin.name} (écart max sklearn/onnx = {ecart:.2e})")
        meta["taches"][tache] = {
            "modele": meilleur_nom,
            "classes_onnx": [str(c) for c in modele.classes_],
            "comparaison_cv": comparaison,
            "test": test,
            "ecart_onnx": ecart,
        }

    (dossier / "modele2_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta
