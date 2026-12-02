import math
from unittest.mock import Mock
import httpx
import pytest
from pydantic import ValidationError
from app.route_ranking import rank_candidates
from app.config import Settings
from app.routing import find_route
from app.schemas import RouteRequest
from test_routing import START, END, DIRECT, DETOUR, response, call, data, warning, settings
from shapely.geometry import box

def c(id,eta,exposure,safe=True):
    return dict(id=id,duration_s=eta,distance_m=1000,warning_exposure_m=exposure,hard_safe=safe)

def test_three_methods_and_inclusive_budget_boundary():
    pool=[c('fast',100,50),c('boundary',220,5),c('slow',220.001,0),c('red',1,0,False)]
    assert rank_candidates(pool,'fastest')[0]['id']=='fast'
    assert rank_candidates(pool,'min_exposure')[0]['id']=='slow'
    result=rank_candidates(pool,'budget',120)
    assert result[0]['id']=='boundary'
    assert result[0]['extra_duration_s_vs_fastest']==120
    assert {r['id'] for r in result}=={'fast','boundary'}
    assert rank_candidates(pool,'budget',0)[0]['id']=='fast'

def test_refusal_ties_and_invalid_values():
    assert rank_candidates([])==[]
    assert rank_candidates([c('red',1,0,False)])==[]
    assert rank_candidates([c('b',100,5),c('a',100,5)])[0]['id']=='a'
    with pytest.raises(ValueError):rank_candidates([c('bad',math.nan,0)])
    for budget in [-1,math.inf,math.nan,True]:
        with pytest.raises(ValueError):rank_candidates([],budget_s=budget)
    with pytest.raises(ValueError):rank_candidates([],policy='unknown')

def test_default_and_invalid_configuration():
    conf=settings()
    assert conf.route_ranking_policy=='budget'
    assert conf.route_detour_budget_seconds==120
    for kw in [dict(route_ranking_policy='unknown'),dict(route_detour_budget_seconds=-1)]:
        with pytest.raises(ValidationError):settings(**kw)

@pytest.mark.parametrize('delay,expected_count,expected_eta',[(120,2,420),(121,1,300)])
def test_runtime_applies_budget_and_explains_reference(delay,expected_count,expected_eta):
    direct,detour=[response(x).json()['features'][0] for x in (DIRECT,DETOUR)]
    direct['properties']['summary']['duration']=300
    detour['properties']['summary']['duration']=300+delay
    snap=data();snap['warning_zones']={'features':[warning('w',box(106.699,10.7695,106.701,10.7705))]}
    client=Mock(post=Mock(return_value=httpx.Response(200,json={'features':[direct,detour]})))
    result=call(client,[snap,snap])
    assert result['duration_s']==expected_eta
    assert result['returned_route_count']==expected_count
    assert result['ranking_policy']=='budget'
    assert result['ranking_parameters']['detour_budget_seconds']==120
    assert result['ranking_parameters']['fastest_admissible_duration_s']==300
    assert all(r['assessment']['extra_duration_s_vs_fastest']<=120 for r in result['routes'])


def test_depth_weighted_and_vehicle_clearance_tradeoff_inside_budget():
    # Deeper warning (19cm) yields higher depth_weighted_exposure_m than shallower (11cm) inside 120s budget.
    north = response([START, [106.69, 10.772], [106.71, 10.772], END]).json()['features'][0]
    south = response([START, [106.69, 10.768], [106.71, 10.768], END]).json()['features'][0]
    north['properties']['summary']['duration'] = 330
    south['properties']['summary']['duration'] = 300
    shallow = warning('w-shallow', box(106.699, 10.7715, 106.701, 10.7725))
    shallow['properties']['water_depth_cm'] = 11.0
    deep = warning('w-deep', box(106.699, 10.7675, 106.701, 10.7685))
    deep['properties']['water_depth_cm'] = 19.0
    snap = data()
    snap['warning_zones'] = {'features': [shallow, deep]}
    client = Mock(post=Mock(return_value=httpx.Response(200, json={'features': [south, north]})))
    result = call(client, [snap, snap])
    first, second = result['routes']
    assert first['assessment']['warning_stations'][0]['station_id'] == 'w-shallow'
    assert first['assessment']['depth_weighted_exposure_m'] < second['assessment']['depth_weighted_exposure_m']
    assert first['assessment']['extra_duration_s_vs_fastest'] == 30


def test_vehicle_sensitivity_changes_clearance_choice_without_minmax_cancellation():
    # Close route passes ~11m from warning zone (300s); wide route passes ~80m away (322s, within 120s budget).
    # Car prefers faster near route (~24.1s clearance penalty > +22s detour? Wait: ~24.08 - 6.06 = 18.02s diff < 22s),
    # while pedestrian (1.30x) gets 23.42s clearance gain > 22s detour and switches to the wide route!
    close = response().json()['features'][0]
    far = response([START, [START[0], START[1] + 0.00062], [END[0], END[1] + 0.00062], END]).json()['features'][0]
    close['properties']['summary']['duration'] = 300
    far['properties']['summary']['duration'] = 322
    snap = data()
    snap['warning_zones'] = {'features': [warning('w1', box(106.699, 10.7698, 106.701, 10.7699))]}

    choices = {}
    for vehicle in ('car', 'pedestrian'):
        req = RouteRequest(
            start={'longitude': START[0], 'latitude': START[1]},
            end={'longitude': END[0], 'latitude': END[1]},
            vehicle=vehicle,
        )
        client = Mock(post=Mock(return_value=httpx.Response(200, json={'features': [close, far]})))
        res = find_route(req, settings(), Mock(return_value=snap), client)
        choices[vehicle] = res['routes'][0]['duration_s']

    assert choices['car'] == 300
    assert choices['pedestrian'] == 322


def test_connector_leg_counts_warning_exposure_and_no_overlap_double_counting():
    # Main route starts slightly right of START; access connector from START crosses an overlapping pair of warning zones.
    snapped_line = response([[106.6902, 10.77], END]).json()['features'][0]
    z_deep = warning('z-deep', box(106.69002, 10.7699, 106.69015, 10.7701))
    z_deep['properties']['water_depth_cm'] = 19.0
    z_shallow = warning('z-shallow', box(106.69002, 10.7699, 106.69015, 10.7701))
    z_shallow['properties']['water_depth_cm'] = 11.0
    snap_single = data()
    snap_single['warning_zones'] = {'features': [z_deep]}
    snap_overlap = data()
    snap_overlap['warning_zones'] = {'features': [z_deep, z_shallow]}

    res_single = call(Mock(post=Mock(return_value=httpx.Response(200, json={'features': [snapped_line]}))), [snap_single, snap_single])
    res_overlap = call(Mock(post=Mock(return_value=httpx.Response(200, json={'features': [snapped_line]}))), [snap_overlap, snap_overlap])
    assert res_single['routes'][0]['assessment']['warning_exposure_m'] > 0
    assert res_overlap['routes'][0]['assessment']['warning_exposure_m'] == res_single['routes'][0]['assessment']['warning_exposure_m']
    assert res_overlap['routes'][0]['assessment']['depth_weighted_exposure_m'] == res_single['routes'][0]['assessment']['depth_weighted_exposure_m']


def test_budget_cap_still_enforced_over_clearance_and_invalid_optional_metrics():
    # Route exceeding 120s budget is excluded even with zero clearance risk.
    near = dict(c('near', 100, 0), depth_weighted_exposure_m=0.0, clearance_risk=0.9)
    far_over = dict(c('far_over', 221, 0), depth_weighted_exposure_m=0.0, clearance_risk=0.0)
    assert rank_candidates([near, far_over], 'budget', 120)[0]['id'] == 'near'
    with pytest.raises(ValueError):
        rank_candidates([dict(c('bad', 100, 0), clearance_risk=-0.1)])
    with pytest.raises(ValueError):
        rank_candidates([], clearance_penalty_s=-1)
    with pytest.raises(ValueError):
        rank_candidates([], vehicle_sensitivity=0)
