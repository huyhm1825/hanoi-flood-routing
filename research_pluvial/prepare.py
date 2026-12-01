"""Discrete within-horizon risk; all future bins covered and no interpolation."""
import numpy as np
import pandas as pd
from research import prepare as old
from research_v3 import prepare as v3
from research_pluvial.common import *

def build(bins, cfg):
    bins = bins.sort_values('bin_end')
    times = pd.DatetimeIndex(pd.to_datetime(bins.bin_end, utc=True))
    if bins.deployment_id.nunique() != 1 or times.has_duplicates or times.isna().any():
        raise ValueError('One deployment with distinct valid timestamps required')
    if not (times == times.ceil('5min')).all(): raise ValueError('Expected5-minute grid')
    raw = pd.Series(bins.depth_cm.to_numpy(float), index=times)
    ref = pd.Series(bins.reference_cm.to_numpy(float), index=times)
    history = np.column_stack([raw.reindex(times-pd.Timedelta(minutes=5*k)).to_numpy() for k in range(6)])
    X = old.features_from_history(history)
    future = np.column_stack([ref.reindex(times+pd.Timedelta(minutes=5*k)).to_numpy() for k in range(1,7)])
    split = v3.assign_splits(times, str(bins.deployment_id.iloc[0]), cfg)
    hist_ok = np.isfinite(X).all(axis=1) & (history >= 0).all(axis=1)
    raw_dry = hist_ok & (X[:,0] < 10) & (split >= 0)
    label_ok = np.isfinite(future) & (future >= 0)
    keep = raw_dry & label_ok.all(axis=1)
    risk = np.column_stack([(future[:,:h//5] >= 10).any(axis=1) for h in HORIZONS]).astype(np.uint8)
    data = {'X': X[keep], 'risk': risk[keep], 'future_reference': future[keep].astype(np.float32),
            'reference_now': ref.to_numpy()[keep].astype(np.float32),
            'decision_ns': times.as_unit('ns').asi8[keep], 'split': split[keep]}
    report = {}
    for code,name in enumerate(SPLITS):
        eligible = raw_dry & (split == code)
        mask = data['split'] == code
        report[name] = {'before_future_coverage_filter': int(eligible.sum()), 'retained': int(mask.sum()),
            'risk_positive': {str(h): int(data['risk'][mask,j].sum()) for j,h in enumerate(HORIZONS)},
            'individually_covered': {str(h): int((eligible & label_ok[:,:h//5].all(axis=1)).sum()) for h in HORIZONS},
            'offline_reference_now_already_wet': int((data['reference_now'][mask]>=10).sum()),
            'offline_reference_now_missing': int((~np.isfinite(data['reference_now'][mask])).sum())}
    # Known threshold crossing: immediately previous5-minute reference is valid/dry.
    ns = times.as_unit('ns').asi8
    r = ref.to_numpy()
    prior_dry = np.r_[False, np.isfinite(r[:-1]) & (r[:-1]>=0) & (r[:-1]<10) & (np.diff(ns)==STEP_NS)]
    onset_ns = ns[(r>=10) & np.isfinite(r) & prior_dry]
    rows = np.full((len(onset_ns),6), -1, dtype=np.int64)
    for k in range(1,7):
        desired = onset_ns - k*STEP_NS
        if not len(data['decision_ns']): break
        ix = np.searchsorted(data['decision_ns'], desired)
        in_range = ix < len(data['decision_ns'])
        safe = np.minimum(ix,len(data['decision_ns'])-1)
        valid = in_range & (data['decision_ns'][safe] == desired)
        # Offline scoring only: all reference bins from decision up to onset dry;
        # prevents credit for an alert about an earlier wet excursion.
        for back in range(1,k+1):
            preceding = ref.reindex(pd.to_datetime(onset_ns-back*STEP_NS,utc=True)).to_numpy()
            valid &= np.isfinite(preceding) & (preceding>=0) & (preceding<10)
        rows[valid,k-1] = ix[valid]
    # Comparable10/15/30 onset cohort requires an eligible decision within10min.
    shared = (rows[:,:2] >= 0).any(axis=1)
    rows, onset_ns = rows[shared], onset_ns[shared]
    event_split = np.full(len(rows), -1, dtype=np.int8)
    for i,row in enumerate(rows):
        codes = np.unique(data['split'][row[row>=0]])
        if len(codes) != 1: raise ValueError('An onset crosses split boundaries')
        event_split[i] = codes[0]
    return data, {'decision_rows': rows, 'onset_ns': onset_ns, 'split': event_split}, report

def main():
    protected = verify_frozen()
    OUT.mkdir(parents=True,exist_ok=True)
    cfg = read(HERE/'protocol.json')
    meta_path = PREVIOUS/'deployment_metadata.csv'
    meta = pd.read_csv(meta_path,dtype='str',keep_default_na=False)
    pluvial, ambiguous = [], []
    for name,g in meta.groupby('deployment_id'):
        types = {x.strip() for x in g.deploy_type if x.strip()}
        if types == {'pluvial'}: pluvial.append(str(name))
        elif len(types)!=1: ambiguous.append(str(name))
    frames, hashes = v3.verified_frames()
    code = [Path(__file__),HERE/'common.py',Path(v3.__file__),Path(old.__file__)]
    lock = {'protocol_sha256':digest(HERE/'protocol.json'),'metadata_sha256':digest(meta_path),
            'source_hashes':hashes,'pluvial_deployments':pluvial,'ambiguous_metadata_excluded':ambiguous,
            'code_sha256':{str(p.resolve()):digest(p) for p in code}}
    immutable_json(OUT/'dataset_lock.json',lock)
    if (OUT/'dataset_manifest.json').exists():
        load_data(); print('Reused verified complete dataset',flush=True); return
    combined,boundary = old.combine_monthly_bins(frames,lambda name:pd.read_csv(v3.DATA/name,usecols=old.REQUIRED,dtype={'deployment_id':'str'},low_memory=False))
    del frames
    pieces, events, names, indices, eindices, reports = [], [], [], [], [], {}
    offset=0
    for name,g in combined.groupby('deployment_id',sort=True):
        if str(name) not in pluvial: continue
        data,event,report=build(g,cfg)
        rows=event['decision_rows']; event['decision_rows']=np.where(rows>=0,rows+offset,-1)
        indices.append(np.full(len(data['X']),len(names),dtype=np.int16))
        eindices.append(np.full(len(event['onset_ns']),len(names),dtype=np.int16))
        pieces.append(data);events.append(event);names.append(str(name));reports[str(name)]=report
        offset+=len(data['X'])
    del combined
    data={k:np.concatenate([p[k] for p in pieces]) for k in pieces[0]}
    data.update(deployment_index=np.concatenate(indices),deployments=np.asarray(names),horizons_minutes=np.asarray(HORIZONS,dtype=np.int16))
    event={k:np.concatenate([e[k] for e in events]) for k in events[0]}
    event['deployment_index']=np.concatenate(eindices)
    atomic_npz(OUT/'windows.npz',**data);atomic_npz(OUT/'onsets.npz',**event)
    cohorts={}
    for code,name in enumerate(SPLITS):
        mask=data['split']==code
        cohorts[name]={'windows':int(mask.sum()),'positive_risk':{str(h):int(data['risk'][mask,j].sum()) for j,h in enumerate(HORIZONS)},
            'shared_eligible_onsets':int((event['split']==code).sum()),
            'offline_current_reference_wet':int((data['reference_now'][mask]>=10).sum()),
            'offline_current_reference_missing':int((~np.isfinite(data['reference_now'][mask])).sum())}
    save_json(OUT/'dataset_manifest.json',{'complete':True,'at_utc':utc_now(),'shape':list(data['X'].shape),
        'lock_sha256':digest(OUT/'dataset_lock.json'),'artifacts':{f:digest(OUT/f) for f in ('windows.npz','onsets.npz')},
        'cohorts':cohorts,'deployment_reports':reports,'monthly_boundary':boundary,'protected':protected})
    print({'shape':data['X'].shape,'pluvial_deployments':len(names),'cohorts':cohorts},flush=True)

if __name__=='__main__': main()
