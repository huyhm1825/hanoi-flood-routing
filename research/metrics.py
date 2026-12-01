"""Explicit, auditable scientific metrics; undefined denominators stay null."""
import numpy as np
from sklearn.metrics import average_precision_score, brier_score_loss


def paired_arrays(y, prediction):
    y, prediction = np.asarray(y, dtype=float), np.asarray(prediction, dtype=float)
    if y.ndim != 1 or prediction.shape != y.shape or not np.isfinite(y).all() or not np.isfinite(prediction).all():
        raise ValueError('Metrics require aligned finite one-dimensional arrays')
    return y, prediction


def ratio(numerator, denominator):
    return float(numerator / denominator) if denominator else None


def regression_metrics(y, prediction, threshold=10.0):
    y, prediction = paired_arrays(y, prediction)
    error = np.abs(prediction - y)
    wet = y >= threshold
    dry_mae = float(error[~wet].mean()) if (~wet).any() else None
    wet_mae = float(error[wet].mean()) if wet.any() else None
    return {'n': len(y), 'n_wet': int(wet.sum()), 'mae_cm': float(error.mean()) if len(y) else None,
            'rmse_cm': float(np.sqrt(np.mean(error ** 2))) if len(y) else None,
            'p95_absolute_error_cm': float(np.quantile(error, .95)) if len(y) else None,
            'dry_mae_cm': dry_mae, 'wet_mae_cm': wet_mae,
            'bmae_cm': (dry_mae + wet_mae) / 2 if dry_mae is not None and wet_mae is not None else None}


def classification_metrics(y, alert, probability=None):
    y, alert = paired_arrays(y, alert)
    if not np.isin(y, [0, 1]).all() or not np.isin(alert, [0, 1]).all():
        raise ValueError('Class labels must be binary')
    y, alert = y.astype(bool), alert.astype(bool)
    tp, fp = int((y & alert).sum()), int((~y & alert).sum())
    fn, tn = int((y & ~alert).sum()), int((~y & ~alert).sum())
    result = {'n': len(y), 'tp': tp, 'fp': fp, 'fn': fn, 'tn': tn,
              'precision': ratio(tp, tp + fp), 'recall': ratio(tp, tp + fn),
              'csi': ratio(tp, tp + fp + fn), 'false_alarm_ratio': ratio(fp, tp + fp),
              'false_positive_rate': ratio(fp, fp + tn), 'f1': ratio(2 * tp, 2 * tp + fp + fn)}
    if probability is not None:
        _, probability = paired_arrays(y, probability)
        if ((probability < 0) | (probability > 1)).any():
            raise ValueError('Probabilities must be in [0,1]')
        result['pr_auc_average_precision'] = float(average_precision_score(y, probability)) if y.any() else None
        result['brier'] = float(brier_score_loss(y, probability)) if len(y) else None
    return result


def select_threshold(y, probabilities, grid, fixed_regression_alert=None):
    y, probabilities = paired_arrays(y, probabilities)
    fixed = np.zeros(len(y), dtype=bool) if fixed_regression_alert is None else np.asarray(fixed_regression_alert, dtype=bool)
    if fixed.shape != y.shape or ((probabilities < 0) | (probabilities > 1)).any():
        raise ValueError('Invalid aligned probabilities/regression alerts')
    rows = [{'threshold': float(t), **classification_metrics(y, fixed | (probabilities >= t))} for t in grid]
    if not rows or not np.any(y):
        raise ValueError('Threshold selection requires positive validation labels and candidates')
    selected = max(rows, key=lambda row: (row['csi'], row['recall'], row['threshold']))
    return selected, rows
