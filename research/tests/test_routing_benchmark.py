import json
from pathlib import Path
import httpx
from shapely.geometry import LineString

import research.routing_benchmark as routing


def test_frozen_case_set_contains_controls_and_endpoint_cases():
    config = json.loads(routing.PROTOCOL.read_text(encoding='utf-8'))
    assert len(config['evaluation_od']) * len(config['layouts']) == 48
    assert len(config['development_od']) * len(config['layouts']) == 12
    baseline = {'geometry': {'type':'LineString','coordinates':[[105.77,20.98],[105.772,20.98]]}}
    red, amber = routing.layout_zones('overlapping_amber',baseline,{'id':'OD11','start':[105.77,20.98]})
    assert len(red) == 1 and len(amber) == 2


def test_cached_router_does_not_repeat_request_and_keeps_latency(tmp_path,monkeypatch):
    monkeypatch.setattr(routing,'OUT',tmp_path)
    monkeypatch.setattr(routing,'_parse_valhalla_trips', lambda response: [(LineString([[105.77,20.98],[105.772,20.98]]),210,30,[])])
    calls = []
    def handle(request):
        calls.append(request)
        return httpx.Response(200,json={'fixture':True})
    config = {'engine_url':'https://example.test/route','alternates':2,'request_interval_seconds':0,'timeout_seconds':1}
    pair = {'start':[105.77,20.98],'end':[105.772,20.98]}
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        router = routing.CachedRouter(config,client)
        first,key = router.query(pair,[])
        cached,key2 = router.query(pair,[])
    assert len(calls) == 1 and key == key2
    assert first == cached and cached['status'] == 'OK'


def test_upstream_failure_is_not_reported_as_no_route(tmp_path,monkeypatch):
    monkeypatch.setattr(routing,'OUT',tmp_path)
    config = {'engine_url':'https://example.test/route','alternates':2,'request_interval_seconds':0,'timeout_seconds':1}
    pair = {'start':[105.77,20.98],'end':[105.772,20.98]}
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(503,text='Unavailable'))) as client:
        record,_ = routing.CachedRouter(config,client).query(pair,[])
    assert record['status'] == 'UPSTREAM_ERROR'
