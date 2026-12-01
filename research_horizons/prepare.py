"""Common eligible decisions plus the same observed onsets for all four horizons."""
from pathlib import Path
import numpy as np
import pandas as pd
from research import prepare as original
from research_v3 import prepare as v3
from research_horizons.common import *

def shared_onsets(bins, chunk, horizons=HORIZONS):
    """A known onset needs a valid dry immediately preceding processed bin.

    Every horizon must have an exact decision row and the same split. Gaps
    are never interpolated. Return local row indices targeting the same onset.
    """
    bins = bins.sort_values('bin_end')
    times = pd.DatetimeIndex(pd.to_datetime(bins['bin_end'], utc=True)).as_unit('ns').asi8
    ref = bins['reference_cm'].to_numpy(float)
    if len(times) > 1 and (np.diff(times) <= 0).any():
        raise ValueError('Duplicate or unordered bins')
    previous_dry = np.r_[False, np.isfinite(ref[:-1]) & (ref[:-1] >= 0) & (ref[:-1] < 10)
                        & (np.diff(times) == STEP_NS)]
    onset_times = times[np.isfinite(ref) & (ref >= 10) & previous_dry]
    decisions = chunk['decision_ns']
    if len(decisions) == 0:
        return np.empty((0, len(horizons)), dtype=np.int64), {'known_onsets': len(onset_times), 'shared_onsets': 0}
    desired = onset_times[:, None] - np.asarray(horizons)[None, :] * 60_000_000_000
    rows = np.searchsorted(decisions, desired)
    in_range = rows < len(decisions)
    safe = np.minimum(rows, len(decisions) - 1)
    eligible = (in_range & (decisions[safe] == desired)).all(axis=1)
    splits = chunk['split'][safe]
    eligible &= (splits == splits[:, :1]).all(axis=1)
    rows = rows[eligible]
    if len(rows):
        labels = chunk['y'][rows, np.arange(len(horizons))]
        if not (np.all(labels >= 10) and np.all(labels == labels[:, :1])):
            raise ValueError('Shared onset labels do not refer to the same target')
    return rows, {'known_onsets': len(onset_times), 'shared_onsets': len(rows)}

def main():
    config = read(HERE / 'protocol.json')
    protected = verify_previous()
    OUT.mkdir(parents=True, exist_ok=True)
    code = [Path(__file__), HERE / 'common.py', Path(v3.__file__), Path(original.__file__)]
    frames, sources = v3.verified_frames()
    lock = {'protocol_sha256': digest(HERE / 'protocol.json'), 'source_hashes': sources,
            'code_sha256': {str(p.resolve()): digest(p) for p in code},
            'numpy': np.__version__, 'pandas': pd.__version__}
    immutable_json(OUT / 'dataset_lock.json', lock)
    if (OUT / 'dataset_manifest.json').exists():
        load_data()
        print('Reused verified complete common-horizon dataset', flush=True)
        return
    combined, boundary = original.combine_monthly_bins(frames, lambda name: pd.read_csv(
        v3.DATA / name, usecols=original.REQUIRED, dtype={'deployment_id': 'str'}, low_memory=False))
    del frames
    arrays, indices, names, onset_arrays, reports = [], [], [], [], {}
    offset = 0
    for deployment, group in combined.groupby('deployment_id', sort=True):
        chunk, coverage = v3.windows_for_deployment(group, config)
        rows, onset_report = shared_onsets(group, chunk)
        reports[str(deployment)] = {'coverage': coverage, 'onsets': onset_report}
        onset_arrays.append(rows + offset)
        indices.append(np.full(len(chunk['y']), len(names), dtype=np.int16))
        names.append(str(deployment))
        arrays.append(chunk)
        offset += len(chunk['y'])
    del combined
    data = {k: np.concatenate([a[k] for a in arrays]) for k in ('X', 'y', 'decision_ns', 'split')}
    data.update(deployment_index=np.concatenate(indices), deployments=np.asarray(names),
                horizons_minutes=np.asarray(HORIZONS, dtype=np.int16))
    onset_rows = np.concatenate(onset_arrays)
    atomic_npz(OUT / 'windows.npz', **data)
    atomic_npz(OUT / 'onsets.npz', decision_rows=onset_rows,
               split=data['split'][onset_rows[:, 0]],
               deployment_index=data['deployment_index'][onset_rows[:, 0]],
               onset_ns=data['decision_ns'][onset_rows[:, 0]] + HORIZONS[0] * 60_000_000_000)
    cohorts = {}
    for code, name in enumerate(SPLITS):
        mask = data['split'] == code
        onset_mask = data['split'][onset_rows[:, 0]] == code
        rows = onset_rows[onset_mask]
        cohorts[name] = {'windows': int(mask.sum()),
            'wet_10cm': {str(h): int((data['y'][mask, j] >= 10).sum()) for j, h in enumerate(HORIZONS)},
            'shared_onsets': len(rows),
            'shared_onsets_raw_dry_all_horizons': int((data['X'][rows, 0] < 10).all(axis=1).sum()),
            'individually_eligible': {str(h): sum(r['coverage']['coverage'][name]['individually_eligible'][str(h)] for r in reports.values()) for h in HORIZONS}}
    manifest = {'complete': True, 'at_utc': utc_now(), 'shape': list(data['X'].shape),
                'lock_sha256': digest(OUT / 'dataset_lock.json'),
                'artifacts': {f: digest(OUT / f) for f in ('windows.npz', 'onsets.npz')},
                'cohorts': cohorts, 'boundary': boundary, 'deployment_reports': reports, 'protected': protected}
    save_json(OUT / 'dataset_manifest.json', manifest)
    print({'shape': manifest['shape'], 'cohorts': cohorts}, flush=True)

if __name__ == '__main__':
    main()
