from pathlib import Path
import numpy as np
from research_horizons.common import (ROOT, OUT as PREVIOUS, SPLITS, STEP_NS, read, digest,
    save_json, utc_now, immutable_json, atomic_npz, verify_previous)

HERE = Path(__file__).parent
OUT = ROOT / 'research_revision/output/pluvial_prewarning_v1'
HORIZONS = (10, 15, 30)

def verify_frozen():
    report = verify_previous()
    files = read(PREVIOUS / 'frozen_artifacts.json')['files']
    bad = [p for p,h in files.items() if not Path(p).is_file() or digest(p) != h]
    if bad:
        raise ValueError(f'Previous horizon study changed: {bad}')
    return {**report, 'horizon_study': len(files)}

def load_data():
    manifest = read(OUT / 'dataset_manifest.json')
    lock = read(OUT / 'dataset_lock.json')
    if not manifest['complete'] or digest(OUT / 'dataset_lock.json') != manifest['lock_sha256']:
        raise ValueError('Incomplete dataset')
    for path, sha in lock['code_sha256'].items():
        if digest(path) != sha: raise ValueError(f'Dataset source changed: {path}')
    if digest(HERE / 'protocol.json') != lock['protocol_sha256']:
        raise ValueError('Protocol changed')
    for name, sha in manifest['artifacts'].items():
        if digest(OUT / name) != sha: raise ValueError(f'Dataset artifact changed: {name}')
    with np.load(OUT / 'windows.npz', allow_pickle=False) as z:
        data = {k: z[k] for k in z.files}
    with np.load(OUT / 'onsets.npz', allow_pickle=False) as z:
        events = {k: z[k] for k in z.files}
    if data['X'].shape[1] != 17 or data['risk'].shape != (len(data['X']), 3):
        raise ValueError('Wrong dimensions')
    if not (data['X'][:, 0] < 10).all(): raise ValueError('Current-depth eligibility changed')
    return data, events
