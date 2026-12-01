import json
from pathlib import Path
from research.common import ROOT, OUTPUT as V1, digest, save_json, utc_now

OUT = ROOT / 'research_revision/output/floodnet_v2'
HERE = Path(__file__).parent


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def immutable_json(path, value):
    if Path(path).exists():
        if read(path) != value:
            raise ValueError(f'Existing lock differs: {path}; start a new version')
    else:
        save_json(path, value)


def verify_protected():
    snapshot = read(OUT / 'protected_v1.json')
    exceptions = read(OUT/'observed_external_changes.json') if (OUT/'observed_external_changes.json').exists() else {}
    changed = [p for p, expected in snapshot['files'].items()
               if not Path(p).is_file() or digest(p) != exceptions.get(p,{}).get('observed_sha256',expected)]
    if changed:
        raise ValueError(f'Protected files changed: {changed}')
    return len(snapshot['files'])
