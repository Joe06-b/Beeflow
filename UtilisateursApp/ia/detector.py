import json
from pathlib import Path
import joblib
import numpy as np
from UtilisateursApp.ia.feature_extractor import build_login_context, extract_features

MODEL_DIR = Path(__file__).resolve().parent / "ato_model"

_CONFIG = None
_SCALER = None
_MODEL = None


def load_ato_artifacts():
    """Charge une seule fois la configuration, le RobustScaler et l'Isolation Forest."""
    global _CONFIG, _SCALER, _MODEL
    if _CONFIG is None:
        with open(MODEL_DIR / "model_config.json", "r", encoding="utf-8") as f:
            _CONFIG = json.load(f)
    if _SCALER is None:
        _SCALER = joblib.load(MODEL_DIR / "robust_scaler_v2.joblib")
    if _MODEL is None:
        _MODEL = joblib.load(MODEL_DIR / "isolation_forest_v2.joblib")
    return _CONFIG, _SCALER, _MODEL


def evaluate_login(user, request):
    """Évalue le risque ATO d'une tentative de connexion validée par mot de passe."""
    context = build_login_context(request)
    try:
        config, scaler, model = load_ato_artifacts()
        features_order = config["features"]
        threshold = float(config["recommended_beeflow_threshold"])

        vector, features_map = extract_features(user, context, features_order)
        x_scaled = scaler.transform(np.array([vector], dtype="float64"))
        anomaly_score = float(-model.decision_function(x_scaled)[0])

        return {
            "score": anomaly_score,
            "threshold": threshold,
            "is_suspicious": anomaly_score >= threshold,
            "features": features_map,
            "context": context,
            "error": None,
        }
    except Exception as exc:
        return {
            "score": None,
            "threshold": None,
            "is_suspicious": True,
            "features": {},
            "context": context,
            "error": str(exc),
        }
