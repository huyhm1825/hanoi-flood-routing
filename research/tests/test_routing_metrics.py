import pytest
from shapely.geometry import LineString, mapping
from research.routing_metrics import assess_candidates, disk, select_policy


def candidate(name, eta, exposure, clearance=0, safe=True):
    return {'id':name,'duration_s':eta,'distance_m':1000,'warning_exposure_m':exposure,
            'warning_clearance_m':clearance,'hard_safe':safe}


def test_budget_includes_boundary_and_is_different_from_v3_eta_tie():
    values = [candidate('fast',100,50), candidate('boundary',160,5), candidate('slow',161,0,50)]
    assert select_policy(values,'budget60')['id'] == 'boundary'
    assert select_policy(values,'budget120')['id'] == 'slow'
    assert select_policy(values,'v3')['id'] == 'slow'
    values.append(candidate('unsafe',1,0,100,safe=False))
    assert select_policy(values,'fastest')['id'] == 'fast'


def test_v3_clearance_cap_and_eta_anchor():
    values = [candidate('a',100,0,5), candidate('b',159,0,49), candidate('c',218,0,50)]
    assert select_policy(values,'v3')['id'] == 'b'
    assert select_policy([candidate('a',100,0,51),candidate('b',150,0,200)], 'v3')['id'] == 'a'
    assert select_policy([], 'fastest') is None


def test_overlap_exposure_is_union_and_snap_connector_cannot_cross_red():
    start, end = [105.77,20.98], [105.772,20.98]
    line = mapping(LineString([start,end]))
    values = [{'id':'a','geometry':line,'distance_m':210,'duration_s':30}]
    amber = disk([105.771,20.98],30)
    single = assess_candidates(values,start,end,[],[amber])[0]
    overlap = assess_candidates(values,start,end,[],[amber,amber])[0]
    assert single['warning_exposure_m'] == overlap['warning_exposure_m']
    assert 59 < single['warning_exposure_m'] < 61
    # Router snaps past an excluded origin; the connector still makes it unsafe.
    snapped = [{'id':'b','geometry':mapping(LineString([[105.7703,20.98],end])),'distance_m':180,'duration_s':30}]
    assert assess_candidates(snapped,start,end,[disk(start,10)],[])[0]['hard_safe'] is False


def test_reassessing_changed_snapshot_invalidates_previous_choice():
    start, end = [105.77,20.98], [105.772,20.98]
    values = [{'id':'a','geometry':mapping(LineString([start,end])),'distance_m':210,'duration_s':30}]
    assert select_policy(assess_candidates(values,start,end,[],[]),'budget60') is not None
    assert select_policy(assess_candidates(values,start,end,[disk([105.771,20.98],20)],[]),'budget60') is None
