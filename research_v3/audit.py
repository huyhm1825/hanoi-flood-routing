"""Independent raw examples, complete feature parity and paired error intervals."""
import argparse
import numpy as np
import pandas as pd
from research.prepare import aggregate_observations, features_from_history, REQUIRED
from research_v3.common import HERE, OUT, DATA, SPLITS, read, digest, save_json, utc_now, load_data, verify_protected


def raw_audit(data):
    difference=0.
    for start in range(0,len(data['X']),100000):
        X=data['X'][start:start+100000]
        difference=max(difference,float(np.max(np.abs(features_from_history(X[:,:6])-X))))
    if difference!=0:raise ValueError('Stored features do not reproduce exactly')
    case_specs=[('aug-2023','future_aqua_wildcat','2023-08-25T00:10:00Z'),
                ('jul-2023','jolly_tender_squid','2023-07-19T13:50:00Z')]
    checks=[]
    for month,dep,when in case_specs:
        requested=pd.Timestamp(when);deployment=np.flatnonzero(data['deployments']==dep).item()
        nearby=np.flatnonzero((data['deployment_index']==deployment)&(np.abs(data['decision_ns']-requested.value)<=60*60*10**9))
        if not len(nearby):raise ValueError('No valid v3 window within one hour of diagnostic case')
        # Missing paired targets may exclude an old case. Select nearest time,
        # tie earlier, without inspecting errors; explicitly record the change.
        idx=int(min(nearby,key=lambda i:(abs(int(data['decision_ns'][i])-requested.value),int(data['decision_ns'][i]))))
        at=pd.Timestamp(data['decision_ns'][idx],tz='UTC')
        path=next(DATA.glob(f'*{month}.csv'))
        pieces=[]
        for chunk in pd.read_csv(path,usecols=REQUIRED,chunksize=200000):
            chosen=chunk.loc[chunk['deployment_id']==dep].copy()
            times=pd.to_datetime(chosen['time'],format='ISO8601',errors='coerce',utc=True)
            chosen=chosen.loc[(times>min(at,requested)-pd.Timedelta(minutes=30))&(times<=max(at,requested)+pd.Timedelta(minutes=30))]
            if len(chosen):pieces.append(chosen)
        raw=pd.concat(pieces,ignore_index=True)
        bins,_=aggregate_observations(raw);bins=bins.set_index('bin_end')
        history=np.asarray([bins.loc[at-pd.Timedelta(minutes=5*lag),'depth_cm'] for lag in range(6)],dtype=np.float32)
        targets=np.asarray([bins.loc[at+pd.Timedelta(minutes=h),'reference_cm'] for h in (15,30)],dtype=np.float32)
        if not np.array_equal(history,data['X'][idx,:6]) or not np.array_equal(targets,data['y'][idx]):
            raise ValueError(f'Raw reconstruction differs for {dep} {when}')
        raw.to_csv(OUT/f'raw_audit_{dep}.csv',index=False)
        original=bins['reference_cm'].reindex([requested+pd.Timedelta(minutes=h) for h in (15,30)]).to_numpy(float)
        checks.append({'row_index':idx,'deployment':dep,'decision_at_utc':at.isoformat(),'source':path.name,
                       'original_v2_case_at_utc':when,'original_case_retained':bool(at==requested),
                       'original_case_15_30_targets':[float(v) if np.isfinite(v) else None for v in original],
                       'case_selection':'nearest retained timestamp within 60 minutes, tie earlier; no selection by error',
                       'history_cm':history.tolist(),'future_15_30_cm':targets.tolist(),'source_rows':len(raw),
                       'target_last_observation_at':[str(bins.loc[at+pd.Timedelta(minutes=h),'last_observation_at']) for h in (15,30)],
                       'history_and_both_targets_match':True})
    report={'complete':True,'at_utc':utc_now(),'dataset_sha256':digest(OUT/'windows.npz'),
            'all_features_max_abs_difference':difference,'audited_rows':len(data['X']),'raw_checks':checks,
            'scope':'Raw reconstruction verifies the pipeline, not physical validity of processed silver labels.',
            'protected_files_verified':verify_protected()}
    save_json(OUT/'dataset_audit.json',report)
    print({'dataset_audit_complete':True,'feature_max_abs_difference':difference,'raw_checks':checks},flush=True)


def paired_intervals(y,pred,baseline,deployment,times,seed,repetitions=1000):
    # Cluster indices are determined from identifiers and time only.
    keys=np.rec.fromarrays([deployment,np.asarray(times)//(86400*10**9)],names='dep,day')
    _,inverse=np.unique(keys,return_inverse=True)
    count=int(inverse.max())+1
    wet=np.asarray(y)>=10
    delta=np.abs(pred-y)-np.abs(baseline-y)
    dry_count=np.bincount(inverse,weights=~wet,minlength=count)
    wet_count=np.bincount(inverse,weights=wet,minlength=count)
    dry_diff=np.bincount(inverse,weights=delta*(~wet),minlength=count)
    wet_diff=np.bincount(inverse,weights=delta*wet,minlength=count)
    rng=np.random.default_rng(seed);samples=[]
    for _ in range(repetitions):
        chosen=rng.integers(0,count,size=count)
        nd,nw=dry_count[chosen].sum(),wet_count[chosen].sum()
        if nd and nw:
            dry=dry_diff[chosen].sum()/nd;w=wet_diff[chosen].sum()/nw
            samples.append([(dry+w)/2,dry,w])
    sample=np.asarray(samples)
    if not len(sample):raise ValueError('No bootstrap samples with both classes')
    point=[(delta[~wet].mean()+delta[wet].mean())/2,delta[~wet].mean(),delta[wet].mean()]
    return {name:{'model_minus_persistence_cm':float(point[j]),'ci95_percentile_cm':np.quantile(sample[:,j],[.025,.975]).tolist(),
                  'fraction_bootstrap_lower_error':float((sample[:,j]<0).mean())} for j,name in enumerate(('balanced','dry','wet'))} | {
                      'clusters':count,'valid_repetitions':len(sample),'requested_repetitions':repetitions}


def model_audit(data):
    complete=read(OUT/'training_completion.json')
    for name,expected in complete['tables_sha256'].items():
        if digest(OUT/name)!=expected:raise ValueError('Training table changed')
    config=read(HERE/'experiments.json');rows=[];intervals=[];cases=read(OUT/'dataset_audit.json')['raw_checks']
    for j,h in enumerate((15,30)):
        base=OUT/'models'/f'h{h}';selection=read(base/'selection_lock.json')
        evaluation=read(base/'evaluation_manifest.json')
        for name,expected in evaluation['artifacts'].items():
            if digest(OUT/name)!=expected:raise ValueError(f'Evaluation artifact changed: {name}')
        for code in (1,2,3):
            name=SPLITS[code];idx=np.flatnonzero(data['split']==code)
            with np.load(base/selection['best_regression']/f'{name}_predictions.npz') as saved:
                if not np.array_equal(saved['row_index'],idx):raise ValueError('Bootstrap rows mismatch')
                pred=saved['prediction']
            intervals.append({'horizon_minutes':h,'cohort':name,'selected':selection['best_regression'],
                              **paired_intervals(data['y'][idx,j].astype(float),pred.astype(float),data['X'][idx,0].astype(float),
                                  data['deployment_index'][idx],data['decision_ns'][idx],config['seed']+h+code,config['bootstrap']['repetitions'])})
        for family,candidate in selection['family_winners'].items():
            with np.load(base/candidate/'test_seen_exploratory_predictions.npz') as saved:
                for case in cases:
                    i=case['row_index'];pos=np.searchsorted(saved['row_index'],i)
                    if saved['row_index'][pos]!=i:raise ValueError('Diagnostic case absent')
                    rows.append({'deployment':case['deployment'],'decision_at_utc':case['decision_at_utc'],'horizon_minutes':h,
                                 'family':family,'candidate':candidate,'raw_current_cm':float(data['X'][i,0]),
                                 'silver_target_cm':float(data['y'][i,j]),'prediction_cm':float(saved['prediction'][pos])})
    pd.DataFrame(rows).to_csv(OUT/'diagnostic_cases.csv',index=False)
    save_json(OUT/'paired_error_intervals.json',{'at_utc':utc_now(),'intervals':intervals,
              'limitations':'Deployment/day cluster percentile intervals on previously seen data. Not independent confirmation, not physical-label verification or evidence of Hanoi accuracy.',
              'protected_files_verified':verify_protected()})
    print({'model_audit_complete':True,'intervals':intervals},flush=True)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--phase',choices=['data','models','all'],default='all')
    args=parser.parse_args();data=load_data()
    if args.phase in ('data','all'):raw_audit(data)
    if args.phase in ('models','all'):model_audit(data)


if __name__=='__main__':main()
