import numpy as np
import pandas as pd
from research.prepare import aggregate_observations
from research_raw_v2.aggregate import aggregate,combine
from research_raw_v2.common import EXTRA,filter_events,FEATURE_SETS

def frame(times,raw,proc=None):
    return pd.DataFrame({'deployment_id':'station','time':times,'depth_raw_mm':raw,
                         'depth_proc_mm':raw if proc is None else proc})

def test_last_age_actual_time_rates():
    f=frame(['2022-06-01T00:01:00Z','2022-06-01T00:03:00Z','2022-06-01T00:04:50Z'],[20,30,60])
    bins,_=aggregate(f);r=bins.iloc[0]
    assert r.last_raw_cm==6 and r.last_raw_age_seconds==10
    assert np.isclose(r.first_to_last_rate_cm_per_min,4/(230/60))
    assert np.isclose(r.last_step_rate_cm_per_min,3/(110/60))
    assert r.bin_span_seconds==230 and r.bin_rate_available==1 and r.bin_valid_count==3

def test_single_sample_has_explicit_unavailable_rate():
    r=aggregate(frame(['2022-06-01T00:04:00Z'],[0]))[0].iloc[0]
    assert r.last_raw_cm==0 and r.bin_valid_count==1
    assert r.bin_rate_available==0 and r.bin_span_seconds==0
    assert r.first_to_last_rate_cm_per_min==0 and r.last_step_rate_cm_per_min==0

def test_identical_duplicates_collapse():
    r=aggregate(frame(['2022-06-01T00:04:00Z']*2,[30,30]))[0].iloc[0]
    assert r.bin_valid_count==1 and r.bin_rate_available==0

def test_conflicting_last_timestamp_invalidates_whole_input_bin():
    f=frame(['2022-06-01T00:01:00Z','2022-06-01T00:04:00Z','2022-06-01T00:04:00Z'],[10,30,50])
    r=aggregate(f)[0].iloc[0]
    assert np.isnan(r.depth_cm) and r[EXTRA].isna().all()

def test_processed_duplicate_conflict_preserves_original_policy():
    f=frame(['2022-06-01T00:04:00Z']*2,[30,30],[20,40])
    r=aggregate(f)[0].iloc[0]
    assert np.isnan(r.last_raw_cm)

def test_invalid_interior_sample_skipped_for_actual_rate():
    f=frame(['2022-06-01T00:01:00Z','2022-06-01T00:02:00Z','2022-06-01T00:04:00Z'],[10,np.nan,40])
    r=aggregate(f)[0].iloc[0]
    assert r.bin_valid_count==2 and r.first_to_last_rate_cm_per_min==1 and r.last_step_rate_cm_per_min==1

def test_negative_depth_clips_to_real_zero():
    f=frame(['2022-06-01T00:01:00Z','2022-06-01T00:04:00Z'],[-10,0])
    r=aggregate(f)[0].iloc[0]
    assert r.last_raw_cm==0 and r.depth_cm==0 and r.bin_rate_available==1

def test_future_values_never_change_past_bin():
    past=frame(['2022-06-01T00:04:00Z'],[20])
    future=frame(['2022-06-01T00:05:01Z'],[999])
    a=aggregate(past)[0];b=aggregate(pd.concat([past,future]))[0]
    np.testing.assert_array_equal(a[EXTRA].to_numpy(),b.iloc[:1][EXTRA].to_numpy())

def test_boundary_reaggregates_raw_not_average_stats():
    a=frame(['2022-06-01T00:01:00Z','2022-06-01T00:02:00Z'],[0,0])
    b=frame(['2022-06-01T00:03:00Z'],[90])
    raw={'a':a,'b':b};bins={k:aggregate(v)[0] for k,v in raw.items()}
    out,report=combine(bins,lambda name:raw[name]);r=out.iloc[0]
    assert report['overlapping_bins']==1 and r.depth_cm==0 and r.last_raw_cm==9
    assert r.bin_valid_count==3 and r.first_to_last_rate_cm_per_min==4.5

def test_original_median_reference_and_final_time_parity():
    f=frame(['2022-06-01T00:01:00Z','2022-06-01T00:04:00Z','2022-06-01T00:09:00Z'],[-3,20,90],[0,15,80])
    a=aggregate(f)[0];b=aggregate_observations(f)[0]
    pd.testing.assert_series_equal(a.depth_cm,b.depth_cm)
    pd.testing.assert_series_equal(a.reference_cm,b.reference_cm)
    pd.testing.assert_series_equal(a.last_observation_at,b.last_observation_at)

def test_strict_gate_removes_current_flood_not_early_credit():
    events={'decision_rows':np.array([[0,1,2,-1,-1,-1],[3,-1,-1,-1,-1,-1]]),
            'split':np.array([2,2]),'onset_ns':np.array([100,200])}
    filtered=filter_events(events,np.array([False,True,True,False]))
    assert len(filtered['split'])==1
    np.testing.assert_array_equal(filtered['decision_rows'][0],[-1,1,2,-1,-1,-1])

def test_feature_sets_keep_all_original_seventeen():
    for name,columns in FEATURE_SETS.items():
        assert columns[:17]==list(range(17)) and len(columns)==len(set(columns))
    assert [len(v) for v in FEATURE_SETS.values()]==[17,19,24,26]
