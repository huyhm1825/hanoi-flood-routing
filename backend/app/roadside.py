"""Read-only roadside warning preview; never changes flood points or actuators."""
from datetime import datetime, timedelta, timezone
from math import asin, cos, radians, sin, sqrt, isfinite
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from app.demo import selected_snapshot, require_demo


class SignRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    source: Literal['demo','real'] = 'demo'
    station_id: str = Field(min_length=1,max_length=80)
    latitude: float = Field(ge=-90,le=90)
    longitude: float = Field(ge=-180,le=180)
    scenario: Literal['normal','warning','danger','predicted_danger','stale'] | None = None


def distance_m(lat1,lon1,lat2,lon2):
    a=sin(radians(lat2-lat1)/2)**2+cos(radians(lat1))*cos(radians(lat2))*sin(radians(lon2-lon1)/2)**2
    return 6371000*2*asin(sqrt(min(1,max(0,a))))


def build_sign(station, request, now=None):
    now=now or datetime.now(timezone.utc)
    state=station.get('hazard_state','unknown');depth=station.get('water_depth_cm')
    origin=station.get('data_origin','unverified');quality=station.get('data_quality','missing')
    valid_depth=isinstance(depth,(int,float)) and not isinstance(depth,bool) and isfinite(depth) and depth>=0
    if quality!='fresh' or not valid_depth:state='unknown'
    if request.source=='real':
        at=station.get('measured_at')
        try:
            at=datetime.fromisoformat(at.replace('Z','+00:00')) if isinstance(at,str) else at
            age=(now-at).total_seconds()
            if age < -5 or age > 60:state='unknown'
        except (TypeError,ValueError,AttributeError):state='unknown'
    if request.scenario:
        origin='simulation';state=request.scenario
        depth={'normal':0,'warning':15,'danger':35,'predicted_danger':12,'stale':None}[state]
        if state=='stale':state='unknown'
    labels={
        'normal':('CHƯA GHI NHẬN NGẬP','Tiếp tục theo dõi thông tin; không phải xác nhận đường an toàn.','CHUA GHI NHAN','THEO DOI WEB'),
        'warning':('CẢNH BÁO NƯỚC DÂNG','Giảm tốc, kiểm tra tuyến trước khi tiếp tục.','NUOC DANG','KIEM TRA TUYEN'),
        'danger':('NGẬP TẠI ĐIỂM PHÍA TRƯỚC','Tránh đi vào điểm ngập. Mở bản đồ để tìm hướng đi phù hợp.','NGAP PHIA TRUOC','MO WEB TIM DUONG'),
        'predicted_danger':('DỰ BÁO NGUY CƠ NGẬP','Cảnh báo dự báo, chưa phải xác nhận đã ngập. Kiểm tra tuyến.','DU BAO NGAP','MO WEB KIEM TRA'),
        'unknown':('CHƯA CÓ DỮ LIỆU TIN CẬY','Không dùng trạng thái trước đó để kết luận đường an toàn.','DU LIEU CU/LOI','KIEM TRA WEB')}
    if state not in labels:state='unknown'
    distance=distance_m(request.latitude,request.longitude,station['latitude'],station['longitude'])
    inside=distance<=float(station.get('exclusion_radius_m') or 80)
    title,body,row1,row2=labels[state]
    if inside and state in ('danger','predicted_danger'):
        title='VỊ TRÍ BIỂN TRONG VÙNG CẢNH BÁO';row1='BIEN TRONG VUNG'
        body='Di chuyển vị trí biển ra trước vùng ngập; vị trí hiện tại không cảnh báo từ xa.'
    return {'schema_version':1,'status':state,'headline':title,'message':body,'depth_cm':depth if state!='unknown' else None,
            'station_id':station['id'],'station_name':station['name'],
            'station_position':{'latitude':station['latitude'],'longitude':station['longitude']},
            'sign_position':{'latitude':request.latitude,'longitude':request.longitude},
            'distance_m':round(distance,1),'distance_kind':'straight_line_not_road','inside_warning_radius':inside,
            'source':request.source,'data_origin':origin,'scenario_override':request.scenario is not None,
            'generated_at':now.isoformat(),'expires_at':(now+timedelta(seconds=15)).isoformat(),
            'lcd_lines':[row1,row2],'saved_to_database':False,'hardware_delivery':'not_sent',
            'placement':'manually_configured_demo_not_verified_road_direction'}


def create_roadside_router(settings,sessions):
    router=APIRouter(prefix='/api/roadside',tags=['roadside-preview'])
    @router.post('/preview')
    def preview(request:SignRequest):
        if request.scenario:require_demo(settings)
        with sessions() as session:
            data=selected_snapshot(session,settings,source=request.source,include_real=False)
            station=next((s for s in data['stations'] if s['id']==request.station_id),None)
        if station is None:raise HTTPException(404,'Station not found in selected source')
        return build_sign(station,request)
    return router
