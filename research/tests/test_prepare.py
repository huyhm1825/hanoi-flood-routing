import numpy as np
import pandas as pd

from research.common import read_protocol
from research.prepare import aggregate_observations, assign_splits, features_from_history, windows_for_deployment


def observations(times, raw, processed=None):
    return pd.DataFrame({'deployment_id': 'station', 'time': times,
                         'depth_raw_mm': raw, 'depth_proc_mm': raw if processed is None else processed})


def test_month_boundary_recomputes_raw_median_and_preserves_last_reference():
    from research.prepare import combine_monthly_bins
    sources = {
        'jan': observations(['2022-01-31T23:56:00Z', '2022-01-31T23:57:00Z', '2022-01-31T23:58:00Z'], [0,0,90]),
        'feb': observations(['2022-02-01T00:00:00Z'], [100]),
    }
    frames = {name: aggregate_observations(raw)[0] for name, raw in sources.items()}
    merged, report = combine_monthly_bins(frames, sources.__getitem__)
    assert len(merged) == 1 and merged['depth_cm'].iloc[0] == 4.5
    assert merged['reference_cm'].iloc[0] == 10 and merged['observations'].iloc[0] == 4
    assert report['cross_file_overlapping_bins'] == 1


def test_conflicting_duplicate_across_files_invalidates_boundary():
    from research.prepare import combine_monthly_bins
    sources = {name: observations(['2022-02-01T00:00:00Z'], [value]) for name, value in [('a',10),('b',20)]}
    merged, report = combine_monthly_bins({n: aggregate_observations(r)[0] for n,r in sources.items()}, sources.__getitem__)
    assert np.isnan(merged['depth_cm'].iloc[0]) and np.isnan(merged['reference_cm'].iloc[0])
    assert report['boundary_reaggregation']['conflicting_timestamps'] == 1


def test_right_closed_bins_and_final_invalid_raw_and_reference():
    frame = observations(['2022-01-01T00:00:00Z','2022-01-01T00:01:00Z','2022-01-01T00:05:00Z',
                          '2022-01-01T00:06:00Z','2022-01-01T00:09:00Z'], [10, 30, 50, 80, None], [10, 40, 90, 80, 100])
    bins, stats = aggregate_observations(frame)
    assert bins['depth_cm'].iloc[0] == 1
    assert bins['depth_cm'].iloc[1] == 4
    assert bins['reference_cm'].iloc[1] == 9  # Final, not mean/median.
    assert np.isnan(bins['depth_cm'].iloc[2])
    assert bins['reference_cm'].iloc[2] == 10
    assert stats['invalid_input_bins'] == 1


def test_zero_negative_missing_and_conflicting_duplicate():
    frame = observations(['2022-01-01T00:01:00Z','2022-01-01T00:02:00Z','2022-01-01T00:05:00Z',
                          '2022-01-01T00:05:00Z'], [-10, 0, 10, 20])
    bins, stats = aggregate_observations(frame)
    assert stats['negative_raw_clipped_rows'] == 1
    assert stats['conflicting_timestamps'] == 1
    assert np.isnan(bins['depth_cm'].iloc[0]) and np.isnan(bins['reference_cm'].iloc[0])


def test_identical_duplicate_is_not_double_counted():
    bins, stats = aggregate_observations(observations(['2022-01-01T00:05:00Z'] * 2, [0, 0]))
    assert stats['duplicate_rows_removed'] == 1
    assert bins['observations'].iloc[0] == 1 and bins['depth_cm'].iloc[0] == 0


def test_window_target_and_future_input_causality():
    times = pd.date_range('2022-05-01', periods=12, freq='5min', tz='UTC')
    base = observations(times.astype(str), np.arange(12) * 10)
    bins, _ = aggregate_observations(base)
    windows, stats = windows_for_deployment(bins, read_protocol())
    assert stats['retained_windows'] == 5
    np.testing.assert_array_equal(windows['X'][0, :6], [5, 4, 3, 2, 1, 0])
    assert windows['y'][0] == 7
    changed = base.copy()
    changed.loc[changed.index >= 6, 'depth_raw_mm'] = 9990
    other, _ = windows_for_deployment(aggregate_observations(changed)[0], read_protocol())
    np.testing.assert_array_equal(windows['X'][0], other['X'][0])
    assert other['y'][0] == windows['y'][0]


def test_missing_time_never_turns_into_previous_row_lag():
    times = pd.date_range('2022-05-01', periods=12, freq='5min', tz='UTC')
    frame = observations(times.astype(str), np.arange(12) * 10).drop(index=4)
    windows, stats = windows_for_deployment(aggregate_observations(frame)[0], read_protocol())
    assert stats['retained_windows'] == 0


def test_exact_rates_and_statistics_contract():
    X = features_from_history([[25,20,15,10,5,0], [0,0,0,0,0,0]])
    assert X.shape == (2,17)
    np.testing.assert_allclose(X[0,6:11], 1)
    assert X[0,11] == 0 and X[0,12] == 12.5 and X[0,16] == 25
    np.testing.assert_array_equal(X[1], np.zeros(17))


def test_split_embargo_covers_entire_history_and_future():
    times = pd.to_datetime(['2022-12-30T23:45:00Z','2022-12-30T23:50:00Z',
                            '2023-01-02T00:25:00Z','2023-01-02T00:30:00Z',
                            '2023-07-02T00:30:00Z'], utc=True)
    np.testing.assert_array_equal(assign_splits(times, 'new_sensor', read_protocol()), [0,-1,-1,1,2])
    assert assign_splits(times[-1:], 'daily_new_falcon', read_protocol())[0] == 3
