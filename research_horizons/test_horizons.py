import numpy as np
import pandas as pd
import pytest
from research_v3.prepare import windows_for_deployment
from research_horizons.common import HORIZONS, HERE, read, STEP_NS
from research_horizons.prepare import shared_onsets
from research_horizons.train import prediction, onset_metrics, false_alarm_episodes

def bins():
    times = pd.date_range('2022-06-01', periods=30, freq='5min', tz='UTC')
    return pd.DataFrame({'deployment_id': 'test', 'bin_end': times,
                         'depth_cm': np.arange(30.), 'reference_cm': np.arange(30.)})

def test_true_horizons_same_row_not_relabeling():
    data, _ = windows_for_deployment(bins(), read(HERE / 'protocol.json'))
    np.testing.assert_array_equal(data['y'][0], [6, 7, 8, 11])
    assert data['X'][0, 0] == 5
    assert len(data['X']) == 19

def test_missing_target_excludes_all_horizons_and_no_interpolation():
    frame = bins()
    frame.loc[7, 'reference_cm'] = np.nan
    data, report = windows_for_deployment(frame, read(HERE / 'protocol.json'))
    assert frame.loc[5, 'bin_end'].value not in data['decision_ns']
    assert report['coverage']['train']['paired_eligible'] < report['coverage']['train']['individually_eligible']['30']

def test_same_known_onset_for_all_horizons():
    frame = bins()
    frame['depth_cm'] = 0.
    frame['reference_cm'] = np.where(np.arange(len(frame)) >= 12, 15., 0.)
    data, _ = windows_for_deployment(frame, read(HERE / 'protocol.json'))
    rows, report = shared_onsets(frame, data)
    assert report == {'known_onsets': 1, 'shared_onsets': 1}
    np.testing.assert_array_equal(data['decision_ns'][rows[0]] + np.asarray(HORIZONS) * 60_000_000_000,
                                  np.full(4, frame.loc[12, 'bin_end'].value))

def test_unknown_onset_after_gap_not_credited():
    frame = bins()
    frame['depth_cm'] = 0.
    frame['reference_cm'] = np.where(np.arange(len(frame)) >= 12, 15., 0.)
    frame.loc[11, 'reference_cm'] = np.nan
    data, _ = windows_for_deployment(frame, read(HERE / 'protocol.json'))
    rows, report = shared_onsets(frame, data)
    assert len(rows) == 0 and report['known_onsets'] == 0

def test_split_embargo_uses_max_30_for_all():
    frame = bins()
    frame['bin_end'] = pd.date_range('2022-12-30T22:00:00Z', periods=30, freq='5min')
    data, _ = windows_for_deployment(frame, read(HERE / 'protocol.json'))
    assert (data['decision_ns'] + 30 * 60_000_000_000 < pd.Timestamp('2022-12-31T00:00:00Z').value).all()

def test_already_wet_is_not_early_warning():
    X = np.zeros((8, 17), dtype=np.float32)
    X[0, 0] = 20
    rows = np.array([[0, 1, 2, 3], [4, 5, 6, 7]])
    report = onset_metrics({'X': X}, rows, 0, np.ones(8, dtype=bool))
    assert report['hit_at_nominal_lead'] == 2
    assert report['hit_while_current_raw_dry'] == 1
    assert report['shared_onsets_raw_dry_all_horizons'] == 1
    assert report['hit_on_shared_all_dry'] == 1

def test_false_alert_episodes_split_at_time_gap_and_station():
    report = false_alarm_episodes(np.array([0, STEP_NS, 3 * STEP_NS, 0]),
        np.array([0, 0, 0, 1]), np.ones(4, bool), np.zeros(4, bool))
    assert report['false_alarm_episodes'] == 3

def test_forecast_horizon_and_delta_contract():
    class Model:
        def predict(self, X):
            return np.array([-4.])
    X = np.zeros((1, 17), dtype=np.float32)
    X[0, 0], X[0, 7] = 5, 2
    assert prediction(None, X, 10, 'linear10')[0] == 25
    assert prediction(None, X, 30, 'linear10')[0] == 65
    assert prediction(Model(), X, 15, 'xgb_l1_delta')[0] == 1
    X[0, 0] = 0
    assert prediction(Model(), X, 5, 'xgb_l1_delta')[0] == 0
    with pytest.raises(ValueError):
        prediction(None, X, 20, 'persistence')
