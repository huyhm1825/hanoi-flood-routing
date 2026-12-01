"""Run with Python 3.10+; standard library only, no server/network required."""
from pathlib import Path
import csv,json,hashlib
from route_ranking import rank_candidates
ROOT=Path(__file__).parent
manifest=json.loads((ROOT/'evidence/case_manifest.json').read_text(encoding='utf-8'))
with (ROOT/'evidence/ranking_comparison.csv').open(encoding='utf-8-sig') as f:
    expected={(r['case_id'],r['policy']):r for r in csv.DictReader(f)}
total=0
for item in manifest['cases']:
    p=ROOT/'evidence/cases'/f"{item['case_id']}.json"
    assert hashlib.sha256(p.read_bytes()).hexdigest()==item['sha256'],p.name
    case=json.loads(p.read_text(encoding='utf-8'))
    for mode,old in [('fastest','fastest'),('min_exposure','min_exposure'),('budget','budget120')]:
        result=rank_candidates(case['candidates'],mode)
        want=expected[(case['case_id'],old)]
        assert (result[0]['id'] if result else '')==want['selected_id'],(case['case_id'],mode)
        if result:
            assert result[0]['duration_s']==float(want['duration_s'])
            assert result[0]['warning_exposure_m']==float(want['warning_exposure_m'])
        total+=1
print(f'PASS: {len(manifest["cases"])} frozen cases; {total} matching selections. No new independent benchmark.')
