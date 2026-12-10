import csv
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import joblib
import sklearn
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import accuracy_score, balanced_accuracy_score, classification_report, confusion_matrix
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from .dataset import DATASET_PATH


ARTIFACTS_DIR = Path(__file__).resolve().parent / "artifacts"
MODEL_PATH = ARTIFACTS_DIR / "etat_ruche_random_forest.pkl"
METRICS_PATH = ARTIFACTS_DIR / "metrics.json"

FEATURE_COLUMNS = (
    "type_ruche",
    "race_abeilles",
    "presence_reine",
    "nombre_abeilles",
    "anciennete_jours",
)
TARGET_COLUMN = "etat_ruche"


def _charger_csv(chemin):
    entrees, cibles = [], []
    with Path(chemin).open(newline="", encoding="utf-8") as fichier:
        for ligne in csv.DictReader(fichier):
            entrees.append(
                [
                    ligne["type_ruche"],
                    ligne["race_abeilles"],
                    int(ligne["presence_reine"]),
                    int(ligne["nombre_abeilles"]),
                    int(ligne["anciennete_jours"]),
                ]
            )
            cibles.append(ligne[TARGET_COLUMN])
    if not entrees:
        raise ValueError("Le fichier CSV d'entrainement est vide.")
    return entrees, cibles


def construire_pipeline(graine=42):
    categoriel = Pipeline(
        steps=[
            ("valeurs_manquantes", SimpleImputer(strategy="most_frequent")),
            ("encodage", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
        ]
    )
    numerique = Pipeline(
        steps=[
            ("valeurs_manquantes", SimpleImputer(strategy="median")),
            ("standardisation", StandardScaler()),
        ]
    )
    transformations = ColumnTransformer(
        transformers=[
            ("categories", categoriel, [0, 1]),
            ("nombres", numerique, [2, 3, 4]),
        ]
    )
    foret = RandomForestClassifier(
        n_estimators=220,
        max_depth=12,
        min_samples_leaf=2,
        class_weight="balanced",
        random_state=graine,
        n_jobs=1,
    )
    return Pipeline(
        steps=[
            ("transformation", transformations),
            ("classification", foret),
        ]
    )


def entrainer_et_exporter(
    chemin_csv=DATASET_PATH,
    chemin_modele=MODEL_PATH,
    chemin_metriques=METRICS_PATH,
    graine=42,
):
    entrees, cibles = _charger_csv(chemin_csv)
    x_train, x_test, y_train, y_test = train_test_split(
        entrees,
        cibles,
        test_size=0.25,
        random_state=graine,
        stratify=cibles,
    )
    pipeline = construire_pipeline(graine=graine)
    pipeline.fit(x_train, y_train)
    predictions = pipeline.predict(x_test)

    chemin_modele = Path(chemin_modele)
    chemin_metriques = Path(chemin_metriques)
    chemin_modele.parent.mkdir(parents=True, exist_ok=True)
    chemin_metriques.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(pipeline, chemin_modele, compress=3)

    classes = list(pipeline.classes_)
    metriques = {
        "algorithme": "RandomForestClassifier",
        "date_entrainement_utc": datetime.now(UTC).isoformat(),
        "version_scikit_learn": sklearn.__version__,
        "nombre_lignes": len(entrees),
        "variables_entree": list(FEATURE_COLUMNS),
        "cible": TARGET_COLUMN,
        "repartition_classes": dict(Counter(cibles)),
        "accuracy": round(float(accuracy_score(y_test, predictions)), 4),
        "balanced_accuracy": round(float(balanced_accuracy_score(y_test, predictions)), 4),
        "matrice_confusion": confusion_matrix(y_test, predictions, labels=classes).tolist(),
        "rapport_classification": classification_report(
            y_test,
            predictions,
            labels=classes,
            output_dict=True,
            zero_division=0,
        ),
    }
    with chemin_metriques.open("w", encoding="utf-8") as fichier:
        json.dump(metriques, fichier, ensure_ascii=False, indent=2)
    return metriques

