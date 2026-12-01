"""Reproducible synthetic baseline; export is explicit and never implicit."""
import argparse
import json
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble import GradientBoostingClassifier, GradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score, roc_auc_score

from app.ai.dataset import generate_synthetic_flood_data
from app.ai.features import FEATURE_NAMES, HORIZONS, REFERENCE_DEPTH_CM


def event_split(event_ids, train_fraction=0.8):
    events = np.unique(event_ids)
    if len(events) < 2 or not 0 < train_fraction < 1:
        raise ValueError("Need at least two events and a valid split fraction")
    cutoff = min(len(events) - 1, max(1, int(len(events) * train_fraction)))
    train = np.isin(event_ids, events[:cutoff])
    return train, ~train


def train_models(n_events=600, seed=42, output_dir=None, export_models=False):
    if export_models and output_dir is None:
        raise ValueError("An explicit output directory is required for model export")
    X, y15, y30, yd, event_ids = generate_synthetic_flood_data(n_events, seed, return_events=True)
    train, test = event_split(event_ids)
    report = {
        "dataset": "synthetic", "seed": seed, "n_events": n_events,
        "split": "whole_events_80_20", "features": FEATURE_NAMES,
        "reference_depth_cm": REFERENCE_DEPTH_CM,
        "train_events": np.unique(event_ids[train]).tolist(),
        "test_events": np.unique(event_ids[test]).tolist(),
        "train_rows": int(train.sum()), "test_rows": int(test.sum()), "metrics": {},
    }
    models = {}
    for horizon, y in zip(HORIZONS, (y15, y30)):
        model = GradientBoostingRegressor(n_estimators=120, max_depth=4, learning_rate=0.08, random_state=seed)
        model.fit(X[train], y[train])
        pred = model.predict(X[test])
        models[f"model_{horizon}m.joblib"] = model
        report["metrics"][f"{horizon}m"] = {
            "mae_cm": float(mean_absolute_error(y[test], pred)),
            "rmse_cm": float(np.sqrt(mean_squared_error(y[test], pred))),
            "r2": float(r2_score(y[test], pred)),
            "persistence_mae_cm": float(mean_absolute_error(y[test], X[test, 0])),
        }
    if np.unique(yd[train]).size == 2:
        classifier = GradientBoostingClassifier(n_estimators=100, max_depth=4, learning_rate=0.08, random_state=seed)
        classifier.fit(X[train], yd[train])
        models["classifier_danger.joblib"] = classifier
        report["classifier_auc_30cm"] = (float(roc_auc_score(yd[test], classifier.predict_proba(X[test])[:, 1]))
                                          if np.unique(yd[test]).size == 2 else None)
    if output_dir is not None:
        output = Path(output_dir)
        output.mkdir(parents=True, exist_ok=True)
        if export_models:
            if "classifier_danger.joblib" not in models:
                raise ValueError("Need both training classes to export a complete model set")
            for name, model in models.items():
                joblib.dump(model, output / name)
            joblib.dump(FEATURE_NAMES, output / "feature_names.joblib")
        (output / "training_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=int, default=600)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--export-models", action="store_true")
    args = parser.parse_args()
    print(json.dumps(train_models(args.events, args.seed, args.output, args.export_models), indent=2))


if __name__ == "__main__":
    main()
