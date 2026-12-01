import numpy as np
import pandas as pd
import pytest
from research_pluvial.common import HERE,read,STEP_NS
from research_pluvial.prepare import build
from research_pluvial.evaluation import event_metrics,sweep

def frame():
    return pd.DataFrame({'deployment_id':'station','bin_end':pd.date_range('2022-06-01',periods=40,freq='5min',tz='UTC'),
        'depth_cm':np.zeros(40),'reference_cm':np.zeros(40)})

def test_within_window_not_endpoint_relabel():
    f=frame();f.loc[12,'reference_cm']=15
    d,e,_=build(f,read(HERE/'protocol.json'))
    i=np.flatnonzero(d['decision_ns']==f.loc[11,'bin_end'].value)[0]
    assert d['risk'][i,0]==1 and d['future_reference'][i,1]==0
    assert d['reference_now'][i]==0

def test_all_future_bins_required_even_when_endpoints_valid():
    f=frame();f.loc[12,'reference_cm']=np.nan
    d,_,_=build(f,read(HERE/'protocol.json'))
    assert f.loc[11,'bin_end'].value not in d['decision_ns']

def test_current_raw_threshold_gate_preserves_zero():
    f=frame();f.loc[10,'depth_cm']=10
    d,_,_=build(f,read(HERE/'protocol.json'))
    assert f.loc[10,'bin_end'].value not in d['decision_ns']
    assert f.loc[9,'bin_end'].value in d['decision_ns']

def test_offline_current_reference_not_runtime_gate_or_input():
    f=frame();d0,_,_=build(f,read(HERE/'protocol.json'))
    f.loc[12,'reference_cm']=20
    d1,_,_=build(f,read(HERE/'protocol.json'))
    np.testing.assert_array_equal(d0['X'],d1['X'])
    assert f.loc[12,'bin_end'].value in d1['decision_ns']

def test_event_credit_stops_at_earlier_wet_excursion():
    f=frame();f.loc[[10,12],'reference_cm']=15
    d,e,_=build(f,read(HERE/'protocol.json'))
    row=e['decision_rows'][e['onset_ns']==f.loc[12,'bin_end'].value][0]
    assert row[0]>=0 and (row[1:]==-1).all()

def test_future_raw_changes_do_not_modify_past_features():
    f=frame();d0,_,_=build(f,read(HERE/'protocol.json'))
    f.loc[20:,'depth_cm']=9
    d1,_,_=build(f,read(HERE/'protocol.json'))
    end=f.loc[19,'bin_end'].value
    np.testing.assert_array_equal(d0['X'][d0['decision_ns']<=end],d1['X'][d1['decision_ns']<=end])

def test_event_lead_and_unknown_rows():
    events={'decision_rows':np.array([[0,1,-1,-1,-1,-1],[2,-1,-1,-1,-1,-1]]),'split':np.array([1,1])}
    s=event_metrics(events,np.array([False,True,False]),10,1)
    assert s['detected_onsets']==1 and s['median_nominal_lead_detected_min']==10

def test_invalid_probability_rejected():
    with pytest.raises(ValueError):
        sweep({}, {}, np.array([0]), np.array([np.nan]),10,[.5],{})

def test_embargo_counts_longest_future():
    f=frame();f['bin_end']=pd.date_range('2022-12-30T22:00Z',periods=40,freq='5min')
    d,_,_=build(f,read(HERE/'protocol.json'))
    assert (d['decision_ns']+6*STEP_NS<pd.Timestamp('2022-12-31T00:00Z').value).all()
