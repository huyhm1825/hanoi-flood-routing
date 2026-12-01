import numpy as np
import pandas as pd
from research.common import DATA,OUTPUT as ORIGINAL
from research.prepare import REQUIRED
from research_raw_v2 import aggregate as agg
from research_raw_v2.common import *

def main():
    protected=verify_all_previous();data,events=load_previous()
    OUT.mkdir(parents=True,exist_ok=True);cache=OUT/'bins';cache.mkdir(exist_ok=True)
    source=read(ORIGINAL/'source_manifest.json')
    code=[Path(__file__),HERE/'aggregate.py',HERE/'common.py']
    lock={'protocol_sha256':digest(HERE/'protocol.json'),
        'code_sha256':{str(p.resolve()):digest(p) for p in code},
        'previous_windows_sha256':digest(V1/'windows.npz'),'previous_onsets_sha256':digest(V1/'onsets.npz'),
        'source_manifest_sha256':digest(ORIGINAL/'source_manifest.json'),'deployments':data['deployments'].tolist(),
        'numpy':np.__version__,'pandas':pd.__version__}
    immutable_json(OUT/'dataset_lock.json',lock)
    if (OUT/'dataset_manifest.json').exists():load_data();print('Reused verified new features',flush=True);return
    names=set(data['deployments']);frames={};cache_reports={}
    def read_raw(filename):
        raw=pd.read_csv(DATA/filename,usecols=REQUIRED,dtype={'deployment_id':'str'},low_memory=False)
        return raw[raw.deployment_id.isin(names)]
    for i,item in enumerate(source['files']):
        filename=item['file'];raw_path=DATA/filename
        if digest(raw_path)!=item['sha256']:raise ValueError(f'Raw source changed: {filename}')
        path=cache/(raw_path.stem+'.csv.gz');side=path.with_suffix('.json')
        if side.exists():
            meta=read(side)
            if meta['raw_sha256']!=item['sha256'] or meta['lock_sha256']!=digest(OUT/'dataset_lock.json') or meta['cache_sha256']!=digest(path):
                raise ValueError('Cached bin context changed')
            frame=pd.read_csv(path,dtype={'deployment_id':'str'})
        else:
            frame,stats=agg.aggregate(read_raw(filename))
            temp=path.with_name(path.name+'.tmp');frame.to_csv(temp,index=False,compression='gzip');temp.replace(path)
            meta={'raw_sha256':item['sha256'],'lock_sha256':digest(OUT/'dataset_lock.json'),
                  'cache_sha256':digest(path),'stats':stats}
            save_json(side,meta)
        frames[filename]=frame;cache_reports[filename]=meta
        print({'raw_months_complete':i+1,'of':len(source['files']),'bins':len(frame)},flush=True)
    combined,boundary=agg.combine(frames,read_raw);del frames
    combined['bin_end']=pd.to_datetime(combined.bin_end,utc=True)
    keys=pd.MultiIndex.from_arrays([data['deployments'][data['deployment_index']],pd.to_datetime(data['decision_ns'],utc=True)],names=agg.KEYS)
    aligned=combined.set_index(agg.KEYS).reindex(keys)
    if not np.array_equal(aligned.depth_cm.to_numpy(np.float32),data['X'][:,0]):
        raise ValueError('Recomputed median does not match frozen cohort')
    extra=aligned[EXTRA].to_numpy(np.float32)
    if not np.isfinite(extra).all():raise ValueError('Missing extra features: cannot silently drop previous rows')
    if ((extra[:,1]<0)|(extra[:,1]>=300)).any():raise ValueError('Noncausal or wrong-bin sample age')
    if (extra[:,6]<1).any():raise ValueError('Expected at least one valid current raw record')
    atomic_npz(OUT/'extra_features.npz',extra=extra,row_index=np.arange(len(extra)),feature_names=np.asarray(EXTRA))
    cohorts={}
    last_dry=extra[:,0]<10;fresh=last_dry&(extra[:,1]<=60)
    scopes={'original':events,'strict_last_dry':filter_events(events,last_dry),'strict_fresh60':filter_events(events,fresh)}
    for code,name in enumerate(SPLITS):
        mask=data['split']==code
        cohorts[name]={'same_previous_rows':int(mask.sum()),'strict_last_dry_rows':int((mask&last_dry).sum()),
            'strict_fresh60_rows':int((mask&fresh).sum()),'latest_already_wet_rows':int((mask&~last_dry).sum()),
            'strict_positive_risk':{str(h):int(data['risk'][mask&last_dry,j].sum()) for j,h in enumerate(HORIZONS)},
            'onsets':{scope:int((event['split']==code).sum()) for scope,event in scopes.items()}}
    manifest={'complete':True,'at_utc':utc_now(),'shape':list(extra.shape),'rows_removed':0,
        'lock_sha256':digest(OUT/'dataset_lock.json'),'extra_features_sha256':digest(OUT/'extra_features.npz'),
        'cohorts':cohorts,'monthly_boundary':boundary,'cache_reports':cache_reports,
        'recomputed_median_matches_previous':True,'protected':protected}
    save_json(OUT/'dataset_manifest.json',manifest)
    print({'complete':True,'shape':extra.shape,'cohorts':cohorts,'boundary':boundary},flush=True)

if __name__=='__main__':main()
