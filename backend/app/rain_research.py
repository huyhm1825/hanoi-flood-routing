"""Versioned, read-only pluvial experiment. Never feeds the live hazard snapshot."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import logging
from pathlib import Path
from threading import Lock
from time import perf_counter
from typing import Literal

import anyio
import httpx
import numpy as np
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime
from shapely.geometry import LineString, shape
from shapely.ops import unary_union

from app.routing import async_find_route, RoutingError
from app.schemas import RouteRequest
from app.security import SlidingWindowLimiter

BUNDLE=Path(__file__).resolve().parents[2]/'research_revision/output/release_20261129/bundle'
FEATURES=['depth_now','depth_lag5','depth_lag10','depth_lag15','depth_lag20','depth_lag25',
          'rate5','rate10','rate15','rate20','rate25','accel5','mean30','std30','min30','max30','range30']
TARGET='any_final_processed_bin_ge_10cm_at_5min_checkpoints_within_horizon'
log=logging.getLogger(__name__)


def features(values):
    h=np.asarray(values,dtype=np.float32).reshape(1,6).astype(np.float64)
    rates=(h[:,:1]-h[:,1:])/np.arange(5,30,5)
    return np.column_stack((h,rates,rates[:,0]-(h[:,1]-h[:,2])/5,
        h.mean(axis=1),h.std(axis=1),h.min(axis=1),h.max(axis=1),h.max(axis=1)-h.min(axis=1))).astype(np.float32)


class RainHistory(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    data_source: Literal['historical_nyc','synthetic']
    decision_at: AwareDatetime
    history_cm: list[float]=Field(min_length=6,max_length=6)
    history_at: list[AwareDatetime]=Field(min_length=6,max_length=6)
    last_raw_cm: float=Field(ge=0,le=10000)
    last_raw_at: AwareDatetime
    bundle_sha256: str=Field(pattern=r'^[a-f0-9]{64}$')


class RouteExperiment(BaseModel):
    model_config=ConfigDict(extra='forbid')
    example_id: str=Field(min_length=1,max_length=80)
    bundle_sha256: str=Field(pattern=r'^[a-f0-9]{64}$')
    case_id: Literal['OD01','OD02','OD03']='OD01'
    horizon_minutes: Literal[10,15,30]=10
    include_observed_flood: bool=True


class RainBundle:
    def __init__(self,directory=BUNDLE):
        from xgboost import XGBClassifier
        self.directory=Path(directory)
        content=(self.directory/'manifest.json').read_bytes()
        self.checksum=sha256(content).hexdigest();self.manifest=json.loads(content)
        m=self.manifest
        if (m['schema_version']!=1 or m['features']!=FEATURES or m['unit']!='cm' or
            m['bin_minutes']!=5 or m['history_bins']!=6 or m['target']!=TARGET or
            m['threshold_cm']!=10 or m['horizons_minutes']!=[10,15,30] or
            m['score_calibration']!='not_calibrated' or m['runtime_scope']!='research_only'):
            raise ValueError('Unsupported pluvial feature/target contract')
        expected={'h10.ubj','h15.ubj','h30.ubj','examples.json','route_cases.json'}
        if set(m['files'])!=expected:raise ValueError('Unexpected bundle artifacts')
        for name,checksum in m['files'].items():
            if sha256((self.directory/name).read_bytes()).hexdigest()!=checksum:
                raise ValueError('Bundle artifact checksum mismatch')
        self.models={}
        for h in (10,15,30):
            threshold=m['score_thresholds'][str(h)]
            if not isinstance(threshold,(int,float)) or not 0<=threshold<=1:raise ValueError('Invalid score threshold')
            model=XGBClassifier();model.load_model(self.directory/f'h{h}.ubj')
            model.set_params(n_jobs=1)
            if model.n_features_in_!=17:raise ValueError('Wrong feature count')
            self.models[h]=model
        self.examples=json.loads((self.directory/'examples.json').read_text(encoding='utf-8'))
        self.cases=json.loads((self.directory/'route_cases.json').read_text(encoding='utf-8'))

    def infer(self,r:RainHistory):
        if r.bundle_sha256!=self.checksum:raise HTTPException(409,'Model version differs; reload the page')
        at=r.decision_at.astimezone(timezone.utc)
        if at.second or at.microsecond or at.minute%5:raise HTTPException(422,'Decision must end a UTC five-minute bin')
        if any(v<0 or v>10000 for v in r.history_cm):raise HTTPException(422,'Depth must be 0..10000 cm')
        age=(at-r.last_raw_at).total_seconds()
        if not 0<=age<300:raise HTTPException(422,'Latest raw must belong to the current (t-5min,t] bin')
        base={'risk':[],'saved_to_database':False,'data_source':r.data_source,'bundle_sha256':self.checksum,
              'decision_at':at.isoformat(),'last_raw_age_seconds':age,'fresh_within_60s':age<=60,
              'score_calibration':'not_calibrated','live_warning_applied':False}
        if r.history_at!=[at-timedelta(minutes=5*i) for i in range(6)]:
            return {**base,'status':'insufficient_history'}
        # Observed flooding cannot be cleared by a low model score.
        if r.last_raw_cm>=10:return {**base,'status':'observed_flood'}
        if r.history_cm[0]>=10:return {**base,'status':'outside_training_scope'}
        x=features(r.history_cm)
        risks=[]
        for h,model in self.models.items():
            score=float(model.predict_proba(x)[0,1])
            if not np.isfinite(score) or not 0<=score<=1:raise ValueError('Nonfinite model score')
            threshold=self.manifest['score_thresholds'][str(h)]
            risks.append({'horizon_minutes':h,'role':{10:'primary',15:'comparison',30:'research'}[h],
                'score':score,'threshold':threshold,'alert':score>=threshold})
        return {**base,'status':'ready','risk':risks}


def route_snapshot(case,predicted,observed):
    def fc(items):return {'type':'FeatureCollection','features':items}
    def f(g,i):return {'type':'Feature','geometry':g,'properties':{
        'station_id':i,'name':i,'source':'research_simulation','water_depth_cm':None}}
    red=[f(g,f'observed-{i}') for i,g in enumerate(case['red'])] if observed else []
    amber=[f(g,f'risk-{i}') for i,g in enumerate(case['amber'])] if predicted else []
    return {'routing_data_sufficient':True,'generated_at':datetime.now(timezone.utc).isoformat(),
            'flood_zones':fc(red),'warning_zones':fc(amber),'stations':[]}


def create_rain_router(settings,loader=None,route_runner=async_find_route):
    router=APIRouter(prefix='/api/research/rain',tags=['research rain'])
    lock=Lock();cached=None
    limiter=SlidingWindowLimiter(getattr(settings,'rate_limit_route_per_min',30))
    def bundle():
        nonlocal cached
        if not settings.research_enabled:raise HTTPException(503,'Research is disabled')
        with lock:
            if cached is None:
                try:cached=loader() if loader else RainBundle()
                except Exception as exc:
                    log.exception('Cannot load pluvial bundle')
                    raise HTTPException(503,'Research bundle missing or invalid') from exc
        return cached

    @router.get('/model')
    def metadata():
        b=bundle();return {'manifest':b.manifest,'bundle_sha256':b.checksum}

    @router.get('/examples')
    def examples():
        b=bundle();return {'examples':b.examples,'bundle_sha256':b.checksum,
            'selection':'first chronological validation row per 10min TP/FP/FN/TN category; illustrative, not prevalence'}

    @router.post('/predict')
    def predict(r:RainHistory):
        return bundle().infer(r)

    @router.post('/route')
    async def experiment(r:RouteExperiment,request:Request):
        limiter.check(request);start=perf_counter()
        b=await anyio.to_thread.run_sync(bundle)
        if r.bundle_sha256!=b.checksum:raise HTTPException(409,'Model version differs')
        example=next((x for x in b.examples if x['id']==r.example_id),None)
        if example is None:raise HTTPException(404,'Unknown example')
        history=RainHistory(**example['input'],bundle_sha256=b.checksum)
        t=perf_counter();result=await anyio.to_thread.run_sync(b.infer,history);inference_ms=(perf_counter()-t)*1000
        if result['status']!='ready':raise HTTPException(409,'Example cannot support a prewarning experiment')
        alert=next(x['alert'] for x in result['risk'] if x['horizon_minutes']==r.horizon_minutes)
        case=b.cases[r.case_id]
        route=RouteRequest(start={'longitude':case['start'][0],'latitude':case['start'][1]},
            end={'longitude':case['end'][0],'latitude':case['end'][1]},vehicle='car',source='demo')
        base_snap=route_snapshot(case,False,False);safe_snap=route_snapshot(case,alert,r.include_observed_flood)
        outcomes={};timings={'inference_ms':inference_ms}
        async with httpx.AsyncClient(follow_redirects=False) as client:
            for name,snap in [('baseline',base_snap),('safe',safe_snap)]:
                t=perf_counter()
                try:
                    value=await route_runner(route,settings,lambda:snap,client)
                    outcomes[name]={'status':'ok',**value}
                except RoutingError as exc:outcomes[name]={'status':'refused','code':exc.code,'message':exc.message}
                timings[name+'_ms']=(perf_counter()-t)*1000
        red=unary_union([shape(x['geometry']) for x in safe_snap['flood_zones']['features']])
        amber=unary_union([shape(x['geometry']) for x in safe_snap['warning_zones']['features']])
        for value in outcomes.values():
            if value['status']=='ok':
                line=LineString([case['start'],*shape(value['route']).coords,case['end']])
                value['intersects_observed_flood']=bool(line.intersects(red))
                value['intersects_predicted_risk']=bool(line.intersects(amber))
        timings['server_total_ms']=(perf_counter()-start)*1000
        return {'mode':'historical_nyc_scores_on_simulated_hanoi_locations','case_id':r.case_id,
            'inference':result,'horizon_minutes':r.horizon_minutes,'predicted_risk_active':alert,
            'observed_flood_active':r.include_observed_flood,'zones':safe_snap,
            'routes':outcomes,'timings':timings,'saved_to_database':False,
            'limitation':'Illustrative cross-domain geometry mapping; not Hanoi forecast accuracy or a route safety guarantee.'}
    return router
