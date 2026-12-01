"""Frozen bounded follow-up. Seen test is exploratory, never used for selection."""
import argparse
import time
import joblib
import numpy as np
import pandas as pd
from xgboost import XGBRegressor
from research.forecast import context_lock, load_data, atomic_npz
from research.metrics import regression_metrics, classification_metrics
from research_v2.common import OUT,HERE,V1,read,immutable_json,digest,save_json,utc_now,verify_protected


def sample_weights(y, factor):
    wet=np.asarray(y)>=10
    if not wet.any() or wet.all(): raise ValueError('Training requires both classes')
    actual=float((~wet).sum()/wet.sum()) if factor=='balanced' else float(factor)
    if actual<=0 or not np.isfinite(actual): raise ValueError('Invalid weight')
    return np.where(wet,actual,1.).astype(np.float32),actual


def forecast(model, record, X):
    X=np.asarray(X,dtype=np.float32)
    if X.ndim!=2 or X.shape[1]!=17 or not np.isfinite(X).all(): raise ValueError('Expected finite 17 features')
    values=model.predict(X)
    if record['target']=='delta':values=values+X[:,0]
    elif record['target']!='depth':raise ValueError('Unknown target')
    if not np.isfinite(values).all():raise ValueError('Nonfinite forecast')
    return np.maximum(0,values).astype(np.float32)


def metric_row(identifier, cohort, y, pred):
    return {'candidate':identifier,'cohort':cohort,**regression_metrics(y,pred),
            **{f'alert_{k}':v for k,v in classification_metrics(y>=10,pred>=10).items() if k!='n'}}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--phase',choices=['tune','evaluate','all'],default='all')
    args=parser.parse_args();config=read(HERE/'experiments.json');data=load_data()
    context={'v1':context_lock(),'v2_config_sha256':digest(HERE/'experiments.json'),
             'v2_train_sha256':digest(__file__),'v2_common_sha256':digest(HERE/'common.py')}
    run=OUT/'models';run.mkdir(parents=True,exist_ok=True)
    immutable_json(run/'run_lock.json',{'context':context,'config':config})
    train=np.flatnonzero(data['split']==0);valid=np.flatnonzero(data['split']==1)
    Xtrain,ytrain=data['X'][train],data['y'][train];Xvalid,yvalid=data['X'][valid],data['y'][valid]
    reports=[]
    if args.phase in ('tune','all'):
        for record in config['candidates']:
            if (OUT/'STOP_TRAIN').exists():raise SystemExit('Stopped between completed models; resume after removing STOP_TRAIN')
            folder=run/record['id'];folder.mkdir(exist_ok=True)
            if (folder/'validation.json').exists():
                report=read(folder/'validation.json')
                assert report['context']==context and report['candidate']==record
                assert digest(folder/'model.joblib')==report['model_sha256']
                assert digest(folder/'validation_predictions.npz')==report['predictions_sha256']
                reports.append(report);continue
            params={**config['shared'],'random_state':config['seed'],'n_jobs':config['threads'],
                    'objective':'reg:absoluteerror' if record['loss']=='l1' else 'reg:squarederror','max_bin':record['max_bin']}
            weights,actual=sample_weights(ytrain,record['wet_weight'])
            target=ytrain-Xtrain[:,0] if record['target']=='delta' else ytrain
            print({'fit':record['id'],'wet_weight':actual},flush=True)
            model=XGBRegressor(**params);start=time.perf_counter();model.fit(Xtrain,target,sample_weight=weights)
            elapsed=time.perf_counter()-start
            pred=forecast(model,record,Xvalid)
            temp=folder/'model.joblib.tmp';joblib.dump(model,temp,compress=3);temp.replace(folder/'model.joblib')
            atomic_npz(folder/'validation_predictions.npz',row_index=valid,prediction=pred)
            report={'context':context,'candidate':record,'params':params,'effective_wet_weight':actual,'fit_seconds':elapsed,
                    'model_sha256':digest(folder/'model.joblib'),'predictions_sha256':digest(folder/'validation_predictions.npz'),
                    'metrics':metric_row(record['id'],'validation',yvalid,pred),'at_utc':utc_now()}
            save_json(folder/'validation.json',report);reports.append(report);print(report['metrics'],flush=True)
            del model
        baseline=metric_row('persistence','validation',yvalid,Xvalid[:,0])
        rows=[baseline]+[r['metrics'] for r in reports]
        pd.DataFrame(rows).to_csv(OUT/'validation_comparison.csv',index=False)
        best=min(rows,key=lambda r:(r['bmae_cm'],r['candidate']))['candidate']
        best_ml=min(reports,key=lambda r:(r['metrics']['bmae_cm'],r['candidate']['id']))['candidate']['id']
        selection={'context':context,'best_validation_model':best,'best_ml':best_ml,'test_used_for_selection':False,
                   'seen_test_exploratory':True,'validation_hashes':{r['candidate']['id']:digest(run/r['candidate']['id']/'validation.json') for r in reports}}
        immutable_json(run/'selection_lock.json',selection)
        print({'selected':best,'best_ml':best_ml},flush=True)
    if args.phase in ('evaluate','all'):
        selection=read(run/'selection_lock.json');assert selection['context']==context
        for identifier,expected in selection['validation_hashes'].items():assert digest(run/identifier/'validation.json')==expected
        rows=[];cases=[]
        for record in [{'id':'persistence'}]+config['candidates']:
            identifier=record['id'];folder=run/identifier;folder.mkdir(exist_ok=True)
            if identifier!='persistence':
                report=read(folder/'validation.json');assert digest(folder/'model.joblib')==report['model_sha256']
                model=joblib.load(folder/'model.joblib')
            else:model=None
            for code,name in [(1,'validation'),(2,'test_seen_exploratory'),(3,'legacy_seen_exploratory')]:
                idx=np.flatnonzero(data['split']==code);X=data['X'][idx];y=data['y'][idx]
                pred=X[:,0].copy() if model is None else forecast(model,record,X)
                row=metric_row(identifier,name,y,pred);rows.append(row)
                atomic_npz(folder/f'{name}_predictions.npz',row_index=idx,prediction=pred)
                print({k:row[k] for k in ['candidate','cohort','bmae_cm','wet_mae_cm','dry_mae_cm','alert_recall','alert_precision']},flush=True)
            for idx in [1639184,2050947]:
                pred=data['X'][idx,0] if model is None else forecast(model,record,data['X'][idx:idx+1])[0]
                cases.append({'candidate':identifier,'row_index':idx,'raw_cm':float(data['X'][idx,0]),'reference_cm':float(data['y'][idx]),'prediction_cm':float(pred)})
            del model
        pd.DataFrame(rows).to_csv(OUT/'comparison.csv',index=False)
        pd.DataFrame(cases).to_csv(OUT/'case_predictions.csv',index=False)
        save_json(OUT/'completion.json',{'complete':True,'at_utc':utc_now(),'selection':selection,
                  'table_sha256':digest(OUT/'comparison.csv'),'protected_files_verified':verify_protected(),
                  'external_change_record':'observed_external_changes.json','deployed_to_web':False})


if __name__=='__main__':main()
