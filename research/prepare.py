"""Causal raw-input windows with separately labelled offline processed targets."""
import argparse
import hashlib
import inspect
import json
import time

import numpy as np
import pandas as pd

from research.common import DATA, OUTPUT, PROTOCOL_PATH, digest, read_protocol, save_json, utc_now

REQUIRED = ['deployment_id', 'time', 'depth_raw_mm', 'depth_proc_mm']
BIN_COLUMNS = ['deployment_id', 'bin_end', 'depth_cm', 'reference_cm', 'last_observation_at',
               'observations', 'valid_raw_observations']


def aggregate_observations(frame):
    """A right-closed bin ending at t never contains a measurement after t."""
    frame = frame[REQUIRED].copy()
    stats = {'source_rows': len(frame)}
    frame['time'] = pd.to_datetime(frame['time'], format='ISO8601', errors='coerce', utc=True)
    valid_key = frame['time'].notna() & frame['deployment_id'].notna() & frame['deployment_id'].astype(str).str.strip().ne('')
    stats['invalid_key_rows'] = int((~valid_key).sum())
    frame = frame.loc[valid_key].copy()
    for column in ('depth_raw_mm', 'depth_proc_mm'):
        frame[column] = pd.to_numeric(frame[column], errors='coerce').replace([np.inf, -np.inf], np.nan)
    key = ['deployment_id', 'time']
    multiplicity = frame.groupby(key, sort=False)[['depth_raw_mm', 'depth_proc_mm']].nunique(dropna=False)
    conflicts = multiplicity.gt(1).any(axis=1)
    stats['duplicate_rows_removed'] = int(frame.duplicated(key).sum())
    stats['conflicting_timestamps'] = int(conflicts.sum())
    frame = frame.drop_duplicates(key, keep='last').set_index(key)
    if conflicts.any():
        frame.loc[conflicts[conflicts].index, ['depth_raw_mm', 'depth_proc_mm']] = np.nan
    frame = frame.reset_index().sort_values(key, kind='stable')
    stats['invalid_raw_rows'] = int(frame['depth_raw_mm'].isna().sum())
    stats['negative_raw_clipped_rows'] = int(frame['depth_raw_mm'].lt(0).sum())
    stats['invalid_reference_rows'] = int((frame['depth_proc_mm'].isna() | frame['depth_proc_mm'].lt(0)).sum())
    frame['depth_cm'] = frame['depth_raw_mm'].clip(lower=0) / 10.0
    frame['reference_cm'] = (frame['depth_proc_mm'] / 10.0).where(frame['depth_proc_mm'].ge(0))
    frame['bin_end'] = frame['time'].dt.ceil('5min')
    groups = frame.groupby(['deployment_id', 'bin_end'], sort=True)
    summary = groups.agg(depth_cm=('depth_cm', 'median'), observations=('time', 'size'),
                         valid_raw_observations=('depth_cm', 'count'))
    last = groups.tail(1).set_index(['deployment_id', 'bin_end'])
    summary['depth_cm'] = summary['depth_cm'].where(last['depth_cm'].notna())
    summary['reference_cm'] = last['reference_cm']
    summary['last_observation_at'] = last['time']
    summary = summary.reset_index()[BIN_COLUMNS]
    stats['bins'] = len(summary)
    stats['invalid_input_bins'] = int(summary['depth_cm'].isna().sum())
    stats['invalid_reference_bins'] = int(summary['reference_cm'].isna().sum())
    return summary, stats


def features_from_history(history):
    """Columns are current, lag5,...lag25. Six five-minute bins cover (t-30,t]."""
    # Quantize the six input bins once, so saved float32 histories reproduce the
    # same derived features in offline training, bundle inference and replay.
    history = np.asarray(history, dtype=np.float32).astype(np.float64)
    if history.ndim != 2 or history.shape[1] != 6:
        raise ValueError('Expected six ordered history bins')
    rates = (history[:, :1] - history[:, 1:]) / np.arange(5, 30, 5)
    accel = rates[:, 0] - (history[:, 1] - history[:, 2]) / 5
    mean, std = history.mean(axis=1), history.std(axis=1)
    low, high = history.min(axis=1), history.max(axis=1)
    return np.column_stack((history, rates, accel, mean, std, low, high, high - low)).astype(np.float32)


def combine_monthly_bins(frames, load_raw):
    """Reaggregate overlapping bins from original samples, never average medians."""
    tagged = [frame.assign(_source=name) for name, frame in frames.items()]
    combined = pd.concat(tagged, ignore_index=True)
    combined['bin_end'] = pd.to_datetime(combined['bin_end'], utc=True)
    keys = ['deployment_id', 'bin_end']
    overlap = combined.duplicated(keys, keep=False)
    report = {'cross_file_overlapping_bins': 0}
    if overlap.any():
        affected = combined.loc[overlap]
        wanted = pd.MultiIndex.from_frame(affected[keys].drop_duplicates())
        pieces = []
        for name in sorted(affected['_source'].unique()):
            raw = load_raw(name)[REQUIRED].copy()
            times = pd.to_datetime(raw['time'], format='ISO8601', errors='coerce', utc=True)
            index = pd.MultiIndex.from_arrays([raw['deployment_id'], times.dt.ceil('5min')], names=keys)
            pieces.append(raw.loc[index.isin(wanted)])
        merged, stats = aggregate_observations(pd.concat(pieces, ignore_index=True))
        merged_index = pd.MultiIndex.from_frame(merged[keys])
        if len(merged_index) != len(wanted) or not merged_index.isin(wanted).all():
            raise ValueError('Could not resolve every overlapping monthly bin from raw samples')
        combined = pd.concat([combined.loc[~overlap, BIN_COLUMNS], merged], ignore_index=True)
        report = {'cross_file_overlapping_bins': len(wanted), 'boundary_reaggregation': stats}
    if combined.duplicated(keys).any():
        raise ValueError('Duplicate bins remained after boundary reaggregation')
    return combined[BIN_COLUMNS], report


def assign_splits(times, deployment, config):
    """All raw history and target bins must stay outside the 24h guard bands."""
    times = pd.DatetimeIndex(times)
    start = times - pd.Timedelta(minutes=30)
    target_end = times + pd.Timedelta(minutes=10)
    boundary1 = pd.Timestamp(config['train_end_utc'])
    boundary2 = pd.Timestamp(config['validation_end_utc'])
    end = pd.Timestamp(config['test_end_utc'])
    embargo = pd.Timedelta(hours=config['embargo_hours'])
    result = np.full(len(times), -1, dtype=np.int8)
    result[target_end < boundary1 - embargo] = 0
    result[(start >= boundary1 + embargo) & (target_end < boundary2 - embargo)] = 1
    test = (start >= boundary2 + embargo) & (target_end < end)
    result[test] = 3 if deployment in config['previously_reported_test_deployments'] else 2
    return result


def windows_for_deployment(bins, config):
    bins = bins.sort_values('bin_end').copy()
    times = pd.DatetimeIndex(pd.to_datetime(bins['bin_end'], utc=True))
    if times.has_duplicates:
        raise ValueError('Conflicting monthly bin boundaries; inspect source observations before combining')
    depth = pd.Series(bins['depth_cm'].to_numpy(dtype=float), index=times)
    # Reindex by actual time, not row position; gaps cannot become valid lags.
    history = np.column_stack([depth.reindex(times - pd.Timedelta(minutes=5 * lag)).to_numpy() for lag in range(6)])
    X = features_from_history(history)
    reference = pd.Series(bins['reference_cm'].to_numpy(dtype=float), index=times)
    target = reference.reindex(times + pd.Timedelta(minutes=10)).to_numpy()
    splits = assign_splits(times, str(bins['deployment_id'].iloc[0]), config)
    history_ok = np.isfinite(X).all(axis=1)
    target_ok = np.isfinite(target) & (target >= 0)
    valid = history_ok & target_ok & (splits >= 0)
    stats = {'candidate_decisions': len(times), 'missing_history': int((~history_ok).sum()),
             'missing_target_after_valid_history': int((history_ok & ~target_ok).sum()),
             'outside_split_after_valid_window': int((history_ok & target_ok & (splits < 0)).sum()),
             'retained_windows': int(valid.sum())}
    # Explicit ns avoids pandas 3's microsecond-resolution DatetimeIndex ambiguity.
    ns = times.as_unit('ns').asi8
    return {'X': X[valid], 'y': target[valid].astype(np.float32),
            'decision_ns': ns[valid], 'split': splits[valid]}, stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--aggregate-only', action='store_true', help='Cache verified months while remaining files download')
    args = parser.parse_args()
    config = read_protocol()
    protocol_hash = digest(PROTOCOL_PATH)
    aggregate_code_hash = hashlib.sha256(inspect.getsource(aggregate_observations).encode()).hexdigest()
    source = json.loads((OUTPUT / 'source_manifest.json').read_text(encoding='utf-8'))
    if source['protocol_sha256'] != protocol_hash:
        raise ValueError('Protocol changed after source manifest; review and lock a new run before proceeding')
    if not source['complete'] and not args.aggregate_only:
        raise ValueError('Full source archive not yet verified; use --aggregate-only for resumable preparation')
    cache = OUTPUT / 'bins'
    cache.mkdir(parents=True, exist_ok=True)
    reports, paths = [], []
    for record in source['files']:
        source_path = DATA / record['file']
        output = cache / (source_path.stem + '.csv.gz')
        sidecar = cache / (source_path.stem + '.json')
        cached = json.loads(sidecar.read_text(encoding='utf-8')) if sidecar.exists() else None
        if (cached and output.exists() and cached.get('aggregate_code_sha256') == aggregate_code_hash
                and cached['source_sha256'] == record['sha256']
                and cached['protocol_sha256'] == protocol_hash and digest(output) == cached['bins_sha256']):
            reports.append(cached)
            paths.append(output)
            continue
        if digest(source_path) != record['sha256']:
            raise ValueError(f'Source checksum changed: {source_path.name}')
        started = time.perf_counter()
        frame = pd.read_csv(source_path, usecols=REQUIRED, dtype={'deployment_id': 'str'}, low_memory=False)
        bins, stats = aggregate_observations(frame)
        temporary = output.with_name(output.name + '.tmp')
        bins.to_csv(temporary, index=False, compression={'method': 'gzip', 'mtime': 0})
        temporary.replace(output)
        report = {'source': record['file'], 'source_sha256': record['sha256'], 'protocol_sha256': protocol_hash,
                  'aggregate_code_sha256': aggregate_code_hash,
                  'bins_sha256': digest(output), 'seconds': round(time.perf_counter() - started, 3), **stats}
        save_json(sidecar, report)
        reports.append(report)
        paths.append(output)
        print(json.dumps(report), flush=True)
    save_json(OUTPUT / 'aggregation_manifest.json', {'protocol_sha256': protocol_hash, 'updated_at_utc': utc_now(),
                                                    'source_complete': source['complete'], 'files': reports})
    if args.aggregate_only:
        print(json.dumps({'aggregated_verified_files': len(paths), 'dataset_built': False}), flush=True)
        return

    frames = {r['source']: pd.read_csv(path, dtype={'deployment_id': 'str'}) for r, path in zip(reports, paths)}
    combined, boundary_report = combine_monthly_bins(frames, lambda name: pd.read_csv(
        DATA / name, usecols=REQUIRED, dtype={'deployment_id': 'str'}, low_memory=False))
    del frames
    arrays, vocab, stats, deployment_indexes = [], [], {}, []
    for deployment, group in combined.groupby('deployment_id', sort=True):
        chunk, report = windows_for_deployment(group, config)
        stats[str(deployment)] = report
        deployment_indexes.append(np.full(len(chunk['y']), len(vocab), dtype=np.int16))
        vocab.append(str(deployment))
        arrays.append(chunk)
    packed = {key: np.concatenate([array[key] for array in arrays]) for key in ('X', 'y', 'decision_ns', 'split')}
    packed['deployment_index'] = np.concatenate(deployment_indexes)
    packed['deployments'] = np.array(vocab)
    dataset = OUTPUT / 'windows.npz'
    temporary = dataset.with_suffix('.npz.tmp')
    with temporary.open('wb') as handle:
        np.savez_compressed(handle, **packed)
    temporary.replace(dataset)
    cohort = {}
    for code, name in enumerate(('train', 'validation', 'test', 'legacy_test')):
        mask = packed['split'] == code
        cohort[name] = {'windows': int(mask.sum()), 'positive_10cm': int((packed['y'][mask] >= 10).sum()),
                        'deployments': sorted(set(packed['deployments'][packed['deployment_index'][mask]].tolist()))}
    report = {'protocol_id': config['protocol_id'], 'protocol_sha256': protocol_hash,
              'dataset_sha256': digest(dataset), 'shape': list(packed['X'].shape),
              'source_manifest_sha256': digest(OUTPUT / 'source_manifest.json'),
              'features': config['features'], 'created_at_utc': utc_now(), 'cohorts': cohort,
              'monthly_boundary_audit': boundary_report,
              'prepare_code_sha256': digest(__file__),
              'exclusions_by_deployment': stats, 'complete': True}
    save_json(OUTPUT / 'dataset_manifest.json', report)
    print(json.dumps({'dataset_shape': report['shape'], 'cohorts': cohort}), flush=True)


if __name__ == '__main__':
    main()
