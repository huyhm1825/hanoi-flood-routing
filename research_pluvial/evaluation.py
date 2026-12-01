import numpy as np
from research import metrics
from research_horizons.train import false_alarm_episodes
from research_pluvial.common import STEP_NS

def event_metrics(events, alerts, horizon, split):
    rows=events['decision_rows'][events['split']==split,:horizon//5]
    valid=rows>=0
    safe=np.maximum(rows,0)
    hits=valid & np.asarray(alerts,dtype=bool)[safe]
    found=hits.any(axis=1)
    leads=np.where(hits,np.arange(1,horizon//5+1)[None,:]*5,0).max(axis=1) if len(rows) else np.array([])
    return {'eligible_onsets':len(rows),'detected_onsets':int(found.sum()),
            'event_recall':float(found.mean()) if len(rows) else None,
            'median_nominal_lead_detected_min':float(np.median(leads[found])) if found.any() else None,
            'onsets_with_no_prediction_rows_for_horizon':int((~valid.any(axis=1)).sum())}

def score(data,events,indices,alert,horizon,split):
    y=data['risk'][indices,(10,15,30).index(horizon)]
    full=np.zeros(len(data['X']),dtype=bool);full[indices]=alert
    stats=metrics.classification_metrics(y,alert)
    tp,fp,fn=stats['tp'],stats['fp'],stats['fn']
    stats['f0_5']=1.25*tp/(1.25*tp+fp+.25*fn) if (tp+fp+fn) else None
    return {**stats,**false_alarm_episodes(data['decision_ns'][indices],data['deployment_index'][indices],alert,y),
            **event_metrics(events,full,horizon,split)}

def sweep(data,events,indices,prob,horizon,grid,gate,fixed=None):
    if len(prob)!=len(indices) or not np.isfinite(prob).all() or ((prob<0)|(prob>1)).any():
        raise ValueError('Aligned finite score in[0,1] required')
    fixed=np.zeros(len(indices),bool) if fixed is None else np.asarray(fixed,dtype=bool)
    if fixed.shape!=np.asarray(prob).shape: raise ValueError('Fixed alert shape mismatch')
    rows=[]
    for threshold in grid:
        row={'threshold':float(threshold),**score(data,events,indices,fixed|(prob>=threshold),horizon,1)}
        row['passes_gate']=bool(row['precision'] is not None and row['precision']>=gate['min_precision']
            and row['tp']>=gate['min_true_positive_bins'] and row['tp']+row['fp']>=gate['min_alert_bins']
            and row['false_alarm_episodes_per_deployment_day']<=gate['max_false_alarm_episodes_per_day'])
        rows.append(row)
    qualified=[r for r in rows if r['passes_gate']]
    pool=qualified or rows
    key=lambda r:(r['event_recall'] or 0,r['f0_5'] or 0,r['precision'] or 0,r['threshold']) if qualified else (r['f0_5'] or 0,r['precision'] or 0,r['event_recall'] or 0,r['threshold'])
    best=max(pool,key=key)
    return best,rows
