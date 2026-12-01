"""Read-only, direction-aware junction warnings. No route commands or DB writes."""
import json
from datetime import datetime,timedelta,timezone
from functools import lru_cache
from math import isfinite
from pathlib import Path
from typing import Literal
from fastapi import APIRouter,HTTPException
from pydantic import BaseModel,ConfigDict
from pyproj import Transformer
from shapely.geometry import LineString,Point
from app.demo import selected_snapshot,require_demo
from app.roadside import distance_m

PROJECT=Transformer.from_crs('EPSG:4326','EPSG:32648',always_xy=True)
LABELS={0:'Bình thường',1:'Có nguy cơ',2:'Đang ngập'}


class JunctionRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    junction_id:str
    approach_id:str|None=None
    source:Literal['presentation','demo','real']='presentation'
    scenario:Literal['mixed','normal','risk','flooded','stale']='mixed'


@lru_cache
def catalog():
    return json.loads(Path(__file__).with_name('junction_catalog.json').read_text(encoding='utf-8'))


def finite_number(value):
    return isinstance(value,(int,float)) and not isinstance(value,bool) and isfinite(value)


def point_status(station,source,now):
    depth=station.get('water_depth_cm');threshold=station.get('warning_threshold_cm',10)
    fresh=station.get('data_quality')=='fresh' and finite_number(depth) and depth>=0
    if not finite_number(threshold) or threshold<=0:fresh=False
    if source=='real':
        try:
            at=station.get('measured_at');at=datetime.fromisoformat(at.replace('Z','+00:00')) if isinstance(at,str) else at
            age=(now-at).total_seconds();fresh=fresh and -5<=age<=60
        except (ValueError,TypeError,AttributeError):fresh=False
    prediction=station.get('ai_prediction') or {}
    values={str(h):prediction.get(f'predicted_{h}m') for h in (15,30)}
    ready=station.get('prediction_status')=='ready'
    horizons=[h for h,v in values.items() if ready and finite_number(v) and v>=0 and finite_number(threshold) and v>=threshold]
    level=(2 if depth>=threshold else 1 if horizons else 0) if fresh else None
    return {'id':str(station['id']),'name':station.get('name',str(station['id'])),'level':level,
            'label':LABELS.get(level),'connection':'fresh' if fresh else 'stale_or_missing',
            'depth_cm':depth if fresh else None,'risk_horizons_minutes':[int(h) for h in horizons] if level==1 else [],
            'prediction_available':ready and all(finite_number(v) and v>=0 for v in values.values()),
            'data_origin':station.get('data_origin','unverified'),'latitude':station['latitude'],'longitude':station['longitude']}


def demo_stations(junction,scenario):
    stations=[]
    for b,branch in enumerate(junction['branches']):
        for n,point in enumerate(branch['demo_points']):
            mode=scenario if scenario!='mixed' else ['normal','flooded','risk','normal'][(b+n)%4]
            depth=15 if mode=='flooded' else 3 if mode=='risk' else 0
            stations.append({'id':point['id'],'name':f'{branch["road_name"]} · điểm {n+1}',
              'latitude':point['coordinates'][1],'longitude':point['coordinates'][0],'water_depth_cm':depth,
              'warning_threshold_cm':10,'data_quality':'stale' if mode=='stale' else 'fresh','data_origin':'simulation',
              'prediction_status':'ready','ai_prediction':{'predicted_15m':18 if mode=='risk' else depth,'predicted_30m':26 if mode=='risk' else depth}})
    return stations


def project_to_branch(station,branch):
    point=Point(*PROJECT.transform(station['longitude'],station['latitude']))
    coords=[PROJECT.transform(*c) for c in branch['outbound']['coordinates']]
    best=None;offset=0.
    for a,b,bridge in zip(coords,coords[1:],branch['outbound']['edge_is_bridge']):
        segment=LineString([a,b]);gap=point.distance(segment);along=segment.project(point)
        candidate=(gap,offset+along,bridge)
        if best is None or candidate[0]<best[0]:best=candidate
        offset+=segment.length
    if best is None or best[2] or best[0]>40:return None
    return {'lateral_offset_m':round(best[0],1),'along_road_m':round(best[1],1)}


def summarize(points):
    valid=[p for p in points if p['level'] is not None]
    level=max((p['level'] for p in valid),default=None)
    return {'level':level,'label':LABELS.get(level),
            'connection':'unmapped' if not points else 'stale_or_missing' if not valid else 'partial' if len(valid)!=len(points) else 'fresh',
            'points':sorted(points,key=lambda p:(-(p['level'] if p['level'] is not None else -1),p.get('along_road_m',0),p['id']))}


def build_junction(junction,request,stations,now=None):
    now=now or datetime.now(timezone.utc)
    branch_ids={b['id'] for b in junction['branches']}
    if request.approach_id is not None and request.approach_id not in branch_ids:raise HTTPException(422,'Unknown approach')
    buckets={b['id']:[] for b in junction['branches']};central=[];unmapped=[]
    for station in stations:
        if not all(finite_number(station.get(k)) for k in ('latitude','longitude')):
            unmapped.append(str(station['id']));continue
        status=point_status(station,request.source,now)
        if distance_m(station['latitude'],station['longitude'],junction['center'][1],junction['center'][0])<=90:
            status['along_road_m']=None;central.append(status);continue
        matches=[(b,project_to_branch(station,b)) for b in junction['branches']]
        matches=[(b,m) for b,m in matches if m is not None]
        if not matches:
            unmapped.append(str(station['id']));continue
        branch,match=min(matches,key=lambda item:(item[1]['lateral_offset_m'],item[0]['id']))
        buckets[branch['id']].append({**status,**match})
    branches=[{'id':b['id'],'road_name':b['road_name'],'toward':b['toward'],**summarize(buckets[b['id']])}
              for b in junction['branches'] if b['id']!=request.approach_id]
    return {'schema_version':2,'junction_id':junction['id'],'junction_name':junction['name'],'source':request.source,
            'approach_id':request.approach_id,'branches':branches,'at_junction':summarize(central),'unmapped_station_ids':unmapped,
            'generated_at':now.isoformat(),'expires_at':(now+timedelta(seconds=15)).isoformat(),
            'saved_to_database':False,'hardware_delivery':'not_sent','advisory_only':True,
            'distance_kind':'approximate_along_osm_outbound_branch_from_entry_node',
            'mapping_note':'Road corridor within40m, not verified lane/carriageway. Bridge points excluded. Turn restrictions not inferred.',
            'prediction_model_source':'explicit_presentation_scenario' if request.source=='presentation' else 'existing_live_pipeline_not_nyc_v3'}


def create_junction_router(settings,sessions):
    router=APIRouter(prefix='/api/roadside/v2',tags=['junction-warnings'])
    @router.get('/catalog')
    def get_catalog():return catalog()
    @router.post('/snapshot')
    def snapshot(request:JunctionRequest):
        junction=next((j for j in catalog()['junctions'] if j['id']==request.junction_id),None)
        if junction is None:raise HTTPException(404,'Junction not found')
        if request.source=='presentation':
            require_demo(settings);stations=demo_stations(junction,request.scenario)
        else:
            with sessions() as session:stations=selected_snapshot(session,settings,source=request.source,include_real=False)['stations']
        return build_junction(junction,request,stations)
    return router
