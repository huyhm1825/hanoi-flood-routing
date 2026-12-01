"""Defensive parsing and bounded, short-lived caches for address lookup."""
import math
import time


class AddressCache:
    def __init__(self, capacity=256, ttl=300.0, clock=time.monotonic):
        self.capacity = capacity
        self.ttl = ttl
        self.clock = clock
        self.entries = {}

    def get(self, key):
        entry = self.entries.get(key)
        if entry is None:
            return None
        if self.clock() >= entry[0]:
            self.entries.pop(key, None)
            return None
        return entry[1]

    def put(self, key, value):
        now = self.clock()
        for expired in [k for k, (until, _) in self.entries.items() if until <= now]:
            del self.entries[expired]
        self.entries.pop(key, None)
        while len(self.entries) >= self.capacity:
            self.entries.pop(next(iter(self.entries)))
        self.entries[key] = (now + self.ttl, value)


def photon_features(response):
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get('features'), list):
        raise ValueError('Invalid Photon FeatureCollection')
    return [f for f in payload['features'] if isinstance(f, dict)
            and isinstance(f.get('properties'), dict) and isinstance(f.get('geometry'), dict)]


def photon_item(feature, fallback):
    props = feature['properties']
    coords = feature['geometry'].get('coordinates')
    if not isinstance(coords, (list, tuple)) or len(coords) != 2:
        return None
    try:
        lon, lat = map(float, coords)
    except (ValueError, TypeError, OverflowError):
        return None
    if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    def label(key):
        value = props.get(key)
        return value.strip() if isinstance(value, str) else ''
    name = label('name') or label('street') or label('district') or fallback
    city, district = label('city') or label('state'), label('district')
    parts = [p for p in (name, label('street'), district, city) if p]
    return {'label': ', '.join(dict.fromkeys(parts)), 'latitude': lat, 'longitude': lon,
            'city': city, 'district': district}
