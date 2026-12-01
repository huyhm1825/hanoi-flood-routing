import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.geocoding import AddressCache


def app():
    return create_app(Settings(_env_file=None, db_password='test', mqtt_password='test', mqtt_enabled=False))


@pytest.mark.parametrize('path', ['/api/geocode?q=Hanoi', '/api/reverse-geocode?lat=21&lon=105'])
@pytest.mark.parametrize('body', ['<html>Upstream error</html>', 'null', '[]', '{"features":null}'])
def test_invalid_upstream_payload_is_controlled_502(monkeypatch, path, body):
    async def get(*args, **kwargs):
        return httpx.Response(200, text=body)
    monkeypatch.setattr(httpx.AsyncClient, 'get', get)
    with TestClient(app()) as client:
        response = client.get(path)
        assert response.status_code == 502
        assert response.json()['error']['code'] == 'GEOCODE_UNAVAILABLE'


@pytest.mark.parametrize('path', ['/api/geocode?q=Hanoi', '/api/reverse-geocode?lat=21&lon=105'])
def test_timeout_does_not_become_internal_server_error(monkeypatch, path):
    async def get(*args, **kwargs):
        raise httpx.ReadTimeout('upstream timeout')
    monkeypatch.setattr(httpx.AsyncClient, 'get', get)
    with TestClient(app()) as client:
        assert client.get(path).status_code == 502


def test_bad_features_skipped_and_cache_preserves_requested_coordinates(monkeypatch):
    calls = []
    async def get(*args, **kwargs):
        calls.append(kwargs)
        return httpx.Response(200, json={'features': [
            None, {'properties': None, 'geometry': None},
            {'properties': {}, 'geometry': {'coordinates': ['bad', 21]}},
            {'properties': {}, 'geometry': {'coordinates': [105, 100]}},
            {'properties': {'name': 'Hà Nội', 'district': ['bad type']},
             'geometry': {'coordinates': [105, 21]}}
        ]})
    monkeypatch.setattr(httpx.AsyncClient, 'get', get)
    with TestClient(app()) as client:
        result = client.get('/api/geocode?q=Hanoi').json()
        assert [x['label'] for x in result['results']] == ['Hà Nội']
        client.get('/api/reverse-geocode?lat=21.00001&lon=105.00001')
        second = client.get('/api/reverse-geocode?lat=21.00002&lon=105.00002').json()
        assert second['label'] == 'Hà Nội'
        assert second['cached'] is True
        assert second['latitude'] == 21.00002
        assert second['longitude'] == 105.00002
        assert len(calls) == 2


def test_cache_bounds_expiry_and_empty_results():
    now = [0.0]
    cache = AddressCache(capacity=2, ttl=5, clock=lambda: now[0])
    cache.put('a', [])
    assert cache.get('a') == []
    cache.put('b', 2)
    cache.put('c', 3)
    assert cache.get('a') is None
    assert len(cache.entries) == 2
    now[0] = 5
    assert cache.get('b') is None
    cache.put('d', 4)
    assert set(cache.entries) == {'d'}
