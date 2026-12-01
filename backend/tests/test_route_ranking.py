import math
from unittest.mock import Mock
import httpx
import pytest
from pydantic import ValidationError
from app.route_ranking import rank_candidates
from app.config import Settings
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
