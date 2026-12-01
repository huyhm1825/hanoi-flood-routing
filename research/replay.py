"""Local validation replay selected by a fixed error-category rule, never test performance."""
import json
import numpy as np
import pandas as pd

from research.bundle import BUNDLE, ResearchBundle, export_bundle
from research.common import DATA, OUTPUT, digest, save_json, utc_now
from research.forecast import load_data


def select_examples(times, deployments, truth, alarm):
    """First chronological example per category, with lexical deployment tie break."""
    order=np.lexsort((deployments,times))
    masks={'detected':truth & alarm,'false_alarm':~truth & alarm,
           'missed':truth & ~alarm,'dry':~truth & ~alarm}
    choices=[]
    for category,mask in masks.items():
        found=order[mask[order]]
        if len(found):choices.append((category,int(found[0])))
    # A missing scored window is not necessarily a missing sensor observation.
    for dep in sorted(set(deployments)):
        rows=np.flatnonzero(deployments==dep)
        rows=rows[np.argsort(times[rows])]
        gaps=np.flatnonzero(np.diff(times[rows])>300*10**9)
        if len(gaps):
            choices.append(('gap',int(rows[gaps[0]])))
            break
    return choices


def station_metadata(deployments,months):
    found={}
    manifest=json.loads((OUTPUT/'source_manifest.json').read_text(encoding='utf-8'))
    for record in manifest['files']:
        # All files are local verified artifacts; read only required metadata columns.
        if not any(pd.Timestamp(m+'-01').strftime('%b-%Y').lower() in record['file'] for m in months):continue
        for chunk in pd.read_csv(DATA/record['file'],usecols=['deployment_id','sensor_display_name','lat','lon'],chunksize=100000):
            selected=chunk.loc[chunk.deployment_id.isin(deployments)].dropna(subset=['lat','lon'])
            for row in selected.drop_duplicates('deployment_id').itertuples(index=False):
                key=str(row.deployment_id)
                if key not in found:
                    found[key]={'id':key,'name':str(row.sensor_display_name),'latitude':float(row.lat),'longitude':float(row.lon)}
            if set(found)==set(deployments):return found
    if set(found)!=set(deployments):raise ValueError('Missing source station coordinates; never invent a location')
    return found


def main():
    export_bundle()
    bundle=ResearchBundle()
    data=load_data()
    indices=np.flatnonzero(data['split']==1)
    cached=dict(np.load(OUTPUT/'alerts/validation_predictions.npz',allow_pickle=False))
    if not np.array_equal(cached['row_index'],indices):raise ValueError('Replay row alignment mismatch')
    times=data['decision_ns'][indices]
    deployments=data['deployments'][data['deployment_index'][indices]]
    choices=select_examples(times,deployments,data['y'][indices]>=10,cached['hybrid_or'])
    selected_deps={str(deployments[i]) for _,i in choices}
    months={pd.Timestamp(times[i],tz='UTC').strftime('%Y-%m') for _,i in choices}
    stations=station_metadata(selected_deps,months)
    names={'detected':'Cảnh báo đúng','false_alarm':'Báo giả','missed':'Bỏ sót','dry':'Giai đoạn dưới ngưỡng','gap':'Thiếu cửa sổ chấm điểm'}
    scenarios=[]
    max_prediction_difference=0.0
    for category,position in choices:
        dep=str(deployments[position]);anchor=pd.Timestamp(times[position],tz='UTC')
        rows=np.flatnonzero(deployments==dep)
        lookup={int(times[i]):int(i) for i in rows}
        frames=[]
        for at in pd.date_range(anchor-pd.Timedelta(minutes=30),anchor+pd.Timedelta(minutes=90),freq='5min'):
            key=at.value
            frame={'decision_at':at.isoformat(timespec='milliseconds').replace('+00:00','Z'),
                   'current_depth_cm':None,'predicted_depth_cm':None,'baseline_depth_cm':None,
                   'history_cm':None,'probability_10cm':None,'hybrid_alert':None,'reference_depth_cm':None}
            if key in lookup:
                pos=lookup[key];row=indices[pos];history=data['X'][row,:6].astype(float)
                result=bundle.predict_history(history,[at-pd.Timedelta(minutes=5*i) for i in range(6)],at)
                if result['status']!='ready':raise ValueError('A valid replay row did not produce a prediction')
                difference=abs(result['prediction_cm']-float(cached['regression_cm'][pos]))
                max_prediction_difference=max(max_prediction_difference,difference)
                if difference>1e-5 or abs(result['probability_10cm']-float(cached['probability'][pos]))>1e-5:
                    raise ValueError('Offline and replay model results differ')
                frame.update(current_depth_cm=float(history[0]),baseline_depth_cm=float(history[0]),
                             predicted_depth_cm=result['prediction_cm'],history_cm=history.tolist(),
                             probability_10cm=result['probability_10cm'],hybrid_alert=result['hybrid_alert'],
                             reference_depth_cm=float(data['y'][row]))
            frames.append(frame)
        scenarios.append({'id':category,'title':names[category]+' · validation','station':stations[dep],'frames':frames})
    selected=bundle.manifest['regression_candidate']['id']
    validation=json.loads((OUTPUT/'forecast'/selected/'validation.json').read_text(encoding='utf-8'))
    payload={'schema_version':2,'mode':'historical_replay','model_id':selected,
             'source':'FloodNet NYC · doi:10.5281/zenodo.10211443 · local validation replay',
             'contract':{'depth_unit':'cm','history_bins':6,'bin_minutes':5,'target_interval_minutes':[5,10],
                         'threshold_cm':10,'cohort':'validation','bundle_sha256':digest(BUNDLE/'manifest.json'),
                         'dataset_sha256':bundle.manifest['context']['dataset_sha256'],
                         'hybrid_threshold':bundle.manifest['hybrid_threshold']},
             'validation':{'windows':len(indices),'balanced_mae_cm':validation['metrics']['bmae_cm'],
                           'near_prediction_p90_error_cm':None},'scenarios':scenarios}
    path=OUTPUT/'forecast-replay-local.json'
    save_json(path,payload)
    save_json(OUTPUT/'replay_export_audit.json',{'created_at_utc':utc_now(),'file_sha256':digest(path),
              'selection':'first chronological validation example in each available category; first gap by deployment',
              'scenario_categories':[category for category,_ in choices],'max_prediction_difference_cm':max_prediction_difference,
              'missing_window_semantics':'not a valid scored window: history or future label may be missing',
              'reference_label_use':'display and retrospective scoring only; never an inference input',
              'distribution':'local only; not copied into frontend public or Git', 'complete':True})
    print(json.dumps({'path':str(path),'scenarios':len(scenarios),'max_prediction_difference_cm':max_prediction_difference}),flush=True)


if __name__=='__main__':main()
