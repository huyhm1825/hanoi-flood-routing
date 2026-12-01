import numpy as np
import pytest
from research.events import STEP_NS, episode_metrics


def test_lead_uses_decision_time_and_keeps_late_and_missed_separate():
    wet = [0,1,1,1,1,0,0,1,1,0]
    alarms = [0,0,0,0,1,0,0,0,0,0]
    summary, events = episode_metrics(np.arange(10) * STEP_NS, wet, alarms, ['A'] * 10)
    assert events[0]['lead_minutes'] == -5
    assert events[0]['category'] == 'late'
    assert events[1]['category'] == 'missed'
    assert summary['late'] == 1 and summary['missed'] == 1
    assert summary['event_recall_known_onset'] == .5


def test_missing_history_censors_onset_and_gaps_split_false_episodes():
    times = np.array([0,1,3,4,5,7,8]) * STEP_NS
    summary, events = episode_metrics(times, [0,0,1,1,0,0,0], [1,1,1,0,0,1,1], ['A'] * 7)
    assert events[0]['category'] == 'censored_onset' and events[0]['lead_minutes'] is None
    assert summary['episodes_known_onset'] == 0
    assert summary['false_alarm_episodes'] == 2
    assert summary['valid_deployment_days'] == pytest.approx(35/1440)


def test_alarm_for_dry_target_cannot_claim_an_event():
    summary, events = episode_metrics(np.arange(5)*STEP_NS, [0,1,1,0,0], [1,0,0,1,0], ['A']*5)
    assert summary['missed'] == 1
    assert summary['false_alarm_episodes'] == 2


def test_station_boundary_and_duplicates():
    summary, records = episode_metrics([0,STEP_NS,0,STEP_NS], [0,1,0,1], [0,1,0,1], ['A','A','B','B'])
    assert summary['early'] == 2
    assert all(r['lead_minutes'] == 10 for r in records)
    with pytest.raises(ValueError, match='Duplicate'):
        episode_metrics([0,0], [1,1], [1,1], ['A','A'])
