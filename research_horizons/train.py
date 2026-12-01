"""Fixed previously selected recipe, retrained on identical rows per horizon.

This is a bounded exploratory follow-up, not a new untouched test or a complete
repetition of the five-family comparison. Selection uses validation only.
"""
import platform
import time
import joblib
import numpy as np
import pandas as pd
import xgboost
from xgboost import XGBRegressor, XGBClassifier
from research import metrics
from research_horizons.common import *

POLICIES = ('persistence', 'linear10', 'xgb_l1_delta', 'classifier', 'hybrid')

def prediction(model, X, horizon, kind):
    X = np.asarray(X, dtype=np.float32)
    if horizon not in HORIZONS or X.ndim != 2 or X.shape[1] != 17 or not np.isfinite(X).all():
        raise ValueError('Expected finite 17 features and a supported horizon')
    if kind == 'persistence':
        result = X[:, 0]
    elif kind == 'linear10':
        result = X[:, 0] + horizon * X[:, 7]
    elif kind == 'xgb_l1_delta':
        result = X[:, 0] + model.predict(X)
    else:
        raise ValueError('Unknown regression policy')
    if not np.isfinite(result).all():
        raise ValueError('Nonfinite model output')
    return np.maximum(0, result).astype(np.float32)

def false_alarm_episodes(times, dep, alert, wet):
    times, dep = np.asarray(times), np.asarray(dep)
    order = np.lexsort((times, dep))
    t, d = times[order], dep[order]
    false = (np.asarray(alert, dtype=bool) & ~np.asarray(wet, dtype=bool))[order]
    adjacent = (np.diff(t) == STEP_NS) & (d[1:] == d[:-1])
    count = int(np.sum(false & ~np.r_[False, false[:-1] & adjacent])) if len(t) else 0
    days = len(t) * 5 / 1440
    return {'false_alarm_episodes': count, 'covered_deployment_days': days,
            'false_alarm_episodes_per_deployment_day': count / days if days else None}

def onset_metrics(data, rows, horizon_index, all_alert):
    if rows.ndim != 2 or rows.shape[1] != 4:
        raise ValueError('Expected aligned four-horizon onset rows')
    own = rows[:, horizon_index]
    dry = data['X'][own, 0] < 10
    all_dry = (data['X'][rows, 0] < 10).all(axis=1)
    alarm = all_alert[own]
    n = len(rows)
    return {'shared_onsets': n, 'hit_at_nominal_lead': int(alarm.sum()),
            'hit_rate': float(alarm.mean()) if n else None,
            'raw_already_wet_at_decision': int((~dry).sum()),
            'hit_while_current_raw_dry': int((alarm & dry).sum()),
            'early_hit_rate_all_shared_onsets': float((alarm & dry).mean()) if n else None,
            'shared_onsets_raw_dry_all_horizons': int(all_dry.sum()),
            'hit_on_shared_all_dry': int(alarm[all_dry].sum()),
            'hit_rate_on_shared_all_dry': float(alarm[all_dry].mean()) if all_dry.any() else None}

def dump(model, path):
    tmp = path.with_name(path.name + '.tmp')
    joblib.dump(model, tmp, compress=3)
    tmp.replace(path)

def main():
    protected = verify_previous()
    data, onsets = load_data()
    cfg = read(HERE / 'experiments.json')
    files = list(HERE.glob('*.py')) + [HERE / 'protocol.json', HERE / 'experiments.json', Path(metrics.__file__)]
    context = {'dataset_sha256': digest(OUT / 'windows.npz'), 'onsets_sha256': digest(OUT / 'onsets.npz'),
        'code_sha256': {str(p.resolve()): digest(p) for p in sorted(files)},
        'versions': {'python': platform.python_version(), 'numpy': np.__version__, 'pandas': pd.__version__, 'xgboost': xgboost.__version__}}
    immutable_json(OUT / 'run_lock.json', context)
    train = np.flatnonzero(data['split'] == 0)
    valid = np.flatnonzero(data['split'] == 1)
    params = {**cfg['xgb'], 'n_jobs': cfg['threads'], 'random_state': cfg['seed']}
    all_reg, all_alerts, all_onsets = [], [], []
    for j, h in enumerate(HORIZONS):
        folder = OUT / 'models' / f'h{h}'
        folder.mkdir(parents=True, exist_ok=True)
        if (OUT / 'STOP_TRAIN').exists():
            raise SystemExit('Stopped between completed horizons; remove STOP_TRAIN only to resume')
        result_path = folder / 'completion.json'
        if result_path.exists():
            done = read(result_path)
            if done['context'] != context:
                raise ValueError('Context changed')
            for name, sha in done['artifacts'].items():
                if digest(folder / name) != sha:
                    raise ValueError(f'Changed artifact: {name}')
            all_reg.extend(done['regression']); all_alerts.extend(done['alerts']); all_onsets.extend(done['onsets'])
            print({'reused_horizon': h}, flush=True)
            continue
        ytrain = data['y'][train, j]
        wet_train = ytrain >= 10
        if not wet_train.any() or wet_train.all():
            raise ValueError('Training requires both classes')
        factor = float((~wet_train).sum() / wet_train.sum())
        weights = np.where(wet_train, factor, 1).astype(np.float32)
        started = time.perf_counter()
        print({'training_horizon': h, 'train_rows': len(train), 'wet_weight': factor}, flush=True)
        reg = XGBRegressor(**params, objective='reg:absoluteerror')
        reg.fit(data['X'][train], ytrain - data['X'][train, 0], sample_weight=weights)
        reg_seconds = time.perf_counter() - started
        dump(reg, folder / 'regressor.joblib')
        started = time.perf_counter()
        clf = XGBClassifier(**params, objective='binary:logistic', eval_metric='logloss', scale_pos_weight=1.)
        clf.fit(data['X'][train], wet_train)
        clf_seconds = time.perf_counter() - started
        dump(clf, folder / 'classifier.joblib')
        val_pred = prediction(reg, data['X'][valid], h, 'xgb_l1_delta')
        val_prob = clf.predict_proba(data['X'][valid])[:, 1]
        chosen, sweep = metrics.select_threshold(data['y'][valid, j] >= 10, val_prob, cfg['threshold_grid'])
        hybrid, hybrid_sweep = metrics.select_threshold(data['y'][valid, j] >= 10, val_prob, cfg['threshold_grid'], val_pred >= 10)
        selection = {'context': context, 'classifier': chosen, 'hybrid': hybrid,
                     'classifier_sweep': sweep, 'hybrid_sweep': hybrid_sweep, 'test_used_for_selection': False}
        immutable_json(folder / 'selection_lock.json', selection)
        pred = prediction(reg, data['X'], h, 'xgb_l1_delta')
        prob = clf.predict_proba(data['X'])[:, 1]
        forecasts = {k: prediction(None, data['X'], h, k) for k in ('persistence', 'linear10')}
        forecasts['xgb_l1_delta'] = pred
        alerts = {k: p >= 10 for k, p in forecasts.items()}
        alerts['classifier'] = prob >= chosen['threshold']
        alerts['hybrid'] = (pred >= 10) | (prob >= hybrid['threshold'])
        atomic_npz(folder / 'predictions.npz', regression=pred, classifier_score=prob)
        reg_rows, alert_rows, onset_rows = [], [], []
        for code, name in enumerate(SPLITS):
            if code == 0:
                continue  # No training-set scores presented as generalization.
            ix = np.flatnonzero(data['split'] == code)
            y = data['y'][ix, j]
            for policy, values in forecasts.items():
                reg_rows.append({'horizon_minutes': h, 'cohort': name, 'policy': policy,
                                 **metrics.regression_metrics(y, values[ix])})
            for policy, values in alerts.items():
                for scope in ('all_decisions', 'current_raw_below_10cm'):
                    indices = ix if scope == 'all_decisions' else ix[data['X'][ix, 0] < 10]
                    alert_rows.append({'horizon_minutes': h, 'cohort': name, 'policy': policy, 'scope': scope,
                        **metrics.classification_metrics(data['y'][indices, j] >= 10, values[indices]),
                        **false_alarm_episodes(data['decision_ns'][indices], data['deployment_index'][indices], values[indices], data['y'][indices, j] >= 10)})
                rows = onsets['decision_rows'][onsets['split'] == code]
                onset_rows.append({'horizon_minutes': h, 'cohort': name, 'policy': policy,
                                  **onset_metrics(data, rows, j, values)})
        done = {'context': context, 'at_utc': utc_now(), 'horizon_minutes': h,
                'regressor_fit_seconds': reg_seconds, 'classifier_fit_seconds': clf_seconds, 'train_wet_weight': factor,
                'artifacts': {f: digest(folder / f) for f in ('regressor.joblib', 'classifier.joblib', 'predictions.npz', 'selection_lock.json')},
                'regression': reg_rows, 'alerts': alert_rows, 'onsets': onset_rows}
        save_json(result_path, done)
        all_reg.extend(reg_rows); all_alerts.extend(alert_rows); all_onsets.extend(onset_rows)
        print({'completed_horizon': h, 'fit_seconds': round(reg_seconds + clf_seconds, 1),
               'classifier_threshold': chosen['threshold'], 'hybrid_threshold': hybrid['threshold']}, flush=True)
        del reg, clf, forecasts, alerts, pred, prob
    for filename, rows in (('regression_metrics.csv', all_reg), ('alert_metrics.csv', all_alerts), ('shared_onset_metrics.csv', all_onsets)):
        pd.DataFrame(rows).to_csv(OUT / filename, index=False)
    save_json(OUT / 'training_completion.json', {'complete': True, 'at_utc': utc_now(),
        'context': context, 'protected': verify_previous(), 'horizons_minutes': list(HORIZONS),
        'metrics_sha256': {f: digest(OUT / f) for f in ('regression_metrics.csv', 'alert_metrics.csv', 'shared_onset_metrics.csv')}})
    print('Horizon study complete; runtime models unchanged', flush=True)

if __name__ == '__main__':
    main()
