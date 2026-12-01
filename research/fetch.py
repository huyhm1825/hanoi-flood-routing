"""Checksum-verified, resumable downloads of the fixed official archive."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import re
import time
import urllib.request

from research.common import DATA, OUTPUT, PROTOCOL_PATH, digest, read_protocol, save_json, utc_now


def fetch_file(item, directory, stop_file):
    path = directory / item['key']
    assert path.name == item['key'] and '/' not in item['key'] and '\\' not in item['key']
    expected = item['checksum'].removeprefix('md5:')
    if path.exists():
        if path.stat().st_size != item['size'] or digest(path, 'md5') != expected:
            raise ValueError(f'Existing file does not match source: {path.name}; preserve and inspect')
        return {'file': path.name, 'size': item['size'], 'md5': expected, 'sha256': digest(path), 'status': 'verified'}
    partial = path.with_suffix('.csv.part')
    started = time.perf_counter()
    for attempt in range(4):
        if stop_file.exists():
            raise InterruptedError('STOP_FETCH requested; partial file retained for resume')
        offset = partial.stat().st_size if partial.exists() else 0
        if offset == item['size']:
            break
        if offset > item['size']:
            raise ValueError(f'Partial exceeds official file size: {partial.name}')
        headers = {'User-Agent': 'FloodResearch/1.0 (academic local analysis)'}
        if offset:
            headers['Range'] = f'bytes={offset}-'
        request = urllib.request.Request(item['links']['self'], headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                mode = 'wb'
                if response.status == 206:
                    match = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)', response.headers.get('Content-Range', ''))
                    if not match or int(match[1]) != offset or int(match[3]) != item['size']:
                        raise ValueError('Invalid Content-Range; refusing to append')
                    mode = 'ab'
                elif response.status != 200:
                    raise ValueError(f'Unexpected HTTP {response.status}')
                with partial.open(mode) as output:
                    downloaded = offset if mode == 'ab' else 0
                    last_report = downloaded
                    while chunk := response.read(1024 * 1024):
                        if stop_file.exists():
                            raise InterruptedError('STOP_FETCH requested; partial retained')
                        output.write(chunk)
                        downloaded += len(chunk)
                        if downloaded > item['size']:
                            raise ValueError('Response exceeds official file size')
                        if downloaded - last_report >= 64 * 1024 * 1024:
                            print(json.dumps({'file': path.name, 'downloaded_bytes': downloaded, 'total_bytes': item['size']}), flush=True)
                            last_report = downloaded
            if partial.stat().st_size == item['size']:
                break
        except (OSError, TimeoutError) as exc:
            if isinstance(exc, InterruptedError) or attempt == 3:
                raise
            time.sleep(min(2 ** attempt, 8))
    if not partial.exists() or partial.stat().st_size != item['size'] or digest(partial, 'md5') != expected:
        raise ValueError(f'Incomplete download or checksum mismatch: {path.name}')
    partial.replace(path)
    return {'file': path.name, 'size': item['size'], 'md5': expected, 'sha256': digest(path),
            'status': 'verified', 'download_seconds': round(time.perf_counter() - started, 3)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workers', type=int, choices=(1, 2), default=2)
    parser.add_argument('--limit', type=int, help='Smoke only; incomplete archive is never marked complete')
    args = parser.parse_args()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    DATA.mkdir(parents=True, exist_ok=True)
    config = read_protocol()
    metadata_path = OUTPUT / 'source_record.json'
    if not metadata_path.exists():
        metadata = json.load(urllib.request.urlopen(config['source_api'], timeout=45))
        save_json(metadata_path, metadata)
    metadata = json.loads(metadata_path.read_text(encoding='utf-8'))
    files = sorted(metadata['files'], key=lambda entry: entry['size'])
    assert len(files) == 36 and all(entry['key'].endswith('.csv') for entry in files)
    if args.limit is not None:
        files = files[:args.limit]
    manifest_path = OUTPUT / 'source_manifest.json'
    previous = json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.exists() else {}
    verified = {x['file']: x for x in previous.get('files', []) if x.get('status') == 'verified'}
    manifest = {'protocol_id': config['protocol_id'], 'protocol_sha256': digest(PROTOCOL_PATH),
                'source_metadata_sha256': digest(metadata_path), 'record': config['source_record'],
                'expected_file_count': 36, 'expected_total_bytes': sum(x['size'] for x in metadata['files']),
                'started_at_utc': previous.get('started_at_utc', utc_now()), 'complete': False,
                'license_note': 'Raw retained locally under CC BY-NC-SA 4.0 plus FloodNet agreement; see day1_data_audit', 'files': list(verified.values())}
    save_json(manifest_path, manifest)
    errors = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        pending = {pool.submit(fetch_file, item, DATA, OUTPUT / 'STOP_FETCH'): item['key'] for item in files}
        for future in as_completed(pending):
            try:
                record = future.result()
                verified[record['file']] = record
                print(json.dumps({'verified': len(verified), 'expected': 36, **record}), flush=True)
            except Exception as exc:
                errors.append({'file': pending[future], 'error': str(exc)})
                print(json.dumps(errors[-1]), flush=True)
            manifest.update(files=sorted(verified.values(), key=lambda x: x['file']), errors=errors,
                            updated_at_utc=utc_now(), complete=len(verified) == 36 and not errors)
            save_json(manifest_path, manifest)
    if errors:
        raise SystemExit(1)
    print(json.dumps({'complete': manifest['complete'], 'verified_files': len(verified)}), flush=True)


if __name__ == '__main__':
    main()
