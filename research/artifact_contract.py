"""Read-only cross-stage provenance checks; does not alter training locks."""
import json
from pathlib import Path
from research.common import OUTPUT,digest


def completed_alert_context(base_context):
    expected={**base_context,'alert_code_sha256':{name:digest(Path(__file__).with_name(name)) for name in ('alerts.py','events.py')}}
    completion=json.loads((OUTPUT/'alerts/completion.json').read_text(encoding='utf-8'))
    threshold_path=OUTPUT/'alerts/threshold_lock.json'
    threshold=json.loads(threshold_path.read_text(encoding='utf-8'))
    if not completion['complete'] or completion['context']!=expected or threshold['context']!=expected:
        raise ValueError('Matching completed alert run required')
    if digest(threshold_path)!=completion['threshold_lock_sha256']:
        raise ValueError('Alert threshold lock changed after completion')
    return expected
