"""Reproducible three-method comparison; no external routing calls or DB writes."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import platform
import statistics
import sys
from time import perf_counter

REPO=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(REPO/'backend'))
from pyproj import CRS,Transformer
from shapely import transform
from shapely.geometry import LineString,shape
from shapely.ops import unary_union
from app.routing import _evaluate_warning_risk,_linear_length_m
from app.route_ranking import rank_candidates,RANKING_VERSIONS
from research_route_comparison.reference_rankers import baseline,minmax
from research_route_comparison.scenarios import controlled_cases


def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
def csv_out(path,rows):
    if not rows:return
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)


def historical_cases(folder):
    manifest=json.loads((folder/'case_manifest.json').read_text(encoding='utf-8'))
    assert manifest['complete']
    for item in manifest['cases']:
        path=folder/'cases'/f"{item['case_id']}.json"
        assert digest(path)==item['sha256'],path
        case=json.loads(path.read_text(encoding='utf-8'))
        base=case.get('baseline')
        valid_base=bool(base and base['snap_start_m']<=50 and base['snap_end_m']<=50)
        reason='invalid_or_missing_baseline_snap' if not valid_base else ('endpoint_blocked' if case['endpoint_blocked'] else None)
        features=[{'type':'Feature','geometry':g,'properties':{'station_id':f'zone{i}','name':f'zone{i}','source':'demo','water_depth_cm':15,'warning_threshold_cm':10,'danger_threshold_cm':20}} for i,g in enumerate(case['snapshot']['amber'])]
        yield {'case_id':case['case_id'],'cohort':case['cohort'],'scenario':case['layout'],'vehicle':'car',
               'start':case['od']['start'],'end':case['od']['end'],'candidates':case['candidates'],
               'warning_features':features,'red_geometries':case['snapshot']['red'],'eligible':reason is None,'exclusion_reason':reason,
               'baseline_amber_affected':case['baseline_amber_affected'],'baseline_red_affected':case['baseline_red_affected'],
               'source':'historical Hanoi geometry/ETA; synthetic equal-depth amber assignment'}


def measure(case,decay=50,factor=1):
    warnings=[(shape(f['geometry']),f['properties']) for f in case['warning_features']]
    metric=[]
    for zone,_ in warnings:
        p=zone.centroid
        project=Transformer.from_crs('EPSG:4326',CRS.from_proj4(f'+proj=aeqd +lat_0={p.y} +lon_0={p.x} +datum=WGS84 +units=m'),always_xy=True).transform
        metric.append((project,transform(zone,project,interleaved=False)))
    red=unary_union([shape(g) for g in case['red_geometries']])
    results=[]
    for c in case['candidates']:
        line=shape(c['geometry'])
        checked=LineString([case['start'],*line.coords,case['end']])
        exposure,dwe,clearance,risk,stations=_evaluate_warning_risk(checked,warnings,metric,factor,decay)
        # Respect the recorded snap/admissibility flags and recheck the same red geometry for every method.
        intersects=not red.is_empty and checked.intersects(red)
        hard_safe=c.get('hard_safe',True) and not intersects
        results.append({'id':c['id'],'duration_s':c['duration_s'],'distance_m':c.get('distance_m',_linear_length_m(line)),
            'hard_safe':hard_safe,'red_intersects':intersects,'warning_exposure_m':exposure,'depth_weighted_exposure_m':dwe,
            'warning_intersects':bool(stations),'clearance_risk':risk,'nearest_warning_zone_distance_m':clearance})
    return results


def select(method,pool,protocol,factor=1,penalty=None):
    if method=='budget_exposure_v1':return baseline(pool,protocol['budget_seconds'])
    if method=='group_minmax_shared_v1':return minmax(pool,tuple(protocol['minmax_weights'][k] for k in ('exposure','clearance','time')))
    assert method=='budget_depth_clearance_v2'==RANKING_VERSIONS['budget']
    return rank_candidates(pool,'budget',protocol['budget_seconds'],clearance_penalty_s=protocol['clearance_penalty_seconds'] if penalty is None else penalty,vehicle_sensitivity=factor)


def summary(rows,cohort,method,subset='eligible'):
    group=[r for r in rows if r['cohort']==cohort and r['method']==method and r['eligible']]
    if subset=='amber_affected':group=[r for r in group if r['baseline_amber_affected']]
    if subset=='red_affected':group=[r for r in group if r['baseline_red_affected']]
    selected=[r for r in group if not r['refusal']]
    def mean(key):
        values=[r[key] for r in selected if r[key] is not None]
        return statistics.fmean(values) if values else None
    return {'cohort':cohort,'subset':subset,'method':method,'eligible_cases':len(group),'selected':len(selected),
            'refusals':len(group)-len(selected),'zero_exposure':sum(r['warning_exposure_m']==0 for r in selected),
            'no_warning_intersection':sum(not r['warning_intersects'] for r in selected),
            'red_intersections':sum(r['red_intersects'] for r in selected),'budget_exceeded':sum(r['budget_exceeded'] for r in selected),
            'mean_exposure_m':mean('warning_exposure_m'),'mean_weighted_exposure_m':mean('depth_weighted_exposure_m'),
            'mean_extra_s':mean('extra_duration_s_vs_fastest'),'max_extra_s':max((r['extra_duration_s_vs_fastest'] for r in selected),default=None),
            'mean_clearance_m':mean('nearest_warning_zone_distance_m'),'median_decision_ms':statistics.median([r['decision_latency_ms'] for r in selected]) if selected else None}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--frozen-dir',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();out=args.output;out.mkdir(parents=True,exist_ok=True)
    protocol_path=Path(__file__).with_name('protocol.json');protocol=json.loads(protocol_path.read_text(encoding='utf-8'))
    paths=list(Path(__file__).parent.glob('*.py'))+[protocol_path,REPO/'backend/app/route_ranking.py',REPO/'backend/app/routing.py']
    lock={'protocol_sha256':digest(protocol_path),'source_hashes':{p.relative_to(REPO).as_posix():digest(p) for p in sorted(paths)},
          'frozen_manifest_sha256':digest(args.frozen_dir/'case_manifest.json'),'python':platform.python_version()}
    lockpath=out/'run_lock.json'
    if lockpath.exists():assert json.loads(lockpath.read_text(encoding='utf-8'))==lock,'Use a new output directory after changing protocol/code.'
    else:save(lockpath,lock)
    cases=list(historical_cases(args.frozen_dir))+list(controlled_cases(protocol))
    assert len(cases)==protocol['historical']['case_count']+len(protocol['controlled']['scenarios'])*len(protocol['controlled']['vehicles'])
    save(out/'inputs.json',cases)
    rows=[];pool_records=[];sensitivity=[]
    for case in cases:
        factor=protocol['vehicle_sensitivity'][case['vehicle']]
        started=perf_counter();pool=measure(case,protocol['clearance_decay_m'],factor);feature_ms=(perf_counter()-started)*1000
        pool_records.append({'case_id':case['case_id'],'feature_latency_ms':feature_ms,'candidates':pool})
        safe=[c for c in pool if c['hard_safe']]
        fastest=min((c['duration_s'] for c in safe),default=None)
        for method in protocol['methods']:
            # Median of repeated pure rank calls; no network or geometry in this timing.
            times=[]
            selected=select(method,pool,protocol,factor) if case['eligible'] else []
            for _ in range(20):
                start=perf_counter();select(method,pool,protocol,factor);times.append((perf_counter()-start)*1000)
            choice=selected[0] if selected else None
            extra=choice['duration_s']-fastest if choice else None
            rows.append({'case_id':case['case_id'],'cohort':case['cohort'],'scenario':case['scenario'],'vehicle':case['vehicle'],
                'eligible':case['eligible'],'exclusion_reason':case['exclusion_reason'],'baseline_amber_affected':case['baseline_amber_affected'],
                'baseline_red_affected':case['baseline_red_affected'],'method':method,'selected_id':choice['id'] if choice else None,
                'refusal':choice is None,'candidate_count':len(pool),'admissible_count':len(safe),'fastest_admissible_s':fastest,
                'duration_s':choice['duration_s'] if choice else None,'extra_duration_s_vs_fastest':extra,
                **{k:choice[k] if choice else None for k in ('red_intersects','warning_intersects','warning_exposure_m','depth_weighted_exposure_m','nearest_warning_zone_distance_m')},
                'budget_exceeded':extra>protocol['budget_seconds'] if extra is not None else None,'decision_latency_ms':statistics.median(times)})
        if case['cohort']=='development' and case['eligible']:
            default=select('budget_depth_clearance_v2',pool,protocol,factor)
            for decay in protocol['sensitivity']['decay_m']:
                alternate_pool=measure(case,decay,factor)
                for penalty in protocol['sensitivity']['penalty_seconds']:
                    chosen=select('budget_depth_clearance_v2',alternate_pool,protocol,factor,penalty)
                    sensitivity.append({'case_id':case['case_id'],'decay_m':decay,'penalty_s':penalty,'selected_id':chosen[0]['id'] if chosen else None,
                                        'different_from_default':bool(chosen and default and chosen[0]['id']!=default[0]['id'])})
    summaries=[summary(rows,cohort,method,subset) for cohort in ['development','evaluation','controlled'] for subset in ['eligible','amber_affected','red_affected'] for method in protocol['methods']]
    csv_out(out/'decisions.csv',rows);csv_out(out/'summary.csv',summaries);csv_out(out/'sensitivity_development.csv',sensitivity)
    save(out/'features.json',pool_records);save(out/'summary.json',summaries)
    save(out/'verification.json',{'complete':True,'case_count':len(cases),'method_decisions':len(rows),
        'eligible_by_cohort':{cohort:sum(c['eligible'] for c in cases if c['cohort']==cohort) for cohort in ['development','evaluation','controlled']},
        'red_selected':sum(bool(r['red_intersects']) for r in rows),'combined_budget_exceeded':sum(bool(r['budget_exceeded']) for r in rows if r['method']=='budget_depth_clearance_v2'),
        'ranking_version':RANKING_VERSIONS['budget'],'input_sha256':digest(out/'inputs.json'),
        'artifacts':{p.name:digest(p) for p in out.iterdir() if p.is_file() and p.name!='verification.json'},
        'limitations':['Historical cases already inspected; controlled scenarios are synthetic.','Group formula adapted to common full-precision feature extraction.','No field safety, network latency or new independent holdout claim.','No tuned parameter selected from evaluation results.']})
    print(json.dumps([s for s in summaries if (s['cohort']=='evaluation' and s['subset']=='amber_affected') or (s['cohort']=='controlled' and s['subset']=='eligible')],ensure_ascii=False,indent=2))

if __name__=='__main__':main()
