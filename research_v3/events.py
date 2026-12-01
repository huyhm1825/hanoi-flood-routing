"""Five-minute episode coverage; horizon is explicit and never hard-coded to 10."""
import numpy as np

STEP_NS = 5 * 60 * 1_000_000_000


def episode_metrics(decision_ns, labels, alerts, deployments, horizon_minutes):
    if horizon_minutes not in (15, 30):
        raise ValueError('Expected v3 horizon 15 or 30')
    times = np.asarray(decision_ns, dtype=np.int64)
    labels, alerts, deployments = np.asarray(labels), np.asarray(alerts), np.asarray(deployments)
    if any(a.ndim != 1 or len(a) != len(times) for a in (times, labels, alerts, deployments)):
        raise ValueError('Episode arrays must be aligned one-dimensional arrays')
    if not np.isin(labels, [0,1]).all() or not np.isin(alerts, [0,1]).all():
        raise ValueError('Binary labels/alerts required')
    labels, alerts = labels.astype(bool), alerts.astype(bool)
    shift = horizon_minutes * 60 * 1_000_000_000
    records, false_episodes = [], 0
    for deployment in np.unique(deployments):
        idx = np.flatnonzero(deployments == deployment)
        idx = idx[np.argsort(times[idx], kind='stable')]
        t, wet, alarm = times[idx] + shift, labels[idx], alerts[idx]
        if len(t)>1 and (np.diff(t)<=0).any():
            raise ValueError('Duplicate decisions')
        false = alarm & ~wet
        false_episodes += int(np.sum(false & ~np.r_[False, false[:-1] & (np.diff(t)==STEP_NS)]))
        i = 0
        while i < len(t):
            if not wet[i]:
                i += 1
                continue
            end = i+1
            while end<len(t) and wet[end] and t[end]-t[end-1]==STEP_NS:
                end += 1
            known = i>0 and not wet[i-1] and t[i]-t[i-1]==STEP_NS
            end_known = end<len(t) and not wet[end] and t[end]-t[end-1]==STEP_NS
            hits = np.flatnonzero(alarm[i:end])+i
            first = int(t[hits[0]]-shift) if len(hits) else None
            lead = (int(t[i])-first)/60e9 if first is not None and known else None
            category = 'censored_onset' if not known else 'missed' if first is None else 'early' if lead>0 else 'at_onset' if lead==0 else 'late'
            records.append({'deployment':str(deployment),'onset_bin_end_ns':int(t[i]),'end_bin_end_ns':int(t[end-1]),
                            'positive_bins':end-i,'onset_known':bool(known),'end_known':bool(end_known),
                            'first_correct_alarm_decision_ns':first,'lead_minutes':lead,'category':category,'detected':bool(len(hits))})
            i=end
    known = [r for r in records if r['onset_known']]
    leads = [r['lead_minutes'] for r in known if r['detected']]
    coverage=len(times)*5/1440
    summary={'horizon_minutes':horizon_minutes,'episodes_all':len(records),'episodes_known_onset':len(known),
             'episodes_censored_onset':len(records)-len(known),
             **{category:sum(r['category']==category for r in known) for category in ('early','at_onset','late','missed')},
             'detected_known_onset':sum(r['detected'] for r in known),
             'event_recall_known_onset':sum(r['detected'] for r in known)/len(known) if known else None,
             'median_lead_minutes_among_detected_known_onset':float(np.median(leads)) if leads else None,
             'false_alarm_episodes':false_episodes,'valid_deployment_days':coverage,
             'false_alarm_episodes_per_deployment_day':false_episodes/coverage if coverage else None,
             'onset_resolution_minutes':5}
    return summary,records
