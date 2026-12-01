"""Locked NYC-trace/Hanoi-geometry controlled simulation; not field travel safety."""
import json
from pathlib import Path
import numpy as np
import pandas as pd
from shapely.geometry import LineString, shape
from shapely.ops import unary_union

from research.common import ROOT,OUTPUT,digest,save_json,utc_now
from research.forecast import context_lock,load_data
from research.artifact_contract import completed_alert_context
from research.routing_metrics import assess_candidates,line_length_m

PROTOCOL=Path(__file__).with_name('integration_protocol.json')
OUT=ROOT/'research_revision/output/integration_v1'
ROUTES=ROOT/'research_revision/output/routing_v1'
STEP=300*10**9


def choose_deployments(data,number=3):
    available=set(data['deployment_index'][data['split']==2].tolist())
    counts=np.bincount(data['deployment_index'][data['split']==0],minlength=len(data['deployments']))
    ranked=sorted(available,key=lambda i:(-int(counts[i]),str(data['deployments'][i])))
    return [{'index':int(i),'id':str(data['deployments'][i]),'train_windows':int(counts[i])} for i in ranked[:number]]


def route_pair(case):
    if case['status']!='READY':raise ValueError('Preselected routing case is not ready; do not replace it silently')
    pair=case['od'];red=case['snapshot']['red']
    assessed=assess_candidates(case['candidates'],pair['start'],pair['end'],red,[],50)
    usable=[c for c in assessed if max(c['snap_start_m'],c['snap_end_m'])<=50]
    key=lambda c:(c['duration_s'],c['distance_m'],c['id'])
    base=min(usable,key=key) if usable else None
    safe=min((c for c in usable if c['hard_safe']),key=key,default=None)
    union=unary_union([shape(z) for z in red])
    for candidate in (base,safe):
        if candidate is not None:
            line=shape(candidate['geometry'])
            checked=LineString([pair['start'],*line.coords,pair['end']])
            candidate['red_exposure_m']=line_length_m(checked.intersection(union))
    return base,safe


def score_decisions(times,truth,alarm,base,safe):
    truth=np.asarray(truth,dtype=bool);alarm=np.asarray(alarm,dtype=bool);times=np.asarray(times,dtype=np.int64)
    if truth.shape!=alarm.shape or times.shape!=truth.shape or np.any(np.diff(times)<=0):
        raise ValueError('Decisions must be aligned and strictly increasing within deployment')
    choices=[safe if warning else base for warning in (False,True)]
    identifiers=np.array([c['id'] if c else 'REFUSED' for c in choices])
    selected=identifiers[alarm.astype(int)]
    refusal=np.array([c is None for c in choices])[alarm.astype(int)]
    cross=np.array([c['red_intersects'] if c else False for c in choices])[alarm.astype(int)]
    exposure=np.array([c.get('red_exposure_m',0) if c else 0 for c in choices])[alarm.astype(int)]
    eta=np.array([c['duration_s'] if c else np.nan for c in choices])[alarm.astype(int)]
    baseline_affected=bool(base and base['red_intersects'])
    affected=truth & baseline_affected
    extra=eta-base['duration_s'] if base else np.full(len(truth),np.nan)
    switched=np.r_[False,(np.diff(times)==STEP)&(selected[1:]!=selected[:-1])]
    row={'decisions':len(times),'wet_reference_decisions':int(truth.sum()),'baseline_affected_wet':int(affected.sum()),
         'avoided_affected':int((affected & ~refusal & ~cross).sum()),
         'missed_affected':int((affected & ~refusal & cross).sum()),
         'refused_affected':int((affected & refusal).sum()),
         'any_hazard_exposure_decisions':int((truth & ~refusal & cross).sum()),
         'needless_detour_dry':int((~truth & ~refusal & (extra>1e-6)).sum()),
         'refusals':int(refusal.sum()),'route_switches':int(switched.sum()),
         'consecutive_transitions':int((np.diff(times)==STEP).sum()),
         'mean_extra_eta_s_on_returned':float(np.nanmean(extra)) if np.isfinite(extra).any() else None,
         'total_extra_eta_s_on_returned':float(np.nansum(extra)),
         'mean_wet_exposure_m':float(exposure[truth].mean()) if truth.any() else None,
         'baseline_id':base['id'] if base else None,'safe_id':safe['id'] if safe else None,
         'same_route_even_when_alert':bool(base and safe and base['id']==safe['id'])}
    if row['avoided_affected']+row['missed_affected']+row['refused_affected']!=row['baseline_affected_wet']:
        raise AssertionError('Affected outcome accounting mismatch')
    details={'selected_id':selected,'alert':alarm,'reference_flooded':truth,'refused':refusal,
             'selected_red_intersects':cross,'extra_eta_s':extra,'route_switch':switched,
             'reference_hazard_exposure_m':np.where(truth,exposure,0)}
    return row,details


def main():
    config=json.loads(PROTOCOL.read_text(encoding='utf-8'))
    context=context_lock();data=load_data()
    alerts_path=OUTPUT/'alerts/test_predictions.npz'
    alert_context=completed_alert_context(context)
    alerts=dict(np.load(alerts_path,allow_pickle=False))
    test=np.flatnonzero(data['split']==2)
    if not np.array_equal(test,alerts['row_index']):raise ValueError('Test prediction alignment mismatch')
    deployments=choose_deployments(data)
    if len(deployments)!=3:raise ValueError('Protocol requires three eligible deployments')
    manifest=json.loads((ROUTES/'case_manifest.json').read_text(encoding='utf-8'))
    expected={item['case_id']:item['sha256'] for item in manifest['cases']}
    cases=[]
    for identifier in config['routing_cases']:
        path=ROUTES/'cases'/f'{identifier}.json'
        if digest(path)!=expected[identifier]:raise ValueError('Frozen routing case changed')
        cases.append(json.loads(path.read_text(encoding='utf-8')))
    lock={'context':context,'alert_context':alert_context,'protocol_sha256':digest(PROTOCOL),'code_sha256':digest(__file__),
          'routing_metrics_sha256':digest(Path(__file__).with_name('routing_metrics.py')),
          'routing_manifest_sha256':digest(ROUTES/'case_manifest.json'),
          'alert_predictions_sha256':digest(alerts_path),'deployments':deployments}
    OUT.mkdir(parents=True,exist_ok=True)
    if (OUT/'run_lock.json').exists() and json.loads((OUT/'run_lock.json').read_text(encoding='utf-8'))!=lock:
        raise ValueError('Integration run changed; use another version')
    save_json(OUT/'run_lock.json',lock)
    rows=[];details=[];pairs={c['case_id']:route_pair(c) for c in cases}
    for dep in deployments:
        positions=np.flatnonzero(data['deployment_index'][test]==dep['index'])
        positions=positions[np.argsort(data['decision_ns'][test[positions]])]
        index=test[positions];current=data['X'][index,0]>=10;truth=data['y'][index]>=10
        policies={'sensor_only':current,'regression_plus_sensor':current|alerts['regressor_only'][positions],
                  'hybrid_plus_sensor':current|alerts['hybrid_or'][positions]}
        for identifier,(base,safe) in pairs.items():
            for policy,alarm in policies.items():
                metric,detail=score_decisions(data['decision_ns'][index],truth,alarm,base,safe)
                identity={'deployment':dep['id'],'case_id':identifier,'policy':policy}
                rows.append({**identity,**metric})
                details.append(pd.DataFrame({**identity,'row_index':index,'decision_ns':data['decision_ns'][index],**detail}))
    table=pd.DataFrame(rows);table.to_csv(OUT/'metrics.csv',index=False)
    detail_path=OUT/'decisions.csv.gz'
    pd.concat(details,ignore_index=True).to_csv(detail_path,index=False,compression={'method':'gzip','mtime':0})
    sums=['decisions','wet_reference_decisions','baseline_affected_wet','avoided_affected','missed_affected',
          'refused_affected','any_hazard_exposure_decisions','needless_detour_dry','refusals','route_switches',
          'consecutive_transitions','total_extra_eta_s_on_returned']
    totals=table.groupby('policy')[sums].sum().reset_index()
    totals['mean_extra_eta_s_on_returned']=totals.total_extra_eta_s_on_returned/(totals.decisions-totals.refusals)
    totals.to_csv(OUT/'policy_summary.csv',index=False)
    report={'complete':True,'at_utc':utc_now(),'lock':lock,'policy_totals':totals.to_dict(orient='records'),
            'details_sha256':digest(detail_path),'metrics_sha256':digest(OUT/'metrics.csv'),
            'truth_mode':'horizon snapshot (t+5,t+10]; not physical arrival-time safety',
            'passage_time_sensitivity':'not performed; optional in locked protocol',
            'limitations':config['limitations']+['Three OD mappings reuse each depth trace; totals are scenario decisions, not independent sensor observations.']}
    save_json(OUT/'metrics.json',report)
    print(totals.to_string(index=False),flush=True)


if __name__=='__main__':main()
