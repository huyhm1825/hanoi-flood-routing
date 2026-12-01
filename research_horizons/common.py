from pathlib import Path
import numpy as np
from research_v3.common import (ROOT, OUT as V3, SPLITS, read, digest, save_json,
    utc_now, immutable_json, atomic_npz, verify_protected)

HERE = Path(__file__).parent
OUT = ROOT / 'research_revision/output/floodnet_horizons_v1'
HORIZONS = (5, 10, 15, 30)
STEP_NS = 300_000_000_000

def verify_previous():
    count = verify_protected()
    files = read(V3 / 'frozen_artifacts.json')['files']
    changed = [p for p, h in files.items() if not Path(p).is_file() or digest(p) != h]
    if changed:
        raise ValueError(f'Frozen v3 changed: {changed}')
    return {'previous': count, 'v3': len(files)}

def load_data():
    manifest = read(OUT / 'dataset_manifest.json')
    lock = read(OUT / 'dataset_lock.json')
    if not manifest['complete'] or digest(OUT / 'dataset_lock.json') != manifest['lock_sha256']:
        raise ValueError('Invalid dataset lock')
    for path, expected in lock['code_sha256'].items():
        if digest(path) != expected:
            raise ValueError(f'Dataset source changed: {path}')
    if digest(HERE / 'protocol.json') != lock['protocol_sha256']:
        raise ValueError('Protocol changed')
    for name, expected in manifest['artifacts'].items():
        if digest(OUT / name) != expected:
            raise ValueError(f'Dataset artifact changed: {name}')
    with np.load(OUT / 'windows.npz', allow_pickle=False) as z:
        data = {k: z[k] for k in z.files}
    with np.load(OUT / 'onsets.npz', allow_pickle=False) as z:
        onsets = {k: z[k] for k in z.files}
    if data['X'].shape[1] != 17 or data['y'].shape != (len(data['X']), 4):
        raise ValueError('Wrong dataset shape')
    if tuple(data['horizons_minutes']) != HORIZONS:
        raise ValueError('Wrong horizon order')
    return data, onsets
