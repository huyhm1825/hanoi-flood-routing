"""Audit denominator exclusions without changing any locked case or result."""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from research.common import ROOT, digest, save_json, utc_now

OUT = ROOT / 'research_revision/output/routing_v1'


def main():
    manifest_path = OUT / 'case_manifest.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    if not manifest['complete']:
        raise ValueError('Collection incomplete')
    cases = []
    for entry in manifest['cases']:
        path = OUT / 'cases' / f"{entry['case_id']}.json"
        if digest(path) != entry['sha256']:
            raise ValueError('Frozen case changed')
        case = json.loads(path.read_text(encoding='utf-8'))
        base = case.get('baseline')
        valid_snap = base is not None and max(base['snap_start_m'],base['snap_end_m']) <= 50
        cases.append({'case_id':case['case_id'],'cohort':case['cohort'],'status':case['status'],
                      'valid_baseline':valid_snap,'baseline_red_affected':case.get('baseline_red_affected'),
                      'baseline_amber_affected':case.get('baseline_amber_affected'),
                      'endpoint_blocked':case.get('endpoint_blocked',False)})
    info = pd.DataFrame(cases)
    frame = pd.read_csv(OUT/'ranking_comparison.csv')
    frame = frame.merge(info[['case_id','valid_baseline']],on='case_id',validate='many_to_one')
    rows = []
    for (cohort,policy), group in frame.groupby(['cohort','policy']):
        valid = group.valid_baseline & ~group.endpoint_blocked.eq(True)
        affected = valid & group.baseline_red_affected.eq(True)
        amber = valid & group.baseline_amber_affected.eq(True)
        selected = group.selected_id.notna()
        rows.append({'cohort':cohort,'policy':policy,'all_cases':len(group),
                     'invalid_baseline_snap_cases':int((~group.valid_baseline).sum()),
                     'endpoint_blocked_after_valid_snap':int((group.valid_baseline & group.endpoint_blocked.eq(True)).sum()),
                     'valid_nonblocked_cases':int(valid.sum()),
                     'red_affected_valid_nonblocked':int(affected.sum()),
                     'avoided_red_affected':int((affected & selected).sum()),
                     'avoidance_rate_valid_affected':float((affected & selected).sum()/affected.sum()) if affected.any() else None,
                     'amber_affected_valid_nonblocked':int(amber.sum()),
                     'zero_amber_on_amber_affected':int((amber & selected & group.warning_exposure_m.eq(0)).sum()),
                     'mean_exposure_m_amber_affected':float(group.loc[amber & selected,'warning_exposure_m'].mean()),
                     'mean_extra_s_amber_affected':float(group.loc[amber & selected,'extra_seconds_vs_fastest_safe'].mean()),
                     'max_extra_s_any_selected':float(group.loc[selected,'extra_seconds_vs_fastest_safe'].max())})
    audit = pd.DataFrame(rows)
    audit.to_csv(OUT/'ranking_denominator_audit.csv',index=False)
    queries = [json.loads(path.read_text(encoding='utf-8')) for path in (OUT/'raw_queries').glob('*.json')]
    latencies = [r['latency_ms'] for r in queries]
    report = {'created_at_utc':utc_now(), 'case_manifest_sha256':digest(manifest_path),
              'original_results_preserved':True,
              'denominator_note':'Original ranking_summary affected_eligible includes invalid baseline snaps. Use this audited table for valid-route avoidance, and report all 48 cases plus exclusions.',
              'evaluation_case_status':info[info.cohort=='evaluation'].status.value_counts().to_dict(),
              'development_case_status':info[info.cohort=='development'].status.value_counts().to_dict(),
              'unique_router_queries':len(queries),'query_status_counts':pd.Series([r['status'] for r in queries]).value_counts().to_dict(),
              'router_request_latency_ms':{'median':float(np.median(latencies)),'p95':float(np.quantile(latencies,.95))},
              'selected_budget':json.loads((OUT/'selection_lock.json').read_text(encoding='utf-8'))['selected_budget_policy'],
              'limitations':['Only 10 evaluation OD pairs have acceptable baseline snaps. 48 planned cases are not 48 independent successful routes.',
                             'Development selection uses 2 valid OD pairs; it is provisional evidence, not universal optimality.',
                             'Endpoint exclusion and source/query errors are reported separately, not silently discarded.',
                             'Synthetic circles on real router geometries, not a field flood experiment.']}
    save_json(OUT/'audit_findings.json',report)
    print(json.dumps(report,ensure_ascii=False,indent=2),flush=True)
    print(audit[audit.cohort=='evaluation'].to_string(index=False),flush=True)


if __name__=='__main__':
    main()
