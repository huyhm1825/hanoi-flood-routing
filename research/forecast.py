"""Reproducible five-family comparison. Tune on validation, then unlock test."""
import argparse
import json
import platform
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
import xgboost
from sklearn.ensemble import RandomForestRegressor
from xgboost import XGBRegressor

from research.common import OUTPUT, PROTOCOL_PATH, digest, read_protocol, save_json, utc_now
from research.metrics import regression_metrics

EXPERIMENT_PATH = Path(__file__).with_name('experiments.json')
RUN = OUTPUT / 'forecast'


def experiment_config():
    return json.loads(EXPERIMENT_PATH.read_text(encoding='utf-8'))


def candidates(config):
    seed, threads = config['seed'], config['threads']
    records = [{'id': name, 'family': name, 'params': {}} for name in config['baselines']]
    for grid in config['rf_grid']:
        records.append({'id': f"rf_d{grid['max_depth']}", 'family': 'random_forest',
                        'params': {**config['rf_common'], **grid, 'random_state': seed, 'n_jobs': threads}})
    for family, objective in [('xgb_l2', 'reg:squarederror'), ('xgb_l1', 'reg:absoluteerror')]:
        for grid in config['xgb_grid']:
            records.append({'id': f"{family}_d{grid['max_depth']}", 'family': family,
                            'params': {**config['xgb_common'], **grid, 'objective': objective,
                                       'random_state': seed, 'n_jobs': threads}})
    return records


def make_model(record):
    if record['family'] == 'random_forest':
        return RandomForestRegressor(**record['params'])
    if record['family'].startswith('xgb_'):
        return XGBRegressor(**record['params'])
    if record['family'] in ('persistence', 'linear10'):
        return None
    raise ValueError('Unknown family')


def predict(record, model, X):
    if record['family'] == 'persistence':
        values = X[:, 0]
    elif record['family'] == 'linear10':
        values = X[:, 0] + 10 * X[:, 7]
    else:
        values = model.predict(X)
    values = np.asarray(values, dtype=np.float32)
    if not np.isfinite(values).all():
        raise ValueError('Nonfinite model output')
    return np.maximum(0, values)


def atomic_npz(path, **arrays):
    temporary = path.with_suffix('.npz.tmp')
    with temporary.open('wb') as handle:
        np.savez_compressed(handle, **arrays)
    temporary.replace(path)


def context_lock():
    dataset = OUTPUT / 'windows.npz'
    manifest = json.loads((OUTPUT / 'dataset_manifest.json').read_text(encoding='utf-8'))
    if not manifest['complete'] or digest(dataset) != manifest['dataset_sha256']:
        raise ValueError('Dataset incomplete or checksum mismatch')
    protocol_hash = digest(PROTOCOL_PATH)
    if protocol_hash != manifest['protocol_sha256']:
        raise ValueError('Protocol changed since window preparation')
    if manifest.get('prepare_code_sha256') != digest(Path(__file__).with_name('prepare.py')):
        raise ValueError('Preprocessing code changed; rebuild the dataset with the audited implementation')
    versions = {'python': platform.python_version(), 'numpy': np.__version__, 'pandas': pd.__version__,
                'sklearn': sklearn.__version__, 'xgboost': xgboost.__version__}
    return {'dataset_sha256': manifest['dataset_sha256'], 'protocol_sha256': protocol_hash,
            'experiment_sha256': digest(EXPERIMENT_PATH), 'versions': versions,
            'code_sha256': {name: digest(Path(__file__).with_name(name)) for name in ('forecast.py', 'metrics.py', 'prepare.py')}}


def check_stop():
    if (RUN / 'STOP_TRAIN').exists():
        raise SystemExit('Stopped between complete candidates; remove STOP_TRAIN to resume cached work')


def load_data():
    return dict(np.load(OUTPUT / 'windows.npz', allow_pickle=False))


def tune(data, context, config):
    RUN.mkdir(parents=True, exist_ok=True)
    lock_path = RUN / 'run_lock.json'
    if lock_path.exists():
        if json.loads(lock_path.read_text(encoding='utf-8'))['context'] != context:
            raise ValueError('Run context changed; do not overwrite existing results. Use a new version.')
    else:
        save_json(lock_path, {'created_at_utc': utc_now(), 'context': context,
                             'candidates': candidates(config), 'selection_rule': config['selection']})
    train = np.flatnonzero(data['split'] == 0)
    valid = np.flatnonzero(data['split'] == 1)
    if not len(train) or not len(valid):
        raise ValueError('Empty training or validation split')
    if not np.any(data['y'][valid] >= 10) or not np.any(data['y'][valid] < 10):
        raise ValueError('Validation bMAE needs wet and dry labels')
    Xtrain, ytrain = data['X'][train], data['y'][train]
    Xvalid, yvalid = data['X'][valid], data['y'][valid]
    reports = []
    for record in candidates(config):
        check_stop()
        folder = RUN / record['id']
        folder.mkdir(exist_ok=True)
        report_path = folder / 'validation.json'
        if report_path.exists():
            report = json.loads(report_path.read_text(encoding='utf-8'))
            if report['context'] != context or report['candidate'] != record:
                raise ValueError('Cached candidate context mismatch')
            if digest(folder / 'validation_predictions.npz') != report['predictions_sha256']:
                raise ValueError('Cached prediction checksum mismatch')
            if report['model_sha256'] and digest(folder / 'model.joblib') != report['model_sha256']:
                raise ValueError('Cached model checksum mismatch')
            reports.append(report)
            print(json.dumps({'candidate': record['id'], 'cached': True}), flush=True)
            continue
        print(json.dumps({'candidate': record['id'], 'stage': 'fit', 'n_train': len(train)}), flush=True)
        model = make_model(record)
        started = time.perf_counter()
        if model is not None:
            model.fit(Xtrain, ytrain)
        fit_seconds = time.perf_counter() - started
        started = time.perf_counter()
        prediction = predict(record, model, Xvalid)
        predict_seconds = time.perf_counter() - started
        metrics = regression_metrics(yvalid, prediction)
        model_hash = None
        if model is not None:
            temp = folder / 'model.joblib.tmp'
            joblib.dump(model, temp, compress=3)
            temp.replace(folder / 'model.joblib')
            model_hash = digest(folder / 'model.joblib')
        prediction_path = folder / 'validation_predictions.npz'
        atomic_npz(prediction_path, row_index=valid, prediction=prediction)
        report = {'candidate': record, 'context': context, 'created_at_utc': utc_now(), 'n_train': len(train),
                  'fit_seconds': fit_seconds, 'validation_predict_seconds': predict_seconds,
                  'metrics': metrics, 'model_sha256': model_hash, 'predictions_sha256': digest(prediction_path)}
        save_json(report_path, report)
        reports.append(report)
        del model
        print(json.dumps({'candidate': record['id'], **metrics, 'fit_seconds': fit_seconds}), flush=True)
    families = {}
    for report in reports:
        families.setdefault(report['candidate']['family'], []).append(report)
    selected = {family: min(items, key=lambda r: (r['metrics']['bmae_cm'], r['candidate']['id']))['candidate']['id']
                for family, items in families.items()}
    best = min(reports, key=lambda r: (r['metrics']['bmae_cm'], r['candidate']['id']))['candidate']['id']
    locked = {'context': context, 'locked_before_test_at_utc': utc_now(), 'selected_by_family': selected,
              'best_validation_model': best, 'test_used_for_selection': False,
              'candidate_validation_hashes': {r['candidate']['id']: digest(RUN / r['candidate']['id'] / 'validation.json') for r in reports}}
    selection_path = RUN / 'selection_lock.json'
    if selection_path.exists():
        old = json.loads(selection_path.read_text(encoding='utf-8'))
        # Preserve first lock timestamp so repeated tuning does not alter the audit trail.
        locked['locked_before_test_at_utc'] = old['locked_before_test_at_utc']
        if old != locked:
            raise ValueError('Existing selection differs; never silently revise after test')
    else:
        save_json(selection_path, locked)
    pd.DataFrame([{'candidate': r['candidate']['id'], 'family': r['candidate']['family'],
                   **r['metrics'], 'fit_seconds': r['fit_seconds']} for r in reports]).to_csv(OUTPUT / 'validation_comparison.csv', index=False)
    print(json.dumps({'selection_locked': selected, 'best_validation_model': best}), flush=True)


def evaluate(data, context):
    selection_path = RUN / 'selection_lock.json'
    selection = json.loads(selection_path.read_text(encoding='utf-8'))
    if selection['context'] != context:
        raise ValueError('Test prohibited: context differs from locked validation run')
    for identifier, expected in selection['candidate_validation_hashes'].items():
        if digest(RUN / identifier / 'validation.json') != expected:
            raise ValueError('Validation report changed after lock')
    rows = []
    for family, identifier in selection['selected_by_family'].items():
        check_stop()
        folder = RUN / identifier
        report = json.loads((folder / 'validation.json').read_text(encoding='utf-8'))
        if report['model_sha256'] and digest(folder / 'model.joblib') != report['model_sha256']:
            raise ValueError('Selected model changed since validation')
        model = joblib.load(folder / 'model.joblib') if report['model_sha256'] else None
        rows.append({'candidate': identifier, 'family': family, 'cohort': 'validation', **report['metrics']})
        for split, name in [(2, 'test'), (3, 'legacy_test')]:
            indices = np.flatnonzero(data['split'] == split)
            if not len(indices):
                continue
            started = time.perf_counter()
            prediction = predict(report['candidate'], model, data['X'][indices])
            seconds = time.perf_counter() - started
            metrics = regression_metrics(data['y'][indices], prediction)
            prediction_path = folder / f'{name}_predictions.npz'
            atomic_npz(prediction_path, row_index=indices, prediction=prediction)
            save_json(folder / f'{name}.json', {'created_at_utc': utc_now(), 'context': context, 'metrics': metrics,
                                               'selection_lock_sha256': digest(selection_path),
                                               'prediction_seconds': seconds, 'predictions_sha256': digest(prediction_path)})
            rows.append({'candidate': identifier, 'family': family, 'cohort': name, **metrics})
            print(json.dumps({'candidate': identifier, 'cohort': name, **metrics}), flush=True)
        del model
    pd.DataFrame(rows).to_csv(OUTPUT / 'forecast_comparison.csv', index=False)
    save_json(RUN / 'completion.json', {'complete': True, 'context': context, 'at_utc': utc_now(),
                                        'selection_lock_sha256': digest(selection_path),
                                        'table_sha256': digest(OUTPUT / 'forecast_comparison.csv')})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--phase', choices=['tune', 'evaluate', 'all'], default='all')
    args = parser.parse_args()
    context = context_lock()
    data = load_data()
    if args.phase in ('tune', 'all'):
        tune(data, context, experiment_config())
    if args.phase in ('evaluate', 'all'):
        evaluate(data, context)


if __name__ == '__main__':
    main()
