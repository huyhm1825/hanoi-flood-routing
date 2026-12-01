"""Predeclared one-factor ablations and paired deployment-day bootstrap."""
import json
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from xgboost import XGBRegressor

from research.common import OUTPUT, digest, save_json, utc_now
from research.forecast import RUN, atomic_npz, candidates, context_lock, experiment_config, load_data
from research.metrics import paired_arrays, regression_metrics

ABLATION_RUN = OUTPUT / 'ablation'


def cluster_bootstrap(y, prediction, reference, cluster, repetitions=1000, seed=20261127):
    """CI for bMAE(model)-bMAE(reference); resample whole deployment-days."""
    y, prediction = paired_arrays(y, prediction)
    _, reference = paired_arrays(y, reference)
    cluster = np.asarray(cluster)
    if cluster.shape != y.shape or repetitions < 1:
        raise ValueError('Aligned clusters and positive repetitions required')
    unique, index = np.unique(cluster, return_inverse=True)
    wet = y >= 10
    counts = [np.bincount(index, weights=mask, minlength=len(unique)) for mask in (~wet, wet)]
    errors = [np.bincount(index, weights=np.abs(p - y) * mask, minlength=len(unique))
              for p in (prediction, reference) for mask in (~wet, wet)]
    stats = np.column_stack((*counts, *errors))
    rng = np.random.default_rng(seed)
    differences = []
    for _ in range(repetitions):
        sample = stats[rng.integers(0, len(unique), len(unique))].sum(axis=0) if len(unique) else np.zeros(6)
        if sample[0] and sample[1]:
            differences.append(float(.5 * ((sample[2]-sample[4])/sample[0] + (sample[3]-sample[5])/sample[1])))
    base, control = regression_metrics(y, prediction), regression_metrics(y, reference)
    point = base['bmae_cm'] - control['bmae_cm'] if base['bmae_cm'] is not None and control['bmae_cm'] is not None else None
    return {'bmae_difference_cm': point, 'ci_low_cm': float(np.quantile(differences, .025)) if differences else None,
            'ci_high_cm': float(np.quantile(differences, .975)) if differences else None,
            'clusters': len(unique), 'wet_clusters': int((counts[1] > 0).sum()),
            'bootstrap_requested': repetitions, 'bootstrap_valid': len(differences),
            'cluster_unit': 'deployment_UTC_day', 'negative_difference_favors_model': True,
            'caution': 'Descriptive interval; dependence across days/stations may remain.'}


def ablation_variants(config):
    return ['anchor'] + config['ablation']['one_factor_variants']


def transformed_prediction(model, X, variant):
    values = model.predict(X[:, :6] if variant == 'history_only_6' else X)
    if variant == 'delta_target':
        values = values + X[:, 0]
    if not np.isfinite(values).all():
        raise ValueError('Invalid ablation predictions')
    return np.maximum(0, values).astype(np.float32)


def main():
    config = experiment_config()
    context = context_lock()
    context['ablation_code_sha256'] = digest(__file__)
    data = load_data()
    train = data['split'] == 0
    Xtrain, ytrain = data['X'][train], data['y'][train]
    anchor = next(r for r in candidates(config) if r['id'] == config['ablation']['anchor'])
    ABLATION_RUN.mkdir(parents=True, exist_ok=True)
    lock = {'context': context, 'anchor': anchor, 'variants': ablation_variants(config),
            'selection': 'No tuning: one factor at a time, anchor and all variants fixed before test'}
    lock_path = ABLATION_RUN / 'run_lock.json'
    if lock_path.exists():
        if json.loads(lock_path.read_text(encoding='utf-8')) != lock:
            raise ValueError('Ablation context changed; use a new run')
    else:
        save_json(lock_path, lock)
    rows, intervals = [], []
    for variant in ablation_variants(config):
        if (ABLATION_RUN / 'STOP_TRAIN').exists():
            raise SystemExit('Stopped between complete ablation candidates')
        folder = ABLATION_RUN / variant
        folder.mkdir(exist_ok=True)
        model_path, meta_path = folder / 'model.joblib', folder / 'model.json'
        if meta_path.exists():
            meta = json.loads(meta_path.read_text(encoding='utf-8'))
            if digest(model_path) != meta['model_sha256']:
                raise ValueError('Ablation model checksum mismatch')
            model = joblib.load(model_path)
        else:
            params = dict(anchor['params'])
            if variant == 'loss_l1':
                params['objective'] = 'reg:absoluteerror'
            print(json.dumps({'ablation': variant, 'stage': 'fit'}), flush=True)
            started = time.perf_counter()
            existing_id = anchor['id'] if variant == 'anchor' else 'xgb_l1_d3' if variant == 'loss_l1' else None
            reused = existing_id is not None and (RUN / existing_id / 'validation.json').exists()
            if reused:
                previous = json.loads((RUN / existing_id / 'validation.json').read_text(encoding='utf-8'))
                expected_context = {k:v for k,v in context.items() if k != 'ablation_code_sha256'}
                if previous['context'] != expected_context or previous['candidate']['params'] != params or digest(RUN / existing_id / 'model.joblib') != previous['model_sha256']:
                    raise ValueError('Reusable model differs from fixed ablation parameters')
                model = joblib.load(RUN / existing_id / 'model.joblib')
                fit_seconds = previous['fit_seconds']
            else:
                model = XGBRegressor(**params)
                fit_X = Xtrain[:, :6] if variant == 'history_only_6' else Xtrain
                fit_y = ytrain - Xtrain[:, 0] if variant == 'delta_target' else ytrain
                weight = np.where(ytrain >= 10, 5.0, 1.0) if variant == 'wet_weight_5' else None
                model.fit(fit_X, fit_y, sample_weight=weight)
                fit_seconds = time.perf_counter() - started
            temp = model_path.with_suffix('.joblib.tmp')
            joblib.dump(model, temp, compress=3)
            temp.replace(model_path)
            meta = {'model_sha256': digest(model_path), 'fit_seconds': fit_seconds, 'params': params,
                    'variant': variant, 'reused_from_forecast': existing_id if reused else None, 'at_utc': utc_now()}
            save_json(meta_path, meta)
        for code, name in [(1, 'validation'), (2, 'test'), (3, 'legacy_test')]:
            index = np.flatnonzero(data['split'] == code)
            if not len(index):
                continue
            values = transformed_prediction(model, data['X'][index], variant)
            atomic_npz(folder / f'{name}_predictions.npz', row_index=index, prediction=values)
            metrics = regression_metrics(data['y'][index], values)
            rows.append({'variant': variant, 'cohort': name, **metrics, 'fit_seconds': meta['fit_seconds']})
            print(json.dumps({'ablation': variant, 'cohort': name, **metrics}), flush=True)
            if code == 1 or variant == 'anchor':
                continue
            reference = np.load(ABLATION_RUN / 'anchor' / f'{name}_predictions.npz')['prediction']
            clusters = np.array([f'{d}:{day}' for d, day in zip(data['deployment_index'][index],
                               data['decision_ns'][index] // (86400 * 10**9))])
            intervals.append({'study': 'ablation', 'model': variant, 'reference': 'anchor', 'cohort': name,
                              **cluster_bootstrap(data['y'][index], values, reference, clusters,
                                  config['ablation']['bootstrap_repetitions'], config['seed'])})
        del model
    selection = json.loads((RUN / 'selection_lock.json').read_text(encoding='utf-8'))
    for code, name in [(2, 'test'), (3, 'legacy_test')]:
        index = np.flatnonzero(data['split'] == code)
        if not len(index):
            continue
        clusters = np.array([f'{d}:{day}' for d, day in zip(data['deployment_index'][index],
                           data['decision_ns'][index] // (86400 * 10**9))])
        reference = np.load(RUN / 'persistence' / f'{name}_predictions.npz')['prediction']
        for family, model_id in selection['selected_by_family'].items():
            values = np.load(RUN / model_id / f'{name}_predictions.npz')['prediction']
            intervals.append({'study': 'forecast', 'model': model_id, 'reference': 'persistence', 'cohort': name,
                              **cluster_bootstrap(data['y'][index], values, reference, clusters,
                                  config['ablation']['bootstrap_repetitions'], config['seed'])})
    pd.DataFrame(rows).to_csv(OUTPUT / 'ablation.csv', index=False)
    pd.DataFrame(intervals).to_csv(OUTPUT / 'bootstrap_intervals.csv', index=False)
    save_json(ABLATION_RUN / 'completion.json', {'complete': True, 'context': context, 'at_utc': utc_now()})


if __name__ == '__main__':
    main()
