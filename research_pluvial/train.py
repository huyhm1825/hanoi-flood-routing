"""Bounded prewarning experiment; selection locks precede seen-test evaluation."""
import time
import platform
import joblib
import numpy as np
import pandas as pd
import xgboost
from xgboost import XGBClassifier
from research_horizons.train import prediction as prior_predict
from research_pluvial.common import *
from research_pluvial.evaluation import score, sweep

def dump(model,path):
    tmp=path.with_name(path.name+'.tmp');joblib.dump(model,tmp,compress=3);tmp.replace(path)

def choose(rows):
    passing=[r for r in rows if r['selected']['passes_gate']]
    pool=passing or rows
    def key(r):
        s=r['selected']
        return ((s['event_recall'] or 0,s['f0_5'] or 0,s['precision'] or 0,r['id']) if passing
                else (s['f0_5'] or 0,s['precision'] or 0,s['event_recall'] or 0,r['id']))
    return max(pool,key=key)

def main():
    protected=verify_frozen();data,events=load_data();cfg=read(HERE/'experiments.json')
    dependencies=list(HERE.glob('*.py'))+[HERE/'protocol.json',HERE/'experiments.json',Path(prior_predict.__code__.co_filename)]
    context={'dataset_sha256':digest(OUT/'windows.npz'),'onsets_sha256':digest(OUT/'onsets.npz'),
        'code_sha256':{str(p.resolve()):digest(p) for p in sorted(dependencies)},
        'xgboost':xgboost.__version__,'numpy':np.__version__,'python':platform.python_version()}
    immutable_json(OUT/'run_lock.json',context)
    train=np.flatnonzero(data['split']==0);val=np.flatnonzero(data['split']==1)
    all_validation=[]; selected10=None
    # Only validation is used throughout this phase. No test metrics or selection.
    for j,h in enumerate(HORIZONS):
        root=OUT/'models'/f'h{h}';root.mkdir(parents=True,exist_ok=True)
        candidates=cfg['candidates'] if h==10 else [selected10['record']]
        reports=[]
        for record in candidates:
            if (OUT/'STOP_TRAIN').exists(): raise SystemExit('Stopped at completed candidate boundary')
            folder=root/record['id'];folder.mkdir(exist_ok=True)
            path=folder/'validation.json'
            if path.exists():
                result=read(path)
                if result['context']!=context: raise ValueError('Candidate context changed')
                for f,sha in result['artifacts'].items():
                    if digest(folder/f)!=sha: raise ValueError('Candidate artifact changed')
            else:
                target=(data['future_reference'][train,h//5-1]>=10) if record['label']=='endpoint' else data['risk'][train,j]
                wet=np.asarray(target,dtype=bool)
                if not wet.any() or wet.all(): raise ValueError('Both train classes required')
                ratio=float((~wet).sum()/wet.sum())
                weight=1. if record['weight']=='none' else float(np.sqrt(ratio))
                params={**cfg['xgb'],'max_depth':record['depth'],'n_jobs':cfg['threads'],'random_state':cfg['seed'],
                        'objective':'binary:logistic','eval_metric':'logloss','scale_pos_weight':weight}
                print({'fit_horizon':h,'candidate':record['id'],'positive_train':int(wet.sum()),'scale_pos_weight':weight},flush=True)
                start=time.perf_counter();model=XGBClassifier(**params);model.fit(data['X'][train],wet)
                seconds=time.perf_counter()-start
                prob=model.predict_proba(data['X'][val])[:,1]
                selected,thresholds=sweep(data,events,val,prob,h,cfg['threshold_grid'],cfg['gate'])
                dump(model,folder/'model.joblib');atomic_npz(folder/'validation_scores.npz',row_index=val,score=prob)
                result={'context':context,'id':record['id'],'record':record,'params':params,'fit_seconds':seconds,
                    'selected':selected,'threshold_sweep':thresholds,
                    'artifacts':{f:digest(folder/f) for f in ('model.joblib','validation_scores.npz')}}
                save_json(path,result);del model
            reports.append(result)
            all_validation.append({'horizon_minutes':h,'policy':record['id'],**result['selected']})
        # Endpoint-only ablation cannot become the advertised within-window model.
        chosen=choose([r for r in reports if r['record']['label']=='risk'])
        if h==10: selected10=chosen
        immutable_json(root/'selection_lock.json',{'context':context,'horizon':h,'selected_model':chosen['id'],
            'record':chosen['record'],'threshold':chosen['selected']['threshold'],'validation_gate_passed':chosen['selected']['passes_gate'],
            'validation_metric':chosen['selected'],'h10_recipe_reused':h!=10,
            'candidate_report_sha256':{r['id']:digest(root/r['id']/'validation.json') for r in reports},
            'test_used_for_selection':False,'seen_test_only':True})
        # Frozen published baselines + validation-only conditional retuning.
        old=PREVIOUS/'models'/f'h{h}'
        clf=joblib.load(old/'classifier.joblib');reg=joblib.load(old/'regressor.joblib')
        prob=clf.predict_proba(data['X'][val])[:,1]
        reg_alert=prior_predict(reg,data['X'][val],h,'xgb_l1_delta')>=10
        clf_best,clf_grid=sweep(data,events,val,prob,h,cfg['threshold_grid'],cfg['gate'])
        hybrid_best,hybrid_grid=sweep(data,events,val,prob,h,cfg['threshold_grid'],cfg['gate'],fixed=reg_alert)
        immutable_json(root/'baseline_threshold_lock.json',{'context':context,'classifier_retuned':clf_best,
            'hybrid_retuned':hybrid_best,'classifier_grid':clf_grid,'hybrid_grid':hybrid_grid,
            'old_selection_sha256':digest(old/'selection_lock.json'),'test_used_for_selection':False})
        print({'validation_selected':h,'model':chosen['id'],'threshold':chosen['selected']['threshold'],
               'precision':chosen['selected']['precision'],'event_recall':chosen['selected']['event_recall'],
               'gate_passed':chosen['selected']['passes_gate']},flush=True)
        del clf,reg
    pd.DataFrame(all_validation).to_csv(OUT/'validation_candidates.csv',index=False)
    # All three selections locked before first test score is generated.
    metrics_rows=[];diagnostics=[]
    for j,h in enumerate(HORIZONS):
        root=OUT/'models'/f'h{h}';select=read(root/'selection_lock.json')
        prior=PREVIOUS/'models'/f'h{h}';old_selection=read(prior/'selection_lock.json')
        baselines=read(root/'baseline_threshold_lock.json')
        reg=joblib.load(prior/'regressor.joblib');clf=joblib.load(prior/'classifier.joblib')
        reg_alert=prior_predict(reg,data['X'],h,'xgb_l1_delta')>=10
        old_prob=clf.predict_proba(data['X'])[:,1]
        policies={'persistence':np.zeros(len(data['X']),bool),
            'linear':data['X'][:,0]+h*np.maximum(0,data['X'][:,7])>=10,
            'old_hybrid_original':reg_alert|(old_prob>=old_selection['hybrid']['threshold']),
            'old_classifier_retuned':old_prob>=baselines['classifier_retuned']['threshold'],
            'old_hybrid_retuned':reg_alert|(old_prob>=baselines['hybrid_retuned']['threshold'])}
        for folder in sorted(root.iterdir()):
            if not folder.is_dir() or not (folder/'validation.json').exists(): continue
            report=read(folder/'validation.json');model=joblib.load(folder/'model.joblib')
            prob=model.predict_proba(data['X'])[:,1]
            policies[folder.name]=prob>=report['selected']['threshold']
            atomic_npz(folder/'scores.npz',score=prob)
            if folder.name==select['selected_model']:
                policies['selected_prewarning']=policies[folder.name]
            del model
        atomic_npz(root/'policy_alerts.npz',**policies)
        for split,name in enumerate(SPLITS):
            if split==0: continue
            ix=np.flatnonzero(data['split']==split)
            for policy,alert in policies.items():
                metrics_rows.append({'horizon_minutes':h,'cohort':name,'policy':policy,
                    **score(data,events,ix,alert[ix],h,split)})
            # Current processed state is offline diagnostic only, never feature/gate.
            for group,condition in {
                'reference_now_dry':np.isfinite(data['reference_now'])&(data['reference_now']<10)&(data['reference_now']>=0),
                'reference_now_wet':data['reference_now']>=10,
                'reference_now_unknown':~np.isfinite(data['reference_now'])}.items():
                ids=ix[condition[ix]]
                for policy in ('old_hybrid_original','selected_prewarning'):
                    from research.metrics import classification_metrics
                    diagnostics.append({'horizon_minutes':h,'cohort':name,'reference_state':group,'policy':policy,
                        **classification_metrics(data['risk'][ids,j],policies[policy][ids])})
        del reg,clf,policies
    pd.DataFrame(metrics_rows).to_csv(OUT/'metrics.csv',index=False)
    pd.DataFrame(diagnostics).to_csv(OUT/'reference_state_diagnostics.csv',index=False)
    save_json(OUT/'training_completion.json',{'complete':True,'at_utc':utc_now(),'context':context,'protected':verify_frozen(),
        'artifacts':{str(p.relative_to(OUT)):digest(p) for p in sorted(OUT.rglob('*')) if p.is_file() and p.name not in ('training_completion.json',) and p.suffix in ('.json','.npz','.joblib','.csv')}})
    print('Completed locked pluvial prewarning study; runtime unchanged',flush=True)

if __name__=='__main__': main()
