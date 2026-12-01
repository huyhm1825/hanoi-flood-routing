"""Two-point amber/red AI-to-route replay with explicit affected denominators."""
import time
from pathlib import Path
import numpy as np
import pandas as pd
from shapely.geometry import LineString, shape
from shapely.ops import unary_union
from research.integration import choose_deployments
from research import routing_metrics as spatial
from research_v3.common import ROOT, HERE, OUT, read, digest, save_json, utc_now, immutable_json, load_data, verify_protected

DEST=ROOT/'research_revision/output/integration_v3'
ROUTES=ROOT/'research_revision/output/routing_v1'
STEP_NS=300*10**9
RANKERS=('fastest','v3','budget120')


def depth_levels(depth):
    depth=np.asarray(depth)
    if not np.isfinite(depth).all() or (depth<0).any():raise ValueError('Invalid depth')
    return (depth>=10).astype(np.int8)+(depth>=20).astype(np.int8)


def forecast_levels(current,alert):
    current,alert=np.asarray(current),np.asarray(alert)
    if current.shape!=alert.shape or not np.isin(alert,[0,1]).all():raise ValueError('Invalid aligned alert')
    return np.maximum(depth_levels(current),alert.astype(np.int8))


def encode_pair(first,second):
    first,second=np.asarray(first),np.asarray(second)
    if first.shape!=second.shape or not np.isin(first,[0,1,2]).all() or not np.isin(second,[0,1,2]).all():raise ValueError('Invalid two-point levels')
    return first*3+second


def prepare_case(case):
    points=[*case['snapshot']['red'],*case['snapshot']['amber']]
    if len(points)!=2:raise ValueError('Exactly two frozen footprints required')
    pair=case['od'];state_rows=[];latencies=[]
    checked={c['id']:LineString([pair['start'],*shape(c['geometry']).coords,pair['end']]) for c in case['candidates']}
    for code in range(9):
        levels=(code//3,code%3)
        red=[p for p,s in zip(points,levels) if s==2]
        amber=[p for p,s in zip(points,levels) if s==1]
        start=time.perf_counter()
        rows=spatial.assess_candidates(case['candidates'],pair['start'],pair['end'],red,amber,50)
        assess_ms=(time.perf_counter()-start)*1000
        red_union=unary_union([shape(z) for z in red]);any_union=unary_union([shape(z) for z,s in zip(points,levels) if s])
        for row in rows:
            line=checked[row['id']]
            row['true_red_exposure_m']=spatial.line_length_m(line.intersection(red_union))
            row['true_any_exposure_m']=spatial.line_length_m(line.intersection(any_union))
            row['true_any_intersects']=bool(line.intersects(any_union))
        state_rows.append(rows)
        latencies.append({'state':code,'assessment_ms':assess_ms})
    ids=[r['id'] for r in state_rows[0]]
    if len(set(ids))!=len(ids):raise ValueError('Duplicate route identifiers')
    start=time.perf_counter();base=spatial.select_policy(state_rows[0],'fastest');base_ms=(time.perf_counter()-start)*1000
    if base is None:raise ValueError('READY case lacks an acceptable baseline')
    baseline=ids.index(base['id']);selections={};rank_ms={};fastest_eta=[]
    for rows in state_rows:
        best=spatial.select_policy(rows,'fastest');fastest_eta.append(best['duration_s'] if best else np.nan)
    for ranker in RANKERS:
        selected=[];timing=[]
        for code,rows in enumerate(state_rows):
            start=time.perf_counter();route=spatial.select_policy(rows,ranker);elapsed=(time.perf_counter()-start)*1000
            if route is not None and not route['hard_safe']:raise AssertionError('Returned route violates predicted red guard')
            if ranker=='budget120' and route is not None and route['duration_s']>fastest_eta[code]+120+1e-6:
                raise AssertionError('Detour budget exceeded')
            selected.append(ids.index(route['id']) if route else -1)
            timing.append(latencies[code]['assessment_ms']+elapsed)
        selections[ranker]=np.asarray(selected);rank_ms[ranker]=timing
    def matrix(key,default):
        # Last column represents refusal; never count it as successful avoidance.
        return np.array([[row[key] for row in rows]+[default] for rows in state_rows])
    return {'ids':ids,'baseline':baseline,'selection':selections,'baseline_eta':base['duration_s'],
            'duration':np.array([r['duration_s'] for r in state_rows[0]]+[np.nan]),
            'red_intersects':matrix('red_intersects',False),'any_intersects':matrix('true_any_intersects',False),
            'red_exposure':matrix('true_red_exposure_m',0.),'amber_exposure':matrix('warning_exposure_m',0.),
            'any_exposure':matrix('true_any_exposure_m',0.),'fastest_hard_safe_eta':np.array(fastest_eta),
            'baseline_selection_ms':base_ms,'safe_geometry_plus_rank_ms':rank_ms,
            'state_routes':{ranker:[ids[i] if i>=0 else 'REFUSED' for i in chosen] for ranker,chosen in selections.items()}}


def score(times,predicted,truth,prepared,ranker):
    times,predicted,truth=np.asarray(times),np.asarray(predicted),np.asarray(truth)
    if times.ndim!=1 or times.shape!=predicted.shape or truth.shape!=times.shape or (np.diff(times)<=0).any():raise ValueError('Aligned ascending decisions required')
    if not np.isin(predicted,range(9)).all() or not np.isin(truth,range(9)).all():raise ValueError('Invalid state')
    chosen=prepared['selection'][ranker][predicted];refused=chosen<0;returned=~refused
    baseline=prepared['baseline']
    affected_red=prepared['red_intersects'][truth,baseline]
    affected_any=prepared['any_intersects'][truth,baseline]
    cross_red=prepared['red_intersects'][truth,chosen]
    cross_any=prepared['any_intersects'][truth,chosen]
    extra=prepared['duration'][chosen]-prepared['baseline_eta']
    budget_extra=prepared['duration'][chosen]-prepared['fastest_hard_safe_eta'][predicted]
    dry=truth==0
    switches=(np.diff(times)==STEP_NS)&(chosen[1:]!=chosen[:-1])
    row={'decisions':len(times),'returned':int(returned.sum()),'refusals':int(refused.sum()),
         'baseline_affected_red':int(affected_red.sum()),
         'avoided_affected_red':int((affected_red&returned&~cross_red).sum()),
         'missed_affected_red':int((affected_red&returned&cross_red).sum()),
         'refused_affected_red':int((affected_red&refused).sum()),
         'baseline_affected_any':int(affected_any.sum()),
         'avoided_affected_any':int((affected_any&returned&~cross_any).sum()),
         'missed_affected_any':int((affected_any&returned&cross_any).sum()),
         'refused_affected_any':int((affected_any&refused).sum()),
         'returned_in_true_red':int((returned&cross_red).sum()),
         'needless_detour_dry':int((dry&returned&(extra>1e-6)).sum()),'dry_scenario_decisions':int(dry.sum()),
         'route_switches':int(switches.sum()),'consecutive_transitions':int((np.diff(times)==STEP_NS).sum()),
         'sum_extra_eta_s':float(np.nansum(extra)),'max_extra_eta_s':float(np.nanmax(extra)) if returned.any() else None,
         'sum_budget_extra_s':float(np.nansum(budget_extra)),
         'max_budget_extra_s':float(np.nanmax(budget_extra)) if returned.any() else None,
         'sum_true_red_exposure_m':float(prepared['red_exposure'][truth,chosen].sum()),
         'sum_true_amber_exposure_m':float(prepared['amber_exposure'][truth,chosen].sum()),
         'sum_true_any_exposure_m':float(prepared['any_exposure'][truth,chosen].sum()),
         'sum_baseline_true_any_exposure_m':float(prepared['any_exposure'][truth,baseline].sum())}
    for kind in ('red','any'):
        if sum(row[f'{outcome}_affected_{kind}'] for outcome in ('avoided','missed','refused'))!=row[f'baseline_affected_{kind}']:
            raise AssertionError('Affected outcomes do not partition denominator')
    counts=np.bincount(truth*9+predicted,minlength=81).reshape(9,9)
    return row,counts


def main():
    verify_protected();data=load_data();config=read(HERE/'integration_protocol.json')
    completed=read(OUT/'training_completion.json')
    if not completed['complete']:raise ValueError('Training not complete')
    deployments=choose_deployments(data)
    if len(deployments)!=3:raise ValueError('Three preselected traces required')
    manifest=read(ROUTES/'case_manifest.json');expected={r['case_id']:r['sha256'] for r in manifest['cases']}
    cases=[];case_hashes={}
    for i in range(1,13):
        name=f'OD{i:02}_red_midpoint_amber_downstream';path=ROUTES/'cases'/f'{name}.json'
        if digest(path)!=expected[name]:raise ValueError('Frozen routing case changed')
        cases.append(read(path));case_hashes[name]=expected[name]
    test=np.flatnonzero(data['split']==2);prediction_hashes={};alerts_by_h={}
    for h in (15,30):
        path=OUT/'models'/f'h{h}'/'alerts_test_seen_exploratory.npz'
        evaluation=read(path.parent/'evaluation_manifest.json')
        if digest(path)!=evaluation['artifacts'][str(path.relative_to(OUT))]:raise ValueError('Alert artifact changed')
        prediction_hashes[str(h)]=digest(path)
        with np.load(path) as saved:
            if not np.array_equal(saved['row_index'],test):raise ValueError('Test alerts not aligned')
            alerts_by_h[h]={k:saved[k] for k in ('selected_regression','classifier','hybrid_or')}
    lock={'protocol':config,'protocol_sha256':digest(HERE/'integration_protocol.json'),'code_sha256':digest(__file__),
          'spatial_code_sha256':digest(spatial.__file__),'dataset_sha256':digest(OUT/'windows.npz'),
          'training_completion_sha256':digest(OUT/'training_completion.json'),'case_hashes':case_hashes,
          'prediction_hashes':prediction_hashes,'deployments':deployments}
    immutable_json(DEST/'run_lock.json',lock)
    ready=[c for c in cases if c['status']=='READY'];excluded=[{'case_id':c['case_id'],'reason':c['status']} for c in cases if c['status']!='READY']
    prepared={};latency=[]
    for case in ready:
        print({'prepare_geometry':case['case_id']},flush=True)
        result=prepare_case(case);prepared[case['case_id']]=result
        for ranker,values in result['safe_geometry_plus_rank_ms'].items():
            for state,elapsed in enumerate(values):latency.append({'case_id':case['case_id'],'ranker':ranker,'state':state,'geometry_plus_rank_ms':elapsed,'baseline_selection_ms':result['baseline_selection_ms']})
    rows=[];confusions=[];coverage=[]
    for a in range(3):
        b=(a+1)%3;dep1,dep2=deployments[a],deployments[b]
        positions1=np.flatnonzero(data['deployment_index'][test]==dep1['index']);positions2=np.flatnonzero(data['deployment_index'][test]==dep2['index'])
        times,p1,p2=np.intersect1d(data['decision_ns'][test[positions1]],data['decision_ns'][test[positions2]],assume_unique=True,return_indices=True)
        pos1,pos2=positions1[p1],positions2[p2];i1,i2=test[pos1],test[pos2]
        pairing=f'{dep1["id"]}__{dep2["id"]}'
        coverage.append({'pairing':pairing,'first_test_rows':len(positions1),'second_test_rows':len(positions2),'aligned_decisions':len(times)})
        if not len(times):raise ValueError('Chosen pair has no aligned test coverage; do not silently replace')
        current1,current2=data['X'][i1,0],data['X'][i2,0]
        for j,h in enumerate((15,30)):
            truth=encode_pair(depth_levels(data['y'][i1,j]),depth_levels(data['y'][i2,j]))
            prediction=alerts_by_h[h]
            states={'sensor_only':encode_pair(depth_levels(current1),depth_levels(current2))}
            for name,key in [('regression_plus_sensor','selected_regression'),('classifier_plus_sensor','classifier'),('hybrid_plus_sensor','hybrid_or')]:
                states[name]=encode_pair(forecast_levels(current1,prediction[key][pos1]),forecast_levels(current2,prediction[key][pos2]))
            for policy,predicted in states.items():
                # Store compact complete truth/prediction state counts, not a huge repeated decision CSV.
                for identifier,geometry in prepared.items():
                    for ranker in RANKERS:
                        metric,counts=score(times,predicted,truth,geometry,ranker)
                        rows.append({'horizon_minutes':h,'pairing':pairing,'case_id':identifier,'ai_policy':policy,'ranker':ranker,**metric})
                    confusions.append({'horizon_minutes':h,'pairing':pairing,'case_id':identifier,'ai_policy':policy,'counts_truth_by_prediction':counts.tolist()})
    table=pd.DataFrame(rows);table.to_csv(DEST/'metrics.csv',index=False)
    keys=['horizon_minutes','ai_policy','ranker']
    maxima=['max_extra_eta_s','max_budget_extra_s'];sums=[c for c in table.columns if c not in keys+['pairing','case_id']+maxima]
    grouped=table.groupby(keys)
    total=grouped[sums].sum().join(grouped[maxima].max()).reset_index()
    for kind in ('red','any'):
        total[f'avoidance_rate_affected_{kind}']=total[f'avoided_affected_{kind}']/total[f'baseline_affected_{kind}'].replace(0,np.nan)
    total['mean_extra_eta_s_returned']=total.sum_extra_eta_s/total.returned.replace(0,np.nan)
    total['mean_true_any_exposure_m_returned']=total.sum_true_any_exposure_m/total.returned.replace(0,np.nan)
    total.to_csv(DEST/'policy_summary.csv',index=False)
    pd.DataFrame(latency).to_csv(DEST/'component_latency.csv',index=False)
    save_json(DEST/'state_confusions.json',confusions)
    save_json(DEST/'state_route_choices.json',{name:values['state_routes'] for name,values in prepared.items()})
    artifacts={name:digest(DEST/name) for name in ('metrics.csv','policy_summary.csv','component_latency.csv','state_confusions.json','state_route_choices.json')}
    save_json(DEST/'completion.json',{'complete':True,'at_utc':utc_now(),'run_lock_sha256':digest(DEST/'run_lock.json'),
              'artifacts':artifacts,'ready_cases':len(ready),'excluded_cases':excluded,'pair_coverage':coverage,
              'unique_test_sensor_decisions_in_selected_traces':int(sum((data['deployment_index'][test]==d['index']).sum() for d in deployments)),
              'response_latency_scope':config['latency'],'limitations':config['limitations'],
              'protected_files_verified':verify_protected(),'deployed_to_web':False})
    print(total[keys+['decisions','baseline_affected_red','avoided_affected_red','needless_detour_dry','mean_extra_eta_s_returned']].to_string(index=False),flush=True)


if __name__=='__main__':main()
