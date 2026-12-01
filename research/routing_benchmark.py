"""Bounded, cached router queries and common-candidate ranking experiments."""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import httpx
import pandas as pd
from shapely.geometry import LineString, Point, mapping, shape
from shapely.ops import unary_union

from research.common import REPO, ROOT, digest, save_json, utc_now
from research.routing_metrics import assess_candidates, disk, select_policy

sys.path.insert(0, str(REPO / 'backend'))
from app.routing import _build_valhalla_payload, _parse_valhalla_trips

PROTOCOL = Path(__file__).with_name('routing_protocol.json')
OUT = ROOT / 'research_revision/output/routing_v1'


class CachedRouter:
    def __init__(self, config, client):
        self.config, self.client = config, client
        self.cache = OUT / 'raw_queries'
        self.cache.mkdir(parents=True, exist_ok=True)
        self.last_call = 0.0

    def query(self, pair, zones):
        payload = _build_valhalla_payload(pair['start'], pair['end'], 'car', 'en',
                                          [{'geometry': z} for z in zones], 1.0)
        payload['alternates'] = self.config['alternates']
        key = hashlib.sha256(json.dumps({'url': self.config['engine_url'], 'payload': payload}, sort_keys=True).encode()).hexdigest()
        path = self.cache / f'{key}.json'
        if path.exists():
            record = json.loads(path.read_text(encoding='utf-8'))
            if record['payload'] != payload:
                raise ValueError('Cached payload changed')
            return record, key
        if (OUT / 'STOP_ROUTING').exists():
            raise SystemExit('Stopped before next request; completed responses remain cached')
        delay = self.config['request_interval_seconds'] - (time.perf_counter() - self.last_call)
        if delay > 0:
            time.sleep(delay)
        started = time.perf_counter()
        record = {'payload': payload, 'url': self.config['engine_url'], 'requested_at_utc': utc_now()}
        try:
            response = self.client.post(self.config['engine_url'], json=payload, timeout=self.config['timeout_seconds'])
            record.update(http_status=response.status_code, response_text=response.text,
                          response_sha256=hashlib.sha256(response.content).hexdigest())
            if response.status_code == 200:
                try:
                    trips = _parse_valhalla_trips(response)
                    record['trips'] = [{'geometry': mapping(line), 'distance_m': distance, 'duration_s': duration}
                                       for line, distance, duration, _ in trips]
                    record['status'] = 'OK' if trips else 'EMPTY_RESPONSE'
                except (ValueError, KeyError, IndexError, TypeError) as error:
                    record.update(status='PARSE_ERROR', error=str(error))
            else:
                try:
                    error_code = response.json().get('error_code')
                except ValueError:
                    error_code = None
                record['status'] = 'NO_PATH' if error_code == 442 else 'UPSTREAM_ERROR'
                record['upstream_error_code'] = error_code
        except httpx.RequestError as error:
            record.update(status='NETWORK_ERROR', error=str(error))
        record['latency_ms'] = (time.perf_counter() - started) * 1000
        self.last_call = time.perf_counter()
        record = json.loads(json.dumps(record))  # Same JSON geometry types on fresh and cached paths.
        save_json(path, record)
        if record.get('http_status') == 429:
            (OUT / 'STOP_ROUTING').write_text('HTTP429: wait and review server limits before resuming', encoding='utf-8')
            raise SystemExit('Router rate limit reached; stopped, response saved')
        return record, key


def layout_zones(layout, baseline, pair):
    line = shape(baseline['geometry'])
    def point(fraction):
        p = line.interpolate(fraction, normalized=True)
        return [p.x, p.y]
    if layout == 'dry':
        return [], []
    if layout == 'amber_midpoint':
        return [], [disk(point(.5), 60)]
    if layout == 'red_midpoint_amber_downstream':
        return [disk(point(.5), 45)], [disk(point(.7), 80)]
    if layout == 'overlapping_amber':
        red = [disk(pair['start'], 30)] if pair['id'] in ('OD11', 'OD12') else []
        return red, [disk(point(.45), 90), disk(point(.46), 90)]
    raise ValueError('Unknown scenario')


def collect_case(pair, layout, cohort, router, base, base_key, config):
    case_id = f"{pair['id']}_{layout}"
    record = {'case_id': case_id, 'od': pair, 'layout': layout, 'cohort': cohort,
              'baseline_status': base['status'], 'base_query': base_key,
              'baseline_latency_ms': base['latency_ms'], 'safe_query_keys': [], 'safe_latency_ms': 0.0}
    if base['status'] != 'OK':
        return {**record, 'status': 'BASELINE_UNAVAILABLE', 'candidates': []}
    baseline = base['trips'][0]
    red, amber = layout_zones(layout, baseline, pair)
    red_union = unary_union([shape(z) for z in red])
    endpoint_blocked = any(Point(point).intersects(red_union) for point in (pair['start'], pair['end']))
    assessed_base = assess_candidates([{**baseline, 'id':'base'}], pair['start'], pair['end'], red, amber, config['max_snap_m'])[0]
    record.update(snapshot={'red': red, 'amber': amber, 'source':'synthetic'}, baseline=assessed_base,
                  baseline_red_affected=assessed_base['red_intersects'],
                  baseline_amber_affected=assessed_base['warning_exposure_m'] > 0,
                  endpoint_blocked=endpoint_blocked)
    if max(assessed_base['snap_start_m'], assessed_base['snap_end_m']) > config['max_snap_m']:
        return {**record, 'status':'BASELINE_SNAP_TOO_FAR', 'candidates':[]}
    if endpoint_blocked:
        return {**record, 'status':'ENDPOINT_IN_RED', 'candidates':[]}
    responses = [(base, base_key, 'base')]
    if red:
        result, key = router.query(pair, red)
        responses.append((result, key, 'red_avoid'))
    if amber:
        result, key = router.query(pair, red + amber)
        responses.append((result, key, 'red_amber_avoid'))
    pool, seen = [], []
    for response, key, source in responses:
        if source != 'base':
            record['safe_query_keys'].append(key)
            record['safe_latency_ms'] += response['latency_ms']
        for trip in response.get('trips', []):
            line = shape(trip['geometry'])
            if any(line.equals(previous) for previous in seen):
                continue
            seen.append(line)
            pool.append({**trip, 'id':f'candidate_{len(pool)+1}', 'source_query':key, 'query_type':source})
    assessed = assess_candidates(pool, pair['start'], pair['end'], red, amber, config['max_snap_m'])
    errors = [{'source': source, 'status': response['status']} for response, _, source in responses if response['status'] != 'OK']
    usable = any(c['hard_safe'] for c in assessed)
    record.update(status='READY' if usable else 'UNRESOLVED_UPSTREAM_ERROR' if any(e['status'] != 'NO_PATH' for e in errors)
                  else 'NO_SAFE_CANDIDATE', query_errors=errors, candidates=assessed)
    return record


def collect(config, lock):
    (OUT / 'cases').mkdir(parents=True, exist_ok=True)
    previous_manifest = OUT / 'case_manifest.json'
    expected = {}
    if previous_manifest.exists():
        previous = json.loads(previous_manifest.read_text(encoding='utf-8'))
        if previous['lock'] != lock:
            raise ValueError('Previous case context changed')
        expected = {item['case_id']: item['sha256'] for item in previous['cases']}
        for identifier, checksum in expected.items():
            if digest(OUT/'cases'/f'{identifier}.json') != checksum:
                raise ValueError('Stored candidate case changed')
        if previous['complete']:
            print('All cases already collected; reusing immutable cache', flush=True)
            return
    with httpx.Client(headers={'X-Client-Id':'iot-flood-academic-local-benchmark-v1',
                               'User-Agent':'IoT-Flood-Academic-Research/1.0'}) as client:
        status_path = OUT / 'engine_status.json'
        if not status_path.exists():
            try:
                response = client.get(config['status_url'], timeout=config['timeout_seconds'])
                save_json(status_path, {'at_utc':utc_now(), 'http_status':response.status_code, 'body':response.text})
            except httpx.RequestError as error:
                save_json(status_path, {'at_utc':utc_now(), 'error':str(error)})
        router = CachedRouter(config, client)
        manifest = []
        for cohort, pairs in [('development',config['development_od']), ('evaluation',config['evaluation_od'])]:
            for pair in pairs:
                base, base_key = router.query(pair, [])
                for layout in config['layouts']:
                    case_id = f"{pair['id']}_{layout}"
                    path = OUT / 'cases' / f'{case_id}.json'
                    if not path.exists():
                        record = collect_case(pair, layout, cohort, router, base, base_key, config)
                        save_json(path, record)
                        print(json.dumps({'case':case_id, 'status':record['status'], 'candidates':len(record['candidates'])}), flush=True)
                    manifest.append({'case_id':case_id, 'cohort':cohort, 'sha256':digest(path)})
                    save_json(OUT / 'case_manifest.json', {'lock':lock,'complete':False,'cases':manifest,'at_utc':utc_now()})
        save_json(OUT / 'case_manifest.json', {'lock':lock,'complete':True,'cases':manifest,'at_utc':utc_now(),
                  'query_hashes': {path.name:digest(path) for path in (OUT/'raw_queries').glob('*.json')}})


def evaluate(config, lock):
    manifest = json.loads((OUT/'case_manifest.json').read_text(encoding='utf-8'))
    if not manifest['complete'] or manifest['lock'] != lock:
        raise ValueError('Complete locked case set required')
    for name, checksum in manifest['query_hashes'].items():
        if digest(OUT/'raw_queries'/name) != checksum:
            raise ValueError('Raw router response changed')
    cases = []
    for item in manifest['cases']:
        path = OUT/'cases'/f"{item['case_id']}.json"
        if digest(path) != item['sha256']:
            raise ValueError('Candidate case changed')
        cases.append(json.loads(path.read_text(encoding='utf-8')))
    rows = []
    for case in cases:
        safe = [c for c in case['candidates'] if c['hard_safe']]
        fastest = min((c['duration_s'] for c in safe), default=None)
        for policy in config['policies']:
            started = time.perf_counter()
            chosen = select_policy(case['candidates'], policy, config['v3_eta_tolerance_s'], config['proximity_cap_m'])
            elapsed = (time.perf_counter()-started)*1000
            row = {key:case.get(key) for key in ('case_id','cohort','layout','status','baseline_red_affected',
                    'baseline_amber_affected','endpoint_blocked','baseline_latency_ms','safe_latency_ms')}
            row.update(policy=policy, safe_available=len(safe), ranking_latency_ms=elapsed,
                       query_errors=len(case.get('query_errors',[])), selected_id=chosen['id'] if chosen else None)
            if chosen:
                row.update({key:chosen[key] for key in ('distance_m','duration_s','warning_exposure_m','warning_clearance_m')})
                base = case['baseline']
                row.update(extra_seconds_vs_fastest_safe=chosen['duration_s']-fastest,
                           detour_seconds_vs_baseline=chosen['duration_s']-base['duration_s'],
                           distance_detour_pct=100*(chosen['distance_m']/base['distance_m']-1) if base['distance_m'] else None)
            rows.append(row)
    frame = pd.DataFrame(rows)
    dev = frame[(frame.cohort=='development') & frame.selected_id.notna() & frame.policy.isin(['budget60','budget120'])]
    if dev.empty:
        raise ValueError('No development candidates; cannot select budget')
    stats = dev.groupby('policy')[['warning_exposure_m','duration_s']].mean().reset_index()
    stats['tie_priority'] = stats['policy'].map({'budget60':0, 'budget120':1})
    selected = stats.sort_values(['warning_exposure_m','duration_s','tie_priority']).iloc[0]['policy']
    selection = {'selected_budget_policy':selected, 'selected_on':'development only',
                 'case_manifest_sha256':digest(OUT/'case_manifest.json'), 'lock':lock}
    selection_path = OUT/'selection_lock.json'
    if selection_path.exists() and json.loads(selection_path.read_text(encoding='utf-8')) != selection:
        raise ValueError('Existing routing budget selection changed')
    save_json(selection_path, selection)
    frame.to_csv(OUT/'ranking_comparison.csv', index=False)
    summaries = []
    for (cohort,policy), group in frame.groupby(['cohort','policy']):
        eligible = group.baseline_red_affected.eq(True) & ~group.endpoint_blocked.eq(True)
        ready = group.selected_id.notna()
        summaries.append({'cohort':cohort,'policy':policy,'cases':len(group),'selected_cases':int(ready.sum()),
                          'affected_eligible':int(eligible.sum()),'avoided_affected':int((eligible & ready).sum()),
                          'endpoint_blocked':int(group.endpoint_blocked.eq(True).sum()),
                          'zero_amber_selected':int((ready & group.warning_exposure_m.eq(0)).sum()),
                          'mean_exposure_m_on_selected':float(group.loc[ready,'warning_exposure_m'].mean()),
                          'mean_extra_seconds_fastest_safe':float(group.loc[ready,'extra_seconds_vs_fastest_safe'].mean())})
    pd.DataFrame(summaries).to_csv(OUT/'ranking_summary.csv', index=False)
    save_json(OUT/'completion.json',{'complete':True,'lock':lock,'at_utc':utc_now(),'selection':selection})
    print(pd.DataFrame(summaries).to_string(index=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--phase',choices=['collect','evaluate','all'],default='all')
    args = parser.parse_args()
    config = json.loads(PROTOCOL.read_text(encoding='utf-8'))
    OUT.mkdir(parents=True,exist_ok=True)
    lock = {'protocol_sha256':digest(PROTOCOL), 'code_sha256':digest(__file__),
            'metrics_sha256':digest(Path(__file__).with_name('routing_metrics.py')),
            'backend_routing_sha256':digest(REPO/'backend/app/routing.py')}
    path = OUT/'run_lock.json'
    if path.exists() and json.loads(path.read_text(encoding='utf-8')) != lock:
        raise ValueError('Routing protocol/code changed; do not overwrite a locked run')
    save_json(path,lock)
    if args.phase in ('collect','all'):
        collect(config,lock)
    if args.phase in ('evaluate','all'):
        evaluate(config,lock)


if __name__ == '__main__':
    main()
