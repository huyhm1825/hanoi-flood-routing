"""Synthetic-model predictions; alerts use each station's own threshold."""
import logging
import pickle
from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np

from app.ai.features import REFERENCE_DEPTH_CM, build_features

MODEL_DIR = Path(__file__).resolve().parent
logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def load_models():
    m15 = joblib.load(MODEL_DIR / "model_15m.joblib")
    m30 = joblib.load(MODEL_DIR / "model_30m.joblib")
    try:
        classifier = joblib.load(MODEL_DIR / "classifier_danger.joblib")
    except (OSError, ValueError, EOFError, pickle.UnpicklingError):
        classifier = None
    return m15, m30, classifier


def early_warning(current, predicted_15m, predicted_30m, threshold):
    return (np.asarray(current) < threshold) & (
        (np.asarray(predicted_15m) >= threshold) | (np.asarray(predicted_30m) >= threshold)
    )


def predict_flood_risk(depth_current, depth_lag_5m=None, depth_lag_10m=None,
                       danger_threshold_cm=30.0, *, elapsed_5m=5.0, elapsed_10m=10.0):
    if depth_lag_5m is None or depth_lag_10m is None:
        return None
    if not np.isfinite(danger_threshold_cm) or danger_threshold_cm <= 0:
        raise ValueError("Danger threshold must be finite and positive")
    features = build_features(depth_current, depth_lag_5m, depth_lag_10m,
                              elapsed_5m=elapsed_5m, elapsed_10m=elapsed_10m).reshape(1, -1)
    try:
        m15, m30, classifier = load_models()
        predictions = [float(model.predict(features)[0]) for model in (m15, m30)]
        if not all(np.isfinite(predictions)):
            return None
        pred_15, pred_30 = [max(0.0, p) for p in predictions]
    except (OSError, ValueError, EOFError, pickle.UnpicklingError):
        logger.exception("Forecast models unavailable")
        return None

    # The legacy classifier was trained for 30 cm only, so its probability is
    # diagnostic, not a general alert score or a score for other thresholds.
    probability = None
    if classifier is not None and danger_threshold_cm == REFERENCE_DEPTH_CM:
        try:
            value = float(classifier.predict_proba(features)[0, 1])
            if np.isfinite(value) and 0 <= value <= 1:
                probability = round(value * 100, 1)
        except (ValueError, IndexError, AttributeError):
            logger.warning("Optional classifier unavailable", exc_info=True)
    horizon = next((h for h, p in ((15, pred_15), (30, pred_30))
                    if depth_current < danger_threshold_cm <= p), None)
    message = None
    if horizon:
        value = pred_15 if horizon == 15 else pred_30
        message = (f"Dự báo {value:.1f} cm sau {horizon} phút, đạt ngưỡng "
                   f"nguy hiểm {danger_threshold_cm:g} cm của trạm.")
    return {
        "depth_current": round(depth_current, 1),
        "rate_cm_per_min": round(float(features[0, 4]), 2),
        "predicted_15m": round(pred_15, 1), "predicted_30m": round(pred_30, 1),
        "danger_probability": probability,
        "probability_threshold_cm": REFERENCE_DEPTH_CM if probability is not None else None,
        "danger_horizon_minutes": horizon, "is_predicted_danger": horizon is not None,
        "warning_message": message, "model_source": "synthetic",
        "alert_rule": "regression_threshold",
    }
