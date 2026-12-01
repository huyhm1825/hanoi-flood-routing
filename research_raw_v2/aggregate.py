"""Same duplicate/invalid rules as v1, with causal current-bin raw statistics."""
import numpy as np
import pandas as pd
from research.prepare import REQUIRED
from research_raw_v2.common import EXTRA

KEYS=['deployment_id','bin_end']
COLS=KEYS+['depth_cm','reference_cm','last_observation_at']+EXTRA

def aggregate(frame):
    f=frame[REQUIRED].copy()
    f['time']=pd.to_datetime(f.time,format='ISO8601',errors='coerce',utc=True)
    f=f[f.time.notna() & f.deployment_id.notna() & f.deployment_id.astype(str).str.strip().ne('')].copy()
    if f.empty:return pd.DataFrame(columns=COLS),{'rows':0,'bins':0,'conflicting_timestamps':0}
    for c in ('depth_raw_mm','depth_proc_mm'):
        f[c]=pd.to_numeric(f[c],errors='coerce').replace([np.inf,-np.inf],np.nan)
    key=['deployment_id','time']
    conflicts=f.groupby(key,sort=False)[['depth_raw_mm','depth_proc_mm']].nunique(dropna=False).gt(1).any(axis=1)
    f=f.drop_duplicates(key,keep='last').set_index(key)
    if conflicts.any():f.loc[conflicts[conflicts].index,['depth_raw_mm','depth_proc_mm']]=np.nan
    f=f.reset_index().sort_values(key,kind='stable')
    f['depth_cm']=f.depth_raw_mm.clip(lower=0)/10.
    f['reference_cm']=(f.depth_proc_mm/10.).where(f.depth_proc_mm>=0)
    f['bin_end']=f.time.dt.ceil('5min')
    g=f.groupby(KEYS,sort=True)
    last_all=g.tail(1).set_index(KEYS)
    out=g.agg(depth_cm=('depth_cm','median'))
    out['depth_cm']=out.depth_cm.where(last_all.depth_cm.notna())
    out['reference_cm']=last_all.reference_cm
    out['last_observation_at']=last_all.time
    valid=f[f.depth_cm.notna()].copy()
    vg=valid.groupby(KEYS,sort=True)
    first=vg.head(1).set_index(KEYS)
    valid['previous_depth']=vg.depth_cm.shift(1)
    valid['previous_time']=vg.time.shift(1)
    last=valid.groupby(KEYS,sort=True).tail(1).set_index(KEYS)
    summary=vg.agg(bin_valid_count=('depth_cm','size'),low=('depth_cm','min'),high=('depth_cm','max'))
    out['last_raw_cm']=last_all.depth_cm
    ends=pd.Series(out.index.get_level_values('bin_end'),index=out.index)
    out['last_raw_age_seconds']=(ends-last_all.time).dt.total_seconds()
    out['last_minus_median_cm']=out.last_raw_cm-out.depth_cm
    span=(last.time-first.time).dt.total_seconds()
    span=span.reindex(out.index)
    available=(summary.bin_valid_count.reindex(out.index)>=2)&(span>0)
    first_rate=((last.depth_cm-first.depth_cm)/(span/60.)).reindex(out.index)
    last_dt=(last.time-last.previous_time).dt.total_seconds()
    step_rate=((last.depth_cm-last.previous_depth)/(last_dt/60.)).reindex(out.index)
    out['first_to_last_rate_cm_per_min']=first_rate.where(available,0.)
    out['last_step_rate_cm_per_min']=step_rate.where(available,0.)
    out['bin_raw_range_cm']=(summary.high-summary.low).reindex(out.index)
    out['bin_valid_count']=summary.bin_valid_count.reindex(out.index).fillna(0)
    out['bin_span_seconds']=span.fillna(0.)
    out['bin_rate_available']=available.astype(float)
    # An invalid final raw record invalidates the input bin, exactly as in v1.
    out.loc[last_all.depth_cm.isna(),EXTRA]=np.nan
    return out.reset_index()[COLS],{'rows':len(f),'bins':len(out),'conflicting_timestamps':int(conflicts.sum())}

def combine(frames,load_raw):
    combined=pd.concat([f.assign(_source=n) for n,f in frames.items()],ignore_index=True)
    combined['bin_end']=pd.to_datetime(combined.bin_end,utc=True)
    overlap=combined.duplicated(KEYS,keep=False)
    report={'overlapping_bins':0}
    if overlap.any():
        affected=combined[overlap];wanted=pd.MultiIndex.from_frame(affected[KEYS].drop_duplicates())
        pieces=[]
        for name in sorted(affected._source.unique()):
            raw=load_raw(name)[REQUIRED].copy()
            times=pd.to_datetime(raw.time,format='ISO8601',errors='coerce',utc=True)
            keys=pd.MultiIndex.from_arrays([raw.deployment_id,times.dt.ceil('5min')],names=KEYS)
            pieces.append(raw[keys.isin(wanted)])
        rebuilt,stats=aggregate(pd.concat(pieces,ignore_index=True))
        actual=pd.MultiIndex.from_frame(rebuilt[KEYS])
        if len(actual)!=len(wanted) or not actual.isin(wanted).all():raise ValueError('Unresolved boundary bins')
        combined=pd.concat([combined.loc[~overlap,COLS],rebuilt],ignore_index=True)
        report={'overlapping_bins':len(wanted),'raw_reaggregation':stats}
    if combined.duplicated(KEYS).any():raise ValueError('Duplicate combined bins')
    return combined[COLS],report
