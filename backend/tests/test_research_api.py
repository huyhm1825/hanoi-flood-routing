from types import SimpleNamespace
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.research_api import create_research_router


class Dummy:
    manifest={'bundle_id':'fixture'}
    def predict_history(self,values,times,at):
        assert values==[0]*6
        return {'status':'ready','prediction_cm':0.0}


def client(enabled=True,loader=None):
    app=FastAPI();app.include_router(create_research_router(SimpleNamespace(research_enabled=enabled),loader or (lambda:(Dummy(),'a'*64))))
    return TestClient(app)


def payload():
    return {'decision_at':'2023-04-01T00:25:00Z','history_cm':[0]*6,
            'history_at':[f'2023-04-01T00:{minute:02}:00Z' for minute in [25,20,15,10,5,0]],'bundle_sha256':'a'*64}


def test_research_disabled_missing_and_version_mismatch_do_not_fallback():
    assert client(False).get('/api/research/model').status_code==503
    def missing():raise FileNotFoundError()
    assert client(loader=missing).post('/api/research/predict',json=payload()).status_code==503
    body=payload();body['bundle_sha256']='b'*64
    assert client().post('/api/research/predict',json=body).status_code==409


def test_research_preserves_zero_requires_timestamps_and_rejects_future_label():
    c=client();response=c.post('/api/research/predict',json=payload())
    assert response.status_code==200 and response.json()['prediction_cm']==0
    assert response.json()['saved_to_database'] is False
    body=payload();body['history_at'][1]=body['history_at'][0]
    assert c.post('/api/research/predict',json=body).json()['status']=='insufficient_history'
    body=payload();body['future_label']=20
    assert c.post('/api/research/predict',json=body).status_code==422
    body=payload();body['decision_at']='2023-04-01T00:25:00'
    assert c.post('/api/research/predict',json=body).status_code==422
