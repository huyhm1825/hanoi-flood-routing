"""Common spatial assessment and explicit ranking policies for frozen candidates."""
from itertools import groupby
import math

from pyproj import CRS, Geod, Transformer
from shapely import transform
from shapely.geometry import LineString, Point, mapping, shape
from shapely.ops import unary_union

GEOD = Geod(ellps='WGS84')


def disk(center, radius_m):
    local = CRS.from_proj4(f'+proj=aeqd +lat_0={center[1]} +lon_0={center[0]} +datum=WGS84 +units=m')
    to_geo = Transformer.from_crs(local, 'EPSG:4326', always_xy=True).transform
    return mapping(transform(Point(0,0).buffer(radius_m), to_geo, interleaved=False))


def line_length_m(geometry):
    if geometry.is_empty:
        return 0.0
    if geometry.geom_type == 'LineString':
        return abs(GEOD.geometry_length(geometry))
    return sum(line_length_m(part) for part in getattr(geometry, 'geoms', ()))


def assess_candidates(candidates, start, end, red, amber, max_snap=50):
    red_union = unary_union([shape(z) for z in red])
    amber_shapes = [shape(z) for z in amber]
    amber_union = unary_union(amber_shapes)
    metric = []
    for zone in amber_shapes:
        c = zone.centroid
        project = Transformer.from_crs('EPSG:4326', CRS.from_proj4(
            f'+proj=aeqd +lat_0={c.y} +lon_0={c.x} +datum=WGS84 +units=m'), always_xy=True).transform
        metric.append((project, transform(zone, project, interleaved=False)))
    assessed = []
    for candidate in candidates:
        line = shape(candidate['geometry'])
        if line.geom_type != 'LineString' or line.is_empty:
            raise ValueError('Invalid candidate geometry')
        checked = LineString([start, *line.coords, end])
        snap = [abs(GEOD.inv(*start, *line.coords[0])[2]), abs(GEOD.inv(*end, *line.coords[-1])[2])]
        intersects = bool(checked.intersects(red_union))
        exposure = line_length_m(checked.intersection(amber_union))
        clearance = min((transform(checked, project, interleaved=False).distance(zone) for project, zone in metric), default=None)
        if not all(math.isfinite(candidate[key]) and candidate[key] >= 0 for key in ('distance_m','duration_s')):
            raise ValueError('Invalid route distance/duration')
        assessed.append({**candidate, 'red_intersects': intersects, 'snap_start_m': snap[0], 'snap_end_m': snap[1],
                         'hard_safe': not intersects and max(snap) <= max_snap,
                         'warning_exposure_m': round(exposure, 1),
                         'warning_clearance_m': None if clearance is None else round(clearance, 1)})
    return assessed


def select_policy(candidates, policy, eta_tolerance=60, clearance_cap=50):
    safe = [c for c in candidates if c['hard_safe']]
    if not safe:
        return None
    if policy == 'first_safe':
        return safe[0]
    fastest = min(c['duration_s'] for c in safe)
    if policy == 'fastest':
        return min(safe, key=lambda c: (c['duration_s'], c['distance_m'], c['id']))
    if policy.startswith('budget'):
        budget = {'budget60': 60, 'budget120': 120}[policy]
        safe = [c for c in safe if c['duration_s'] <= fastest + budget]
    ordered = sorted(safe, key=lambda c: (c['warning_exposure_m'], c['duration_s'], c['distance_m'], c['id']))
    if policy == 'v3':
        # The first exposure group and ETA window determine the selected route.
        group = next(groupby(ordered, key=lambda c: c['warning_exposure_m']))[1]
        group = list(group)
        near = [c for c in group if c['duration_s'] <= group[0]['duration_s'] + eta_tolerance]
        return min(near, key=lambda c: -min(c['warning_clearance_m'] or 0, clearance_cap))
    if policy not in ('min_exposure','budget60','budget120'):
        raise ValueError('Unknown ranking policy')
    return ordered[0]
