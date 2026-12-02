import sys
from pathlib import Path
import json
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from shapely.geometry import shape
from app.config import Settings
from app.routing import _rank_routes
from app.schemas import RouteRequest
from research_route_comparison.run import measure,select
from research_route_comparison.scenarios import controlled_cases

PROTOCOL=json.loads(Path(__file__).with_name('protocol.json').read_text())
CASES=list(controlled_cases(PROTOCOL))


@pytest.mark.parametrize('case',CASES,ids=lambda c:c['case_id'])
def test_combined_benchmark_matches_live_ranking(case):
    factor=PROTOCOL['vehicle_sensitivity'][case['vehicle']]
    pool=measure(case,factor=factor)
    expected=select('budget_depth_clearance_v2',pool,PROTOCOL,factor)
    original={c['id']:c for c in case['candidates']}
    safe=[c for c in pool if c['hard_safe']]
    trips=[(shape(original[c['id']]['geometry']),c['distance_m'],c['duration_s'],[]) for c in safe]
    request=RouteRequest(start={'longitude':case['start'][0],'latitude':case['start'][1]},end={'longitude':case['end'][0],'latitude':case['end'][1]},vehicle=case['vehicle'])
    conf=Settings(_env_file=None,db_password='test',mqtt_password='test',mqtt_enabled=False)
    actual=_rank_routes(trips,request,{'warning_zones':{'features':case['warning_features']}},1,conf)
    assert bool(actual)==bool(expected)
    if actual:
        assert shape(actual[0]['route']['geometry']).equals(shape(original[expected[0]['id']]['geometry']))
        assert actual[0]['assessment']['depth_weighted_exposure_m']==pytest.approx(expected[0]['depth_weighted_exposure_m'])
        assert actual[0]['assessment']['extra_duration_s_vs_fastest']<=120


def test_comparison_retains_an_unfavorable_tradeoff_instead_of_forcing_a_winner():
    case=next(c for c in CASES if c['scenario']=='cap_small_gain' and c['vehicle']=='car')
    pool=measure(case)
    baseline=select('budget_exposure_v1',pool,PROTOCOL)[0]
    group=select('group_minmax_shared_v1',pool,PROTOCOL)[0]
    combined=select('budget_depth_clearance_v2',pool,PROTOCOL)[0]
    assert group['warning_exposure_m']<combined['warning_exposure_m']
    assert group['duration_s']-baseline['duration_s']==300
    assert combined['id']==baseline['id']


def test_all_methods_refuse_a_pool_with_only_red_intersections():
    case=next(c for c in CASES if c['scenario']=='all_blocked')
    for method in PROTOCOL['methods']:
        assert select(method,measure(case),PROTOCOL)==[]
