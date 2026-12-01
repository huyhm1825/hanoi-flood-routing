"""Rebuild paired 15/30-minute labels from verified monthly raw-input bins."""
import hashlib
import inspect
from pathlib import Path

import numpy as np
import pandas as pd

from research import prepare as old
from research_v3.common import HERE, OUT, V1, DATA, SPLITS, read, digest, save_json, utc_now, immutable_json, atomic_npz, verify_protected


def assign_splits(times, deployment, config):
    times = pd.DatetimeIndex(times)
    start = times - pd.Timedelta(minutes=30)
    future = times + pd.Timedelta(minutes=max(config['horizons_minutes']))
    b1, b2, end = (pd.Timestamp(config[k]) for k in ('train_end_utc', 'validation_end_utc', 'test_end_utc'))
    guard = pd.Timedelta(hours=config['embargo_hours'])
    result = np.full(len(times), -1, dtype=np.int8)
    result[future < b1 - guard] = 0
    result[(start >= b1 + guard) & (future < b2 - guard)] = 1
    result[(start >= b2 + guard) & (future < end)] = 3 if deployment in config['previously_reported_test_deployments'] else 2
    return result


def windows_for_deployment(bins, config):
    if bins.empty or bins['deployment_id'].nunique() != 1:
        raise ValueError('Exactly one nonempty deployment required')
    bins = bins.sort_values('bin_end')
    times = pd.DatetimeIndex(pd.to_datetime(bins['bin_end'], utc=True))
    if times.has_duplicates or times.isna().any():
        raise ValueError('Invalid or duplicate bin times')
    if not (times == times.ceil('5min')).all():
        raise ValueError('Bins must end on the five-minute grid')
    depth = pd.Series(bins['depth_cm'].to_numpy(float), index=times)
    history = np.column_stack([depth.reindex(times - pd.Timedelta(minutes=5*i)).to_numpy() for i in range(6)])
    X = old.features_from_history(history)
    ref = pd.Series(bins['reference_cm'].to_numpy(float), index=times)
    y = np.column_stack([ref.reindex(times + pd.Timedelta(minutes=h)).to_numpy() for h in config['horizons_minutes']])
    split = assign_splits(times, str(bins['deployment_id'].iloc[0]), config)
    history_ok = np.isfinite(X).all(axis=1) & (history >= 0).all(axis=1)
    target_ok = np.isfinite(y) & (y >= 0)
    eligible = history_ok & (split >= 0)
    valid = eligible & target_ok.all(axis=1)
    coverage = {}
    for code, name in enumerate(SPLITS):
        mask = history_ok & (split == code)
        coverage[name] = {
            'history_valid': int(mask.sum()),
            'individually_eligible': {str(h): int((mask & target_ok[:, j]).sum()) for j, h in enumerate(config['horizons_minutes'])},
            'paired_eligible': int((valid & (split == code)).sum())}
    report = {'candidate_decisions': len(times), 'invalid_history': int((~history_ok).sum()),
              'outside_split_with_valid_history': int((history_ok & (split < 0)).sum()),
              'missing_one_or_both_targets_in_split': int((eligible & ~target_ok.all(axis=1)).sum()),
              'retained_windows': int(valid.sum()), 'coverage': coverage}
    return {'X': X[valid], 'y': y[valid].astype(np.float32),
            'decision_ns': times.as_unit('ns').asi8[valid], 'split': split[valid]}, report


def verified_frames():
    source = read(V1 / 'source_manifest.json')
    if not source['complete'] or len(source['files']) != 36:
        raise ValueError('Complete original release required')
    expected_code = hashlib.sha256(inspect.getsource(old.aggregate_observations).encode()).hexdigest()
    frames, hashes = {}, {}
    for record in source['files']:
        raw = DATA / record['file']
        cache = V1 / 'bins' / (raw.stem + '.csv.gz')
        meta = read(cache.with_name(raw.stem + '.json'))
        checks = (digest(raw) == record['sha256'], meta['source_sha256'] == record['sha256'],
                  meta['aggregate_code_sha256'] == expected_code,
                  meta['protocol_sha256'] == source['protocol_sha256'], digest(cache) == meta['bins_sha256'])
        if not all(checks):
            raise ValueError(f'Unverified raw or cached aggregation: {record["file"]}')
        frames[record['file']] = pd.read_csv(cache, dtype={'deployment_id': 'str'})
        hashes[record['file']] = {'raw_sha256': record['sha256'], 'bins_sha256': meta['bins_sha256']}
    return frames, hashes


def main():
    config = read(HERE / 'protocol.json')
    verify_protected()
    frames, source_hashes = verified_frames()
    lock = {'protocol_sha256': digest(HERE / 'protocol.json'), 'source_hashes': source_hashes,
            'source_manifest_sha256': digest(V1 / 'source_manifest.json'),
            'code_sha256': {str(p.resolve()): digest(p) for p in [Path(__file__), HERE / 'common.py', Path(old.__file__)]},
            'numpy': np.__version__, 'pandas': pd.__version__}
    immutable_json(OUT / 'dataset_lock.json', lock)
    if (OUT / 'dataset_manifest.json').exists():
        existing = read(OUT / 'dataset_manifest.json')
        if existing['dataset_lock_sha256'] != digest(OUT / 'dataset_lock.json') or existing['dataset_sha256'] != digest(OUT / 'windows.npz'):
            raise ValueError('Existing v3 output changed')
        print({'reused_verified_dataset': existing['shape']}, flush=True)
        return
    combined, boundary = old.combine_monthly_bins(frames, lambda name: pd.read_csv(
        DATA / name, usecols=old.REQUIRED, dtype={'deployment_id': 'str'}, low_memory=False))
    del frames
    arrays, vocab, indices, reports = [], [], [], {}
    for deployment, group in combined.groupby('deployment_id', sort=True):
        chunk, report = windows_for_deployment(group, config)
        reports[str(deployment)] = report
        indices.append(np.full(len(chunk['y']), len(vocab), dtype=np.int16))
        vocab.append(str(deployment))
        arrays.append(chunk)
    del combined
    packed = {key: np.concatenate([chunk[key] for chunk in arrays]) for key in ('X', 'y', 'decision_ns', 'split')}
    packed['deployment_index'], packed['deployments'] = np.concatenate(indices), np.asarray(vocab)
    packed['horizons_minutes'] = np.asarray(config['horizons_minutes'], dtype=np.int16)
    atomic_npz(OUT / 'windows.npz', **packed)
    cohorts = {}
    for code, name in enumerate(SPLITS):
        mask = packed['split'] == code
        cohorts[name] = {'windows': int(mask.sum()),
            'wet_10cm': {str(h): int((packed['y'][mask, j] >= 10).sum()) for j, h in enumerate(config['horizons_minutes'])},
            'individually_eligible': {str(h): sum(r['coverage'][name]['individually_eligible'][str(h)] for r in reports.values()) for h in config['horizons_minutes']},
            'deployments': sorted(set(packed['deployments'][packed['deployment_index'][mask]].tolist()))}
    manifest = {'complete': True, 'created_at_utc': utc_now(), 'protocol_id': config['protocol_id'],
                'dataset_sha256': digest(OUT / 'windows.npz'), 'dataset_lock_sha256': digest(OUT / 'dataset_lock.json'),
                'shape': list(packed['X'].shape), 'target_shape': list(packed['y'].shape),
                'cohorts': cohorts, 'monthly_boundary_audit': boundary, 'exclusions_by_deployment': reports,
                'protected_files_verified': verify_protected()}
    save_json(OUT / 'dataset_manifest.json', manifest)
    print({'shape': manifest['shape'], 'cohorts': {k: {f: v for f, v in x.items() if f != 'deployments'} for k,x in cohorts.items()}}, flush=True)


if __name__ == '__main__':
    main()
