from datetime import datetime,timedelta,timezone
from contextlib import nullcontext
from types import SimpleNamespace
import copy
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.junctions import catalog,JunctionRequest,demo_stations,build_junction,point_status,create_junction_router

NOW=datetime(2026,11,28,tzinfo=timezone.utc)
def site():return catalog()['junctions'][1]
def request(**kw):return JunctionRequest(junction_id=site()['id'],**kw)

def test_catalog_has_five_major_junctions_twenty_direction_pairs():
    assert len(catalog()['junctions'])==5
    assert sum(len(j['branches']) for j in catalog()['junctions'])==20
    assert all(b['outbound']['length_m']>500 and b['inbound']['length_m']>500 for j in catalog()['junctions'] for b in j['branches'])

def test_two_points_per_branch_and_three_public_levels():
    s=demo_stations(site(),'mixed');before=copy.deepcopy(s)
    result=build_junction(site(),request(),s,NOW)
    assert s==before and not result['saved_to_database']
    assert all(len(b['points'])==2 for b in result['branches'])
    assert {p['level'] for b in result['branches'] for p in b['points']}=={0,1,2}
    assert not result['unmapped_station_ids']

def test_approach_excludes_behind_but_junction_warning_visible():
    s=demo_stations(site(),'flooded')
    s.append({**s[0],'id':'center','longitude':site()['center'][0],'latitude':site()['center'][1]})
    result=build_junction(site(),request(approach_id='arm-1'),s,NOW)
    assert len(result['branches'])==3 and all(b['id']!='arm-1' for b in result['branches'])
    assert result['at_junction']['level']==2

def test_stale_is_connection_state_not_fourth_hazard_or_normal():
    result=build_junction(site(),request(),demo_stations(site(),'stale'),NOW)
    assert all(b['level'] is None and b['connection']=='stale_or_missing' for b in result['branches'])

def test_unmapped_is_not_green():
    s=demo_stations(site(),'normal');s[0]['longitude']=106
    r=build_junction(site(),request(),s[:1],NOW)
    assert r['unmapped_station_ids']==[s[0]['id']]
    assert all(b['level'] is None and b['connection']=='unmapped' for b in r['branches'])

def test_current_zero_prediction_gate_and_station_threshold():
    s=demo_stations(site(),'risk')[0];s['water_depth_cm']=0
    assert point_status(s,'presentation',NOW)['level']==1
    s['prediction_status']='warming_up'
    assert point_status(s,'presentation',NOW)['level']==0
    s['prediction_status']='ready';s['warning_threshold_cm']=30
    assert point_status(s,'presentation',NOW)['level']==0
    s['water_depth_cm']=30
    assert point_status(s,'presentation',NOW)['level']==2

def test_already_flooded_not_labelled_as_only_future_risk():
    status=point_status(demo_stations(site(),'flooded')[0],'presentation',NOW)
    assert status['level']==2 and status['risk_horizons_minutes']==[]

@pytest.mark.parametrize('age',[61,-10])
def test_real_timestamp_stale_or_future(age):
    s=demo_stations(site(),'normal')[0];s['measured_at']=NOW-timedelta(seconds=age)
    assert point_status(s,'real',NOW)['level'] is None

def test_route_read_only_and_invalid_input(monkeypatch):
    monkeypatch.setattr('app.junctions.selected_snapshot',lambda *args,**kw:{'stations':demo_stations(site(),'normal')})
    app=FastAPI();app.include_router(create_junction_router(SimpleNamespace(demo_enabled=True),lambda:nullcontext(None)))
    client=TestClient(app)
    assert client.get('/api/roadside/v2/catalog').status_code==200
    assert client.post('/api/roadside/v2/snapshot',json=request().model_dump()).status_code==200
    assert client.post('/api/roadside/v2/snapshot',json=request(source='demo').model_dump()).status_code==200
    assert client.post('/api/roadside/v2/snapshot',json={**request().model_dump(),'approach_id':'nope'}).status_code==422
    assert client.post('/api/roadside/v2/snapshot',json={**request().model_dump(),'turn':'left'}).status_code==422
