"""Fixed-recipe feature ablation, matched train rows; strict prewarning selection."""
import time,platform,shutil
import joblib
import numpy as np
import pandas as pd
import xgboost
from xgboost import XGBClassifier
from research_pluvial.evaluation import score,sweep
from research_pluvial.train import choose
from research_raw_v2.common import *

def dump(model,path):
    temp=path.with_name(path.name+'.tmp');joblib.dump(model,temp,compress=3);temp.replace(path)

def main():
    protected=verify_all_previous();data,scopes=load_data();cfg=read(HERE/'experiments.json')
    files=list(HERE.glob('*.py'))+[HERE/'protocol.json',HERE/'experiments.json',Path(score.__code__.co_filename)]
    context={'dataset_lock_sha256':digest(OUT/'dataset_lock.json'),'extra_sha256':digest(OUT/'extra_features.npz'),
        'previous_dataset_sha256':digest(V1/'windows.npz'),'code_sha256':{str(p.resolve()):digest(p) for p in sorted(files)},
        'versions':{'python':platform.python_version(),'numpy':np.__version__,'xgboost':xgboost.__version__}}
    immutable_json(OUT/'run_lock.json',context)
    tr=np.flatnonzero(data['split']==0)
    valid=np.flatnonzero((data['split']==1)&data['strict_last_dry'])
    chosen10=None;val_rows=[]
    # All three selections are locked before generating test metrics.
    for j,h in enumerate(HORIZONS):
        root=OUT/'models'/f'h{h}';root.mkdir(parents=True,exist_ok=True)
        candidates=list(FEATURE_SETS) if h==10 else list(dict.fromkeys(['base17',chosen10]))
        reports=[]
        old_selection=read(V1/'models'/f'h{h}'/'selection_lock.json')
        old_folder=V1/'models'/f'h{h}'/old_selection['selected_model']
        prior_report=read(old_folder/'validation.json')
        # Verify recipe is the same across feature sets; only columns change.
        params=prior_report['params']
        ratio=float((data['risk'][tr,j]==0).sum()/data['risk'][tr,j].sum())
        if params['max_depth']!=5 or params['n_estimators']!=250 or not np.isclose(params['scale_pos_weight'],np.sqrt(ratio)):
            raise ValueError('Frozen base model has different recipe/labels')
        for name in candidates:
            if (OUT/'STOP_TRAIN').exists():raise SystemExit('Stopped between complete models')
            folder=root/name;folder.mkdir(exist_ok=True);report_path=folder/'validation.json'
            if report_path.exists():
                report=read(report_path)
                if report['context']!=context:raise ValueError('Validation context changed')
                for f,sha in report['artifacts'].items():
                    if digest(folder/f)!=sha:raise ValueError('Validation artifact changed')
            else:
                columns=FEATURE_SETS[name];start=time.perf_counter()
                if name=='base17':
                    # Same frozen train rows/labels, exact same fitted17-feature model.
                    # Only its threshold is reselected on the same strict validation
                    # population used for the augmented models.
                    model=joblib.load(old_folder/'model.joblib')
                    shutil.copy2(old_folder/'model.joblib',folder/'model.joblib')
                else:
                    print({'fit_horizon':h,'features':name,'rows':len(tr),'columns':len(columns)},flush=True)
                    model=XGBClassifier(**params)
                    model.fit(data['X'][tr][:,columns],data['risk'][tr,j])
                    dump(model,folder/'model.joblib')
                fit_seconds=time.perf_counter()-start
                prob=model.predict_proba(data['X'][valid][:,columns])[:,1]
                selected,grid=sweep(data,scopes['strict_last_dry'],valid,prob,h,cfg['threshold_grid'],cfg['gate'])
                atomic_npz(folder/'validation_scores.npz',row_index=valid,score=prob)
                report={'id':name,'context':context,'feature_indices':columns,'params':params,
                    'base_source_sha256':digest(old_folder/'model.joblib') if name=='base17' else None,
                    'fit_seconds':fit_seconds,'selected':selected,'threshold_sweep':grid,
                    'artifacts':{f:digest(folder/f) for f in ('model.joblib','validation_scores.npz')}}
                save_json(report_path,report);del model
            reports.append(report);val_rows.append({'horizon_minutes':h,'feature_set':name,**report['selected']})
        if h==10:
            selected=choose(reports);chosen10=selected['id']
        else:selected=next(r for r in reports if r['id']==chosen10)
        immutable_json(root/'selection_lock.json',{'context':context,'horizon_minutes':h,
            'selected_feature_set':selected['id'],'threshold':selected['selected']['threshold'],
            'validation_gate_passed':selected['selected']['passes_gate'],'validation_metrics':selected['selected'],
            'h10_feature_set_reused':h!=10,'test_used_for_selection':False,
            'validation_report_sha256':{r['id']:digest(root/r['id']/'validation.json') for r in reports}})
        print({'selected':h,'feature_set':selected['id'],'threshold':selected['selected']['threshold'],
               'precision':selected['selected']['precision'],'detected_onsets':selected['selected']['detected_onsets'],
               'gate':selected['selected']['passes_gate']},flush=True)
    pd.DataFrame(val_rows).to_csv(OUT/'validation_candidates.csv',index=False)
    rows=[]
    for j,h in enumerate(HORIZONS):
        root=OUT/'models'/f'h{h}';selection=read(root/'selection_lock.json')
        policies={}
        for folder in sorted(root.iterdir()):
            if not folder.is_dir() or not (folder/'validation.json').exists():continue
            report=read(folder/'validation.json');model=joblib.load(folder/'model.joblib')
            prob=model.predict_proba(data['X'][:,report['feature_indices']])[:,1]
            atomic_npz(folder/'scores.npz',score=prob)
            policies[folder.name]=prob>=report['selected']['threshold']
            if folder.name=='base17':
                old_select=read(V1/'models'/f'h{h}'/'selection_lock.json')
                policies['base17_original_threshold']=prob>=old_select['threshold']
                old_folder=V1/'models'/f'h{h}'/old_select['selected_model']
                with np.load(old_folder/'scores.npz') as z:
                    if not np.array_equal(prob,z['score']):raise ValueError('Frozen baseline score mismatch')
            if folder.name==selection['selected_feature_set']:policies['selected']=policies[folder.name]
            del model
        atomic_npz(root/'policy_alerts.npz',**policies)
        for split,cohort in enumerate(SPLITS):
            if split==0:continue
            for scope,eligibility in {'original':np.ones(len(data['X']),bool),
                                     'strict_last_dry':data['strict_last_dry'],
                                     'strict_fresh60':data['strict_fresh60']}.items():
                ix=np.flatnonzero((data['split']==split)&eligibility)
                for policy,alert in policies.items():
                    rows.append({'horizon_minutes':h,'cohort':cohort,'scope':scope,'policy':policy,
                        **score(data,scopes[scope],ix,alert[ix],h,split)})
    pd.DataFrame(rows).to_csv(OUT/'metrics.csv',index=False)
    save_json(OUT/'training_completion.json',{'complete':True,'at_utc':utc_now(),'context':context,
        'selected_feature_set10':chosen10,'protected':verify_all_previous(),
        'artifact_sha256':{str(p.relative_to(OUT)):digest(p) for p in sorted(OUT.rglob('*')) if p.is_file() and p.suffix in ('.npz','.joblib','.csv','.json') and p.name!='training_completion.json'}})
    print('Completed matched raw-feature ablation; runtime unchanged',flush=True)

if __name__=='__main__':main()
