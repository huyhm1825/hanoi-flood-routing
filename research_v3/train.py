"""Resumable locked 15/30-minute comparison; validation selection precedes test."""
import argparse
import platform
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
import xgboost
from sklearn.ensemble import RandomForestRegressor
from xgboost import XGBRegressor, XGBClassifier
from research import metrics
from research_v3.common import HERE, OUT, SPLITS, read, digest, save_json, utc_now, immutable_json, atomic_npz, load_data, verify_protected
from research_v3.events import episode_metrics


def sample_weights(y):
    wet = np.asarray(y)>=10
    if not wet.any() or wet.all():
        raise ValueError('Train must contain dry and wet labels')
    factor = float((~wet).sum()/wet.sum())
    return np.where(wet,factor,1).astype(np.float32),factor


def forecast(model, record, X, horizon):
    X = np.asarray(X, dtype=np.float32)
    if X.ndim!=2 or X.shape[1]!=17 or not np.isfinite(X).all() or horizon not in (15,30):
        raise ValueError('Expected finite 17 features and a 15/30-minute horizon')
    if record['id']=='persistence':
        pred=X[:,0].copy()
    elif record['id']=='linear10':
        pred=X[:,0]+horizon*X[:,7]
    elif record['target']=='delta':
        pred=model.predict(X)+X[:,0]
    elif record['target']=='depth':
        pred=model.predict(X)
    else:
        raise ValueError('Unknown forecast contract')
    if not np.isfinite(pred).all():
        raise ValueError('Nonfinite forecast')
    return np.maximum(0,pred).astype(np.float32)


def metric_row(record,horizon,cohort,y,pred):
    return {'candidate':record['id'],'family':record['family'],'horizon_minutes':horizon,'cohort':cohort,
            **metrics.regression_metrics(y,pred),
            **{f'alert_{k}':v for k,v in metrics.classification_metrics(y>=10,pred>=10).items() if k!='n'}}


def run_context():
    files=[HERE/name for name in ('common.py','prepare.py','train.py','events.py','protocol.json','experiments.json')]+[Path(metrics.__file__)]
    return {'code_sha256':{str(p.resolve()):digest(p) for p in files},
            'dataset_sha256':digest(OUT/'windows.npz'),'dataset_manifest_sha256':digest(OUT/'dataset_manifest.json'),
            'versions':{'python':platform.python_version(),'numpy':np.__version__,'pandas':pd.__version__,'sklearn':sklearn.__version__,'xgboost':xgboost.__version__}}


def check_artifacts(folder, report, context):
    if report['context']!=context:
        raise ValueError(f'Context changed: {folder}')
    for name,expected in report['artifacts'].items():
        if digest(folder/name)!=expected:
            raise ValueError(f'Artifact changed: {folder/name}')


def dump_model(model,path):
    temp=path.with_name(path.name+'.tmp')
    joblib.dump(model,temp,compress=3)
    temp.replace(path)


def train_horizon(data,j,h,config,context):
    base=OUT/'models'/f'h{h}'
    base.mkdir(parents=True,exist_ok=True)
    train=np.flatnonzero(data['split']==0)
    valid=np.flatnonzero(data['split']==1)
    Xtrain,ytrain=data['X'][train],data['y'][train,j]
    Xval,yval=data['X'][valid],data['y'][valid,j]
    weight,imbalance=sample_weights(ytrain)
    candidates=[{'id':name,'family':name} for name in config['baselines']]+config['candidates']
    rows,reports=[],{}
    for record in candidates:
        if (OUT/'STOP_TRAIN').exists():
            raise SystemExit('Stopped between completed models. Remove STOP_TRAIN only when resuming.')
        folder=base/record['id'];folder.mkdir(exist_ok=True)
        report_path=folder/'validation.json'
        if report_path.exists():
            report=read(report_path);check_artifacts(folder,report,context)
            if report['record']!=record:raise ValueError('Candidate changed')
        else:
            start=time.perf_counter();model=None;params={}
            if record['id'] not in config['baselines']:
                common={'n_jobs':config['threads'],'random_state':config['seed']}
                if record['family']=='random_forest':
                    params={**config['rf'],**common};model=RandomForestRegressor(**params)
                else:
                    params={**config['xgb'],**common,'objective':'reg:absoluteerror' if record['family']=='xgb_l1' else 'reg:squarederror'}
                    model=XGBRegressor(**params)
                print({'fit_horizon':h,'candidate':record['id'],'wet_weight':imbalance},flush=True)
                target=ytrain-Xtrain[:,0] if record['target']=='delta' else ytrain
                model.fit(Xtrain,target,sample_weight=weight)
            fit_seconds=time.perf_counter()-start
            start=time.perf_counter();pred=forecast(model,record,Xval,h);predict_seconds=time.perf_counter()-start
            atomic_npz(folder/'validation_predictions.npz',row_index=valid,prediction=pred)
            artifacts={'validation_predictions.npz':digest(folder/'validation_predictions.npz')}
            if model is not None:
                dump_model(model,folder/'model.joblib');artifacts['model.joblib']=digest(folder/'model.joblib')
            report={'context':context,'record':record,'params':params,'fit_seconds':fit_seconds,'predict_seconds':predict_seconds,
                    'wet_weight':imbalance if model is not None else None,'artifacts':artifacts,
                    'metrics':metric_row(record,h,'validation',yval,pred),'created_at_utc':utc_now()}
            save_json(report_path,report)
            print({k:report['metrics'][k] for k in ('horizon_minutes','candidate','bmae_cm','wet_mae_cm')},flush=True)
            del model
        reports[record['id']]=report;rows.append(report['metrics'])
    best=min(rows,key=lambda r:(r['bmae_cm'],r['candidate']))['candidate']
    family_best={family:min([r for r in rows if r['family']==family],key=lambda r:(r['bmae_cm'],r['candidate']))['candidate'] for family in sorted({r['family'] for r in rows})}
    selection={'context':context,'horizon_minutes':h,'best_regression':best,'family_winners':family_best,
               'validation_hashes':{record['id']:digest(base/record['id']/'validation.json') for record in candidates},
               'test_used_for_selection':False,'test_seen_exploratory':True}
    immutable_json(base/'selection_lock.json',selection)
    pd.DataFrame(rows).to_csv(base/'validation_comparison.csv',index=False)

    classifier_reports=[]
    for mode in config['classifier']['weights']:
        folder=base/f'classifier_{mode}';folder.mkdir(exist_ok=True)
        if (folder/'validation.json').exists():
            report=read(folder/'validation.json');check_artifacts(folder,report,context)
        else:
            if (OUT/'STOP_TRAIN').exists():raise SystemExit('Stopped before classifier')
            factor=1. if mode=='unweighted' else float(np.sqrt(imbalance))
            params={**config['xgb'],'n_jobs':config['threads'],'random_state':config['seed'],
                    'objective':'binary:logistic','eval_metric':'logloss','scale_pos_weight':factor}
            print({'fit_horizon':h,'classifier':mode,'scale_pos_weight':factor},flush=True)
            model=XGBClassifier(**params);start=time.perf_counter();model.fit(Xtrain,ytrain>=10)
            fit_seconds=time.perf_counter()-start
            prob=model.predict_proba(Xval)[:,1]
            chosen,sweep=metrics.select_threshold(yval>=10,prob,config['classifier']['threshold_grid'])
            dump_model(model,folder/'model.joblib');atomic_npz(folder/'validation_predictions.npz',row_index=valid,probability=prob)
            report={'context':context,'mode':mode,'params':params,'selected':chosen,'threshold_sweep':sweep,'fit_seconds':fit_seconds,
                    'artifacts':{name:digest(folder/name) for name in ('model.joblib','validation_predictions.npz')},'created_at_utc':utc_now()}
            save_json(folder/'validation.json',report);del model
        classifier_reports.append(report)
    chosen=max(classifier_reports,key=lambda r:(r['selected']['csi'],r['selected']['recall'],r['selected']['threshold'],r['mode']))
    with np.load(base/f'classifier_{chosen["mode"]}'/'validation_predictions.npz') as values:
        if not np.array_equal(values['row_index'],valid):raise ValueError('Classifier row mismatch')
        prob=values['probability']
    with np.load(base/best/'validation_predictions.npz') as values:
        if not np.array_equal(values['row_index'],valid):raise ValueError('Regression row mismatch')
        pred=values['prediction']
    hybrid,sweep=metrics.select_threshold(yval>=10,prob,config['classifier']['threshold_grid'],pred>=10)
    alert_selection={'context':context,'horizon_minutes':h,'regression':best,'classifier_mode':chosen['mode'],
                     'classifier_threshold':chosen['selected']['threshold'],'hybrid_threshold':hybrid['threshold'],
                     'hybrid_validation':hybrid,'hybrid_sweep':sweep,
                     'classifier_validation_hashes':{r['mode']:digest(base/f'classifier_{r["mode"]}'/'validation.json') for r in classifier_reports},
                     'regression_selection_sha256':digest(base/'selection_lock.json'),'test_used_for_selection':False}
    immutable_json(base/'alert_selection_lock.json',alert_selection)
    print({'horizon_minutes':h,'selected_regression':best,'classifier':chosen['mode'],'classifier_threshold':chosen['selected']['threshold'],'hybrid_threshold':hybrid['threshold']},flush=True)


def evaluate_horizon(data,j,h,config,context):
    base=OUT/'models'/f'h{h}'
    selection=read(base/'selection_lock.json');alerts=read(base/'alert_selection_lock.json')
    if selection['context']!=context or alerts['context']!=context or alerts['regression_selection_sha256']!=digest(base/'selection_lock.json'):
        raise ValueError('Selection changed')
    for name,expected in selection['validation_hashes'].items():
        if digest(base/name/'validation.json')!=expected:raise ValueError('Validation selection changed')
    for mode,expected in alerts['classifier_validation_hashes'].items():
        if digest(base/f'classifier_{mode}'/'validation.json')!=expected:raise ValueError('Classifier selection changed')
    candidates=[{'id':name,'family':name} for name in config['baselines']]+config['candidates']
    rows,alert_rows,event_rows,artifacts=[],[],[],{}
    for record in candidates:
        folder=base/record['id'];report=read(folder/'validation.json');check_artifacts(folder,report,context)
        model=joblib.load(folder/'model.joblib') if record['id'] not in config['baselines'] else None
        for code in (1,2,3):
            cohort=SPLITS[code];idx=np.flatnonzero(data['split']==code);X,y=data['X'][idx],data['y'][idx,j]
            pred=forecast(model,record,X,h)
            row=metric_row(record,h,cohort,y,pred)
            row['family_selected_on_validation']=selection['family_winners'][record['family']]==record['id']
            row['overall_selected_on_validation']=selection['best_regression']==record['id']
            rows.append(row)
            filename=f'{cohort}_predictions.npz'
            if code==1:
                with np.load(folder/filename) as saved:
                    if not np.array_equal(saved['row_index'],idx) or not np.allclose(saved['prediction'],pred,rtol=0,atol=1e-5):raise ValueError('Saved model prediction parity failed')
            else:
                atomic_npz(folder/filename,row_index=idx,prediction=pred)
            artifacts[str((folder/filename).relative_to(OUT))]=digest(folder/filename)
        del model
    cf=base/f'classifier_{alerts["classifier_mode"]}'
    check_artifacts(cf,read(cf/'validation.json'),context)
    classifier=joblib.load(cf/'model.joblib')
    for code in (1,2,3):
        cohort=SPLITS[code];idx=np.flatnonzero(data['split']==code);X,y=data['X'][idx],data['y'][idx,j]
        prob=classifier.predict_proba(X)[:,1]
        with np.load(base/selection['best_regression']/f'{cohort}_predictions.npz') as saved:
            if not np.array_equal(saved['row_index'],idx):raise ValueError('Selected forecast rows differ')
            pred=saved['prediction']
        policies={'persistence':X[:,0]>=10,'selected_regression':pred>=10,
                  'classifier':prob>=alerts['classifier_threshold'],
                  'hybrid_or':(pred>=10)|(prob>=alerts['hybrid_threshold'])}
        for policy,flag in policies.items():
            prefix={'horizon_minutes':h,'cohort':cohort,'policy':policy,'regression_model':selection['best_regression'],
                    'classifier_mode':alerts['classifier_mode']}
            alert_rows.append({**prefix,**metrics.classification_metrics(y>=10,flag,prob if policy=='classifier' else None)})
            summary,records=episode_metrics(data['decision_ns'][idx],y>=10,flag,data['deployment_index'][idx],h)
            event_rows.append({**prefix,**summary})
            event_file=base/f'events_{cohort}_{policy}.json'
            save_json(event_file,{'summary':summary,'records':records})
            artifacts[str(event_file.relative_to(OUT))]=digest(event_file)
        path=base/f'alerts_{cohort}.npz'
        atomic_npz(path,row_index=idx,probability=prob,**policies)
        artifacts[str(path.relative_to(OUT))]=digest(path)
    for filename,records in [('forecast_comparison.csv',rows),('alert_comparison.csv',alert_rows),('event_comparison.csv',event_rows)]:
        path=base/filename;pd.DataFrame(records).to_csv(path,index=False);artifacts[str(path.relative_to(OUT))]=digest(path)
    save_json(base/'evaluation_manifest.json',{'context':context,'artifacts':artifacts,'created_at_utc':utc_now(),'complete':True})
    return rows,alert_rows,event_rows


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--phase',choices=['tune','evaluate','all'],default='all')
    args=parser.parse_args();verify_protected();data=load_data();config=read(HERE/'experiments.json');context=run_context()
    immutable_json(OUT/'run_lock.json',{'context':context,'config':config})
    if list(data['horizons_minutes'])!=[15,30]:raise ValueError('Wrong horizon order')
    if args.phase in ('tune','all'):
        for j,h in enumerate((15,30)):
            train_horizon(data,j,h,config,context)
    if args.phase in ('evaluate','all'):
        tables=[[],[],[]]
        for j,h in enumerate((15,30)):
            returned=evaluate_horizon(data,j,h,config,context)
            for target,values in zip(tables,returned):target.extend(values)
        hashes={}
        for name,rows in zip(('forecast_comparison','alert_comparison','event_comparison'),tables):
            path=OUT/f'{name}.csv';pd.DataFrame(rows).to_csv(path,index=False);hashes[path.name]=digest(path)
        save_json(OUT/'training_completion.json',{'complete':True,'context':context,'created_at_utc':utc_now(),
                  'tables_sha256':hashes,'protected_files_verified':verify_protected(),'deployed_to_web':False,'test_status':'seen exploratory'})
        print({'training_and_evaluation_complete':True,'deployed_to_web':False},flush=True)


if __name__=='__main__':
    main()
