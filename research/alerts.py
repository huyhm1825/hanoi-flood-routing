"""Classifier and regression/OR comparison; threshold selection on validation only."""
import json
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from xgboost import XGBClassifier

from research.common import OUTPUT, digest, save_json, utc_now
from research.events import episode_metrics
from research.forecast import RUN, atomic_npz, context_lock, experiment_config, load_data
from research.metrics import classification_metrics, select_threshold

ALERT_RUN = OUTPUT / 'alerts'


def aligned_predictions(path, indices):
    values = np.load(path, allow_pickle=False)
    if not np.array_equal(values['row_index'], indices):
        raise ValueError('Prediction rows do not align with this cohort')
    return values['prediction']


def main():
    context = context_lock()
    context['alert_code_sha256'] = {name: digest(Path(__file__).with_name(name)) for name in ('alerts.py', 'events.py')}
    config = experiment_config()
    selection_path = RUN / 'selection_lock.json'
    selection = json.loads(selection_path.read_text(encoding='utf-8'))
    base_context = {key: value for key, value in context.items() if key != 'alert_code_sha256'}
    if selection['context'] != base_context:
        raise ValueError('Forecast validation context changed')
    selected_regressor = selection['best_validation_model']
    regfolder = RUN / selected_regressor
    data = load_data()
    train, valid = [np.flatnonzero(data['split'] == code) for code in (0, 1)]
    y = data['y'] >= 10
    if np.unique(y[train]).size != 2 or np.unique(y[valid]).size != 2:
        raise ValueError('Both classes required in training and validation')
    ALERT_RUN.mkdir(parents=True, exist_ok=True)
    settings = config['classification']
    params = {**config['xgb_common'], **{k: settings[k] for k in ('objective', 'max_depth', 'n_estimators',
               'learning_rate', 'scale_pos_weight')}, 'random_state': config['seed'], 'n_jobs': config['threads']}
    lock = {'context': context, 'selected_regressor': selected_regressor,
            'forecast_selection_sha256': digest(selection_path), 'params': params}
    lock_path = ALERT_RUN / 'run_lock.json'
    if lock_path.exists():
        if json.loads(lock_path.read_text(encoding='utf-8')) != lock:
            raise ValueError('Alert run changed; use a new version')
    else:
        save_json(lock_path, lock)
    validation_path = ALERT_RUN / 'validation.json'
    model_path = ALERT_RUN / 'classifier.joblib'
    val_probs_path = ALERT_RUN / 'classifier_validation_probabilities.npz'
    if validation_path.exists():
        report = json.loads(validation_path.read_text(encoding='utf-8'))
        if digest(model_path) != report['model_sha256'] or digest(val_probs_path) != report['predictions_sha256']:
            raise ValueError('Cached classifier or predictions changed')
        model = joblib.load(model_path)
        val_probs = aligned_predictions(val_probs_path, valid)
    else:
        model = XGBClassifier(**params)
        print(json.dumps({'stage': 'classifier_fit', 'n_train': len(train), 'positives': int(y[train].sum())}), flush=True)
        started = time.perf_counter()
        model.fit(data['X'][train], y[train].astype(np.int8))
        fit_seconds = time.perf_counter() - started
        val_probs = model.predict_proba(data['X'][valid])[:, 1]
        temp = model_path.with_suffix('.joblib.tmp')
        joblib.dump(model, temp, compress=3)
        temp.replace(model_path)
        atomic_npz(val_probs_path, row_index=valid, prediction=val_probs)
        report = {'model_sha256': digest(model_path), 'predictions_sha256': digest(val_probs_path),
                  'fit_seconds': fit_seconds, 'created_at_utc': utc_now()}
        save_json(validation_path, report)
    for cohort in ('validation', 'test', 'legacy_test'):
        path = regfolder / f'{cohort}.json'
        if not path.exists():
            if cohort == 'validation' or np.any(data['split'] == (2 if cohort == 'test' else 3)):
                raise ValueError('Forecast evaluation must finish before alerts')
            continue
        regression_report = json.loads(path.read_text(encoding='utf-8'))
        if digest(regfolder / f'{cohort}_predictions.npz') != regression_report['predictions_sha256']:
            raise ValueError('Forecast predictions changed')
    regression_val = aligned_predictions(regfolder / 'validation_predictions.npz', valid)
    best_cls, cls_sweep = select_threshold(y[valid], val_probs, settings['probability_threshold_grid'])
    best_hybrid, hybrid_sweep = select_threshold(y[valid], val_probs, settings['probability_threshold_grid'], regression_val >= 10)
    threshold_lock = {'context': context, 'classifier_threshold': best_cls['threshold'],
                      'hybrid_threshold': best_hybrid['threshold'], 'selected_regressor': selected_regressor,
                      'classifier_sha256': digest(model_path), 'created_before_test_at_utc': utc_now()}
    threshold_path = ALERT_RUN / 'threshold_lock.json'
    if threshold_path.exists():
        old = json.loads(threshold_path.read_text(encoding='utf-8'))
        threshold_lock['created_before_test_at_utc'] = old['created_before_test_at_utc']
        if old != threshold_lock:
            raise ValueError('Threshold lock differs; never revise using test')
    else:
        save_json(threshold_path, threshold_lock)
    pd.DataFrame([{'rule': rule, **row} for rule, rows in [('classifier', cls_sweep), ('hybrid', hybrid_sweep)]
                  for row in rows]).to_csv(ALERT_RUN / 'threshold_sweep_validation.csv', index=False)
    metric_rows, event_rows, episodes = [], [], []
    per_sensor = []
    for code, name in [(1, 'validation'), (2, 'test'), (3, 'legacy_test')]:
        indices = np.flatnonzero(data['split'] == code)
        if not len(indices):
            continue
        probabilities = val_probs if code == 1 else model.predict_proba(data['X'][indices])[:, 1]
        regression = aligned_predictions(regfolder / f'{name}_predictions.npz', indices)
        reg_alert = regression >= 10
        policies = {'regressor_only': reg_alert,
                    'classifier_only': probabilities >= best_cls['threshold'],
                    'hybrid_or': reg_alert | (probabilities >= best_hybrid['threshold'])}
        atomic_npz(ALERT_RUN / f'{name}_predictions.npz', row_index=indices, probability=probabilities,
                   regression_cm=regression, **policies)
        deployment = data['deployments'][data['deployment_index'][indices]]
        times = data['decision_ns'][indices]
        for rule, alarm in policies.items():
            metrics = classification_metrics(y[indices], alarm, probabilities if rule == 'classifier_only' else None)
            metric_rows.append({'cohort': name, 'rule': rule, 'selected_regressor': selected_regressor, **metrics})
            summary, records = episode_metrics(times, y[indices], alarm, deployment)
            event_rows.append({'cohort': name, 'rule': rule, **summary})
            episodes.extend({'cohort': name, 'rule': rule, **r} for r in records)
            months = pd.to_datetime(times, utc=True).strftime('%Y-%m')
            groups = pd.DataFrame({'deployment': deployment, 'month': months}).groupby(['deployment', 'month']).indices
            for (sensor, month), positions in groups.items():
                per_sensor.append({'cohort': name, 'rule': rule, 'deployment': sensor, 'month': month,
                                   **classification_metrics(y[indices][positions], alarm[positions])})
            print(json.dumps({'cohort': name, 'rule': rule, **metrics, 'events': summary}), flush=True)
    pd.DataFrame(metric_rows).to_csv(OUTPUT / 'alert_comparison.csv', index=False)
    pd.DataFrame(event_rows).to_csv(OUTPUT / 'event_metrics.csv', index=False)
    pd.DataFrame(episodes).to_csv(ALERT_RUN / 'episodes.csv', index=False)
    pd.DataFrame(per_sensor).to_csv(ALERT_RUN / 'by_deployment_month.csv', index=False)
    save_json(ALERT_RUN / 'completion.json', {'complete': True, 'context': context, 'at_utc': utc_now(),
                                            'threshold_lock_sha256': digest(threshold_path),
                                            'limitations': ['Target bin-end onset has 5-minute resolution, not exact physical onset.',
                                                            'Processed targets are offline silver labels; censoring and missing coverage are explicit.']})


if __name__ == '__main__':
    main()
