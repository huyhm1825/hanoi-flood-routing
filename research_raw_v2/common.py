from pathlib import Path
import numpy as np
from research_pluvial.common import (ROOT, OUT as V1, HORIZONS, SPLITS, STEP_NS, read,
    digest, save_json, utc_now, immutable_json, atomic_npz, verify_frozen,
    load_data as load_previous)

HERE = Path(__file__).parent
OUT = ROOT / 'research_revision/output/pluvial_raw_features_v2'
EXTRA = ['last_raw_cm', 'last_raw_age_seconds', 'last_minus_median_cm',
    'first_to_last_rate_cm_per_min', 'last_step_rate_cm_per_min',
    'bin_raw_range_cm', 'bin_valid_count', 'bin_span_seconds', 'bin_rate_available']
FEATURE_SETS = {'base17': list(range(17)), 'last_age19': list(range(19)),
    'dynamic24': list(range(17)) + [17,18,20,21,23,24,25], 'full26': list(range(26))}

def verify_all_previous():
    report = verify_frozen()
    files = read(V1 / 'frozen_artifacts.json')['files']
    changed = [p for p,h in files.items() if not Path(p).is_file() or digest(p)!=h]
    if changed: raise ValueError(f'Frozen pluvialv1 changed: {changed}')
    return {**report,'pluvial_v1':len(files)}

def filter_events(events, eligibility):
    rows = events['decision_rows'].copy()
    valid = rows >= 0
    rows[valid & ~np.asarray(eligibility,dtype=bool)[np.maximum(rows,0)]] = -1
    keep = (rows[:,:2]>=0).any(axis=1)
    result = {k: v[keep] for k,v in events.items() if k!='decision_rows'}
    result['decision_rows'] = rows[keep]
    return result

def load_data():
    manifest=read(OUT/'dataset_manifest.json');lock=read(OUT/'dataset_lock.json')
    if not manifest['complete'] or digest(OUT/'dataset_lock.json')!=manifest['lock_sha256']:
        raise ValueError('Incomplete raw feature dataset')
    if digest(HERE/'protocol.json')!=lock['protocol_sha256']:
        raise ValueError('Protocol changed')
    for p,h in lock['code_sha256'].items():
        if digest(p)!=h:raise ValueError(f'Dataset code changed: {p}')
    if digest(OUT/'extra_features.npz')!=manifest['extra_features_sha256']:
        raise ValueError('New feature artifact changed')
    data,events=load_previous()
    with np.load(OUT/'extra_features.npz',allow_pickle=False) as z:
        extra=z['extra'];row=z['row_index']
    if extra.shape!=(len(data['X']),len(EXTRA)) or not np.array_equal(row,np.arange(len(row))):
        raise ValueError('New features not aligned to old rows')
    if not np.isfinite(extra).all():raise ValueError('Nonfinite features')
    data['X']=np.column_stack([data['X'],extra]).astype(np.float32)
    data['strict_last_dry']=extra[:,0]<10
    data['strict_fresh60']=data['strict_last_dry'] & (extra[:,1]<=60)
    event_scopes={'original':events,'strict_last_dry':filter_events(events,data['strict_last_dry']),
                  'strict_fresh60':filter_events(events,data['strict_fresh60'])}
    return data,event_scopes
