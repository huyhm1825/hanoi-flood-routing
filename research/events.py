"""Episode metrics on valid five-minute coverage, with explicit censored onsets."""
import numpy as np

STEP_NS = 5 * 60 * 1_000_000_000
HORIZON_NS = 10 * 60 * 1_000_000_000


def episode_metrics(decision_ns, labels, alerts, deployments):
    times = np.asarray(decision_ns, dtype=np.int64)
    labels, alerts, deployments = np.asarray(labels, bool), np.asarray(alerts, bool), np.asarray(deployments)
    if any(len(a) != len(times) for a in (labels, alerts, deployments)):
        raise ValueError('Episode arrays must align')
    records, false_episodes = [], 0
    for deployment in np.unique(deployments):
        indices = np.flatnonzero(deployments == deployment)
        indices = indices[np.argsort(times[indices], kind='stable')]
        t, wet, alarm = times[indices] + HORIZON_NS, labels[indices], alerts[indices]
        if len(t) > 1 and (np.diff(t) <= 0).any():
            raise ValueError('Duplicate decisions for a deployment')
        false = alarm & ~wet
        false_episodes += int(np.sum(false & ~np.r_[False, false[:-1] & (np.diff(t) == STEP_NS)]))
        i = 0
        while i < len(t):
            if not wet[i]:
                i += 1
                continue
            end = i + 1
            while end < len(t) and wet[end] and t[end] - t[end - 1] == STEP_NS:
                end += 1
            onset_known = i > 0 and not wet[i - 1] and t[i] - t[i - 1] == STEP_NS
            end_known = end < len(t) and not wet[end] and t[end] - t[end - 1] == STEP_NS
            # Count alarms whose forecast target belongs to this episode only.
            # An unrelated alarm for a dry future bin cannot earn event credit.
            hits = np.flatnonzero(alarm[i:end]) + i
            first = int(t[hits[0]] - HORIZON_NS) if len(hits) else None
            lead = (int(t[i]) - first) / 60e9 if first is not None and onset_known else None
            category = ('censored_onset' if not onset_known else 'missed' if first is None
                        else 'early' if lead > 0 else 'at_onset' if lead == 0 else 'late')
            records.append({'deployment': str(deployment), 'onset_bin_end_ns': int(t[i]),
                            'end_bin_end_ns': int(t[end - 1]), 'positive_bins': end - i,
                            'onset_known': bool(onset_known), 'end_known': bool(end_known),
                            'first_correct_alarm_decision_ns': first, 'lead_minutes': lead,
                            'category': category, 'detected': bool(len(hits))})
            i = end
    known = [r for r in records if r['onset_known']]
    leads = [r['lead_minutes'] for r in known if r['detected']]
    coverage = len(times) * 5 / 1440
    summary = {'episodes_all': len(records), 'episodes_known_onset': len(known),
               'episodes_censored_onset': len(records) - len(known),
               **{category: sum(r['category'] == category for r in known)
                  for category in ('early', 'at_onset', 'late', 'missed')},
               'detected_known_onset': sum(r['detected'] for r in known),
               'event_recall_known_onset': sum(r['detected'] for r in known) / len(known) if known else None,
               'median_lead_minutes_among_detected_known_onset': float(np.median(leads)) if leads else None,
               'false_alarm_episodes': false_episodes, 'valid_deployment_days': coverage,
               'false_alarm_episodes_per_deployment_day': false_episodes / coverage if coverage else None,
               'onset_resolution_minutes': 5}
    return summary, records
