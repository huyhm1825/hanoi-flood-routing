import json
from pathlib import Path

from research.common import ROOT, DATA, OUTPUT as V1, digest, save_json, utc_now

HERE = Path(__file__).parent
OUT = ROOT / 'research_revision/output/floodnet_v3'
SPLITS = ('train', 'validation', 'test_seen_exploratory', 'legacy_seen_exploratory')


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def immutable_json(path, value):
    path = Path(path)
    if path.exists():
        if read(path) != value:
            raise ValueError(f'Existing lock differs: {path}; use a new version')
    else:
        save_json(path, value)


def verify_protected():
    saved = read(OUT / 'protected_previous.json')
    changed = [p for p, h in saved['files'].items() if not Path(p).is_file() or digest(p) != h]
    if changed:
        raise ValueError(f'Protected prior artifacts changed: {changed}')
    return len(saved['files'])


def atomic_npz(path, **arrays):
    import numpy as np
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    with temp.open('wb') as handle:
        np.savez_compressed(handle, **arrays)
    temp.replace(path)


def load_data():
    import numpy as np
    manifest = read(OUT / 'dataset_manifest.json')
    lock = read(OUT / 'dataset_lock.json')
    if not manifest['complete'] or digest(OUT / 'windows.npz') != manifest['dataset_sha256']:
        raise ValueError('Incomplete or modified v3 dataset')
    if digest(HERE / 'protocol.json') != lock['protocol_sha256']:
        raise ValueError('Dataset protocol changed')
    if digest(OUT / 'dataset_lock.json') != manifest['dataset_lock_sha256']:
        raise ValueError('Dataset lock changed')
    for path, expected in lock['code_sha256'].items():
        if digest(path) != expected:
            raise ValueError(f'Dataset code changed: {path}')
    with np.load(OUT / 'windows.npz', allow_pickle=False) as data:
        packed = {key: data[key] for key in data.files}
    if packed['X'].shape[1] != 17 or packed['y'].shape != (len(packed['X']), 2):
        raise ValueError('Wrong v3 dataset dimensions')
    return packed
