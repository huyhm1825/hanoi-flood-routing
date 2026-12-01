from datetime import datetime,timedelta,timezone
from contextlib import nullcontext
from types import SimpleNamespace
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.roadside import SignRequest,build_sign,create_roadside_router

NOW=datetime(2026,11,28,tzinfo=timezone.utc)
def station(**changes):
    return {'id':'s1','name':'Quang Trung','latitude':20.98,'longitude':105.77,'water_depth_cm':0.,
            'hazard_state':'normal','data_quality':'fresh','data_origin':'sensor_usb','measured_at':NOW,
            'exclusion_radius_m':80,**changes}
def req(**changes):return SignRequest(station_id='s1',latitude=20.983,longitude=105.77,**changes)

def test_zero_and_source_are_preserved():
    r=build_sign(station(),req(source='real'),NOW)
    assert r['depth_cm']==0 and r['status']=='normal' and r['data_origin']=='sensor_usb'
    assert not r['saved_to_database'] and r['hardware_delivery']=='not_sent'
    assert 330<r['distance_m']<340

@pytest.mark.parametrize('changes',[
    {'data_quality':'stale'},{'water_depth_cm':None},{'water_depth_cm':float('nan')},
    {'measured_at':NOW-timedelta(seconds=61)},{'measured_at':NOW+timedelta(seconds=10)},
    {'measured_at':None},{'measured_at':NOW.replace(tzinfo=None)}])
def test_bad_or_stale_data_does_not_show_safe(changes):
    r=build_sign(station(**changes),req(source='real'),NOW)
    assert r['status']=='unknown' and r['depth_cm'] is None

@pytest.mark.parametrize('scenario',['normal','warning','danger','predicted_danger','stale'])
def test_scenarios_mark_simulation_and_fit_lcd(scenario):
    r=build_sign(station(),req(scenario=scenario),NOW)
    assert r['data_origin']=='simulation' and r['scenario_override']
    assert all(len(line)<=16 and line.isascii() for line in r['lcd_lines'])
    assert r['status']==('unknown' if scenario=='stale' else scenario)

def test_sign_inside_zone_cannot_claim_advance_placement():
    r=build_sign(station(hazard_state='danger',water_depth_cm=35),
                 SignRequest(station_id='s1',latitude=20.98,longitude=105.77),NOW)
    assert r['inside_warning_radius'] and r['lcd_lines'][0]=='BIEN TRONG VUNG'

def test_endpoint_validates_and_never_mutates(monkeypatch):
    monkeypatch.setattr('app.roadside.selected_snapshot',lambda *args,**kwargs:{'stations':[station()]})
    app=FastAPI();app.include_router(create_roadside_router(SimpleNamespace(demo_enabled=True),lambda:nullcontext(None)))
    client=TestClient(app);body=req().model_dump()
    assert client.post('/api/roadside/preview',json=body).status_code==200
    assert client.post('/api/roadside/preview',json={**body,'station_id':'missing'}).status_code==404
    assert client.post('/api/roadside/preview',json={**body,'latitude':100}).status_code==422
    assert client.post('/api/roadside/preview',json={**body,'command':'turn_left'}).status_code==422
