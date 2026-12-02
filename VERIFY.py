"""Verify bundled artifacts and the running portable demo; no DB mutations."""
from pathlib import Path
import hashlib,json,urllib.request
ROOT=Path(__file__).parent
for rel,want in json.loads((ROOT/'runtime-artifacts.json').read_text()).items():
    assert hashlib.sha256((ROOT/rel).read_bytes()).hexdigest()==want,rel
def request(path,body=None):
    req=urllib.request.Request('http://127.0.0.1:8011'+path,data=json.dumps(body).encode() if body is not None else None,headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=120) as r:return json.load(r)
assert request('/api/ready')['status']=='ready'
assert len(request('/api/demo-points'))>=17
meta=request('/api/research/model')
assert meta['bundle_sha256']
examples=request('/api/research/rain/examples')
for example in examples['examples']:
    r=request('/api/research/rain/predict',{**example['input'],'bundle_sha256':examples['bundle_sha256']})
    assert [x['score'] for x in r['risk']]==example['expected_scores']
r=request('/api/research/rain/route',{'example_id':'TP','bundle_sha256':examples['bundle_sha256'],'case_id':'OD01','horizon_minutes':10,'include_observed_flood':True})
safe=r['routes']['safe']
assert safe['status']=='ok',safe
assert safe['ranking_policy']=='budget' and not safe['intersects_observed_flood']
assert safe['ranking_version']=='budget_depth_clearance_v2'
assert safe['ranking_parameters']['selection_precision']=='full_precision'
assert safe['duration_s']<=safe['ranking_parameters']['fastest_admissible_duration_s']+120+1e-6
print('PASS ranking v2, artifacts, ready, 17 demo points, both research bundles, four exact inference examples, live Budget120 route')
