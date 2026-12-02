from unittest.mock import Mock
import httpx
import pytest
from shapely.geometry import box
from app.route_ranking import rank_candidates
from test_routing import START, END, response, call, data, warning


def pair_case(zone):
    near=response().json()['features'][0]
    far=response([START,[START[0],START[1]+0.00062],[END[0],END[1]+0.00062],END]).json()['features'][0]
    near['properties']['summary']['duration']=300
    far['properties']['summary']['duration']=340
    snapshot=data();snapshot['warning_zones']={'features':[zone]}
    result=call(Mock(post=Mock(return_value=httpx.Response(200,json={'features':[near,far]}))),[snapshot,snapshot])
    return result


def test_tiny_real_intersection_is_not_rounded_to_dry_before_selection():
    zone=warning('tiny',box(106.69999991,10.7699,106.70000009,10.7701))
    zone['properties']['water_depth_cm']=11
    result=pair_case(zone)
    assert result['duration_s']==340
    crossing=next(r for r in result['routes'] if r['duration_s']==300)
    assert 0 < crossing['assessment']['warning_exposure_m'] < 0.05
    assert 0 < crossing['assessment']['depth_weighted_exposure_m'] < 0.005
    assert crossing['assessment']['warning_intersects'] is True
    assert result['routes'][0]['assessment']['warning_intersects'] is False


def test_boundary_contact_is_distinguished_from_no_intersection():
    # The fast route touches the top edge; the alternative stays north of it.
    zone=warning('boundary',box(106.699,10.7699,106.701,10.77))
    result=pair_case(zone)
    assert result['duration_s']==340
    assert result['routes'][1]['assessment']['warning_intersects'] is True


def test_effective_cost_is_not_rounded_before_tie_breaking():
    base=dict(duration_s=300,distance_m=1000,warning_exposure_m=0,hard_safe=True,depth_weighted_exposure_m=0)
    # Both costs round to the same 4 decimals; the second has genuinely lower proximity cost.
    candidates=[dict(base,id='a',clearance_risk=0.5000002),dict(base,id='b',clearance_risk=0.5000001)]
    assert rank_candidates(candidates)[0]['id']=='b'


def test_response_identifies_method_and_precision():
    result=pair_case(warning('nearby',box(106.699,10.7698,106.701,10.7699)))
    assert result['ranking_version']=='budget_depth_clearance_v2'
    assert result['ranking_parameters']['selection_precision']=='full_precision'
    assert result['ranking_parameters']['reference']=='fastest_admissible_candidate_before_display_limit'
    assert result['ranking_parameters']['parameters_calibrated'] is False


@pytest.mark.parametrize('risk',[1.00001,float('nan'),float('inf'),True,-0.1])
def test_rejects_invalid_risk_values(risk):
    with pytest.raises(ValueError):
        rank_candidates([dict(id='bad',duration_s=300,distance_m=1000,warning_exposure_m=0,hard_safe=True,clearance_risk=risk)])
