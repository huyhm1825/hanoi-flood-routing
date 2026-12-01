from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import hashlib,json,shutil

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.rain_research import RainBundle,RainHistory,create_rain_router,features,BUNDLE


class Constant:
    def predict_proba(self,x):return np.array([[.1,.9]])


def fake():
    b=object.__new__(RainBundle);b.checksum='a'*64;b.models={h:Constant() for h in (10,15,30)}
    b.manifest={'score_thresholds':{'10':.8,'15':.8,'30':.9}}
    b.examples=[{'id':'TP','input':{k:v for k,v in payload().items() if k!='bundle_sha256'}}]
    poly={'type':'Polygon','coordinates':[[[105.75,20.95],[105.76,20.95],[105.76,20.96],[105.75,20.96],[105.75,20.95]]]}
    b.cases={'OD01':{'start':[105.74,20.955],'end':[105.77,20.955],'red':[poly],'amber':[poly]}}
    return b


def payload():
    at=datetime(2023,4,1,0,25,tzinfo=timezone.utc)
    return {'data_source':'historical_nyc','decision_at':at.isoformat(),'history_cm':[0.0]*6,
        'history_at':[(at-timedelta(minutes=5*i)).isoformat() for i in range(6)],
        'last_raw_cm':0.0,'last_raw_at':at.isoformat(),'bundle_sha256':'a'*64}


def client(enabled=True,loader=fake,runner=None):
    app=FastAPI();kw={} if runner is None else {'route_runner':runner}
    app.include_router(create_rain_router(SimpleNamespace(research_enabled=enabled,rate_limit_route_per_min=0),loader=loader,**kw))
    return TestClient(app)


def test_zero_input_three_separate_targets_and_no_database():
    r=client().post('/api/research/rain/predict',json=payload()).json()
    assert r['status']=='ready' and r['last_raw_age_seconds']==0
    assert [x['horizon_minutes'] for x in r['risk']]==[10,15,30]
    assert [x['role'] for x in r['risk']]==['primary','comparison','research']
    assert r['saved_to_database'] is False and r['live_warning_applied'] is False
    assert r['score_calibration']=='not_calibrated'
    assert np.array_equal(features([0]*6),np.zeros((1,17)))


@pytest.mark.parametrize('field,value',[
    ('future_label',20),('last_raw_cm',-1),('history_cm',[0,0,0,0,0,-1]),
    ('data_source','live_esp32'),('decision_at','2023-04-01T00:25:00'),
    ('decision_at','2023-04-01T00:26:00Z'),('last_raw_at','2023-04-01T00:26:00Z'),
    ('last_raw_at','2023-04-01T00:20:00Z')])
def test_reject_noncausal_or_wrong_contract(field,value):
    p=payload();p[field]=value
    assert client().post('/api/research/rain/predict',json=p).status_code==422


def test_history_gap_and_observed_flood_never_become_no_risk():
    p=payload();p['history_at'][1]=p['history_at'][0]
    assert client().post('/api/research/rain/predict',json=p).json()['status']=='insufficient_history'
    p=payload();p['last_raw_cm']=10
    r=client().post('/api/research/rain/predict',json=p).json()
    assert r['status']=='observed_flood' and r['risk']==[]
    p=payload();p['history_cm'][0]=10
    assert client().post('/api/research/rain/predict',json=p).json()['status']=='outside_training_scope'


def test_missing_bundle_disabled_and_wrong_version_fail_closed():
    assert client(False).get('/api/research/rain/examples').status_code==503
    def missing():raise FileNotFoundError()
    assert client(loader=missing).get('/api/research/rain/model').status_code==503
    p=payload();p['bundle_sha256']='b'*64
    assert client().post('/api/research/rain/predict',json=p).status_code==409


def test_route_uses_ai_but_keeps_observed_flood_independent():
    snapshots=[]
    async def runner(request,settings,snapshot,client):
        snapshots.append(deepcopy(snapshot()))
        return {'route':{'type':'LineString','coordinates':[[105.74,20.955],[105.77,20.955]]},'distance_m':3000,'duration_s':300}
    c=client(runner=runner)
    p={'example_id':'TP','bundle_sha256':'a'*64,'case_id':'OD01','horizon_minutes':10,'include_observed_flood':True}
    result=c.post('/api/research/rain/route',json=p).json()
    assert snapshots[0]['flood_zones']['features']==[]
    assert len(snapshots[1]['flood_zones']['features'])==len(snapshots[1]['warning_zones']['features'])==1
    assert result['routes']['baseline']['intersects_observed_flood']
    assert result['saved_to_database'] is False
    assert all(value>=0 for value in result['timings'].values())
    p['example_id']='unknown';assert c.post('/api/research/rain/route',json=p).status_code==404
    p['example_id']='TP';p['horizon_minutes']=20;assert c.post('/api/research/rain/route',json=p).status_code==422


def test_no_ai_alert_does_not_clear_red_and_refusal_not_success():
    b=fake()
    class Dry:
        def predict_proba(self,x):return np.array([[1.,0.]])
    b.models={h:Dry() for h in (10,15,30)}
    seen=[]
    async def runner(request,settings,snapshot,client):
        from app.routing import RoutingError
        seen.append(snapshot());raise RoutingError('NO_SUITABLE_ROUTE','No route')
    r=client(loader=lambda:b,runner=runner).post('/api/research/rain/route',json={
        'example_id':'TP','bundle_sha256':'a'*64}).json()
    assert not r['predicted_risk_active'] and r['observed_flood_active']
    assert len(seen[1]['flood_zones']['features'])==1 and seen[1]['warning_zones']['features']==[]
    assert r['routes']['safe']['status']=='refused'


def test_real_bundle_reload_parity_and_tamper(tmp_path):
    b=RainBundle()
    for example in b.examples:
        result=b.infer(RainHistory(**example['input'],bundle_sha256=b.checksum))
        assert [r['score'] for r in result['risk']]==example['expected_scores']
    shutil.copytree(BUNDLE,tmp_path/'bundle')
    (tmp_path/'bundle/h10.ubj').write_bytes(b'invalid')
    with pytest.raises(ValueError,match='checksum'):RainBundle(tmp_path/'bundle')
    shutil.copy2(BUNDLE/'h10.ubj',tmp_path/'bundle/h10.ubj')
    manifest=json.loads((tmp_path/'bundle/manifest.json').read_text())
    manifest['unit']='mm';(tmp_path/'bundle/manifest.json').write_text(json.dumps(manifest))
    with pytest.raises(ValueError,match='contract'):RainBundle(tmp_path/'bundle')
