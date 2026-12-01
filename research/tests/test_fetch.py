import hashlib
import io
import pytest
from research.fetch import fetch_file


class Response(io.BytesIO):
    def __init__(self, body, status=200, content_range=None):
        super().__init__(body)
        self.status = status
        self.headers = {'Content-Range':content_range} if content_range else {}


def item(body):
    return {'key':'month.csv','size':len(body),'checksum':'md5:'+hashlib.md5(body).hexdigest(),
            'links':{'self':'https://example.test/file'}}


def test_resume_valid_range_preserves_prefix(tmp_path,monkeypatch):
    body = b'first-second-third'
    (tmp_path/'month.csv.part').write_bytes(body[:6])
    def open_request(request,timeout):
        assert request.headers['Range'] == 'bytes=6-'
        return Response(body[6:],206,f'bytes 6-{len(body)-1}/{len(body)}')
    monkeypatch.setattr('urllib.request.urlopen',open_request)
    result = fetch_file(item(body),tmp_path,tmp_path/'STOP')
    assert (tmp_path/'month.csv').read_bytes() == body and result['status'] == 'verified'
    assert not (tmp_path/'month.csv.part').exists()


def test_server_ignoring_range_restarts_instead_of_appending(tmp_path,monkeypatch):
    body = b'new whole content'
    (tmp_path/'month.csv.part').write_bytes(body[:4])
    monkeypatch.setattr('urllib.request.urlopen',lambda *a,**kw:Response(body))
    fetch_file(item(body),tmp_path,tmp_path/'STOP')
    assert (tmp_path/'month.csv').read_bytes() == body


def test_invalid_range_or_checksum_never_promotes_partial(tmp_path,monkeypatch):
    body = b'abcdef'
    partial = tmp_path/'month.csv.part'
    partial.write_bytes(b'abc')
    monkeypatch.setattr('urllib.request.urlopen',lambda *a,**kw:Response(b'def',206,'bytes 1-3/6'))
    with pytest.raises(ValueError,match='Content-Range'):
        fetch_file(item(body),tmp_path,tmp_path/'STOP')
    assert partial.read_bytes() == b'abc' and not (tmp_path/'month.csv').exists()
    monkeypatch.setattr('urllib.request.urlopen',lambda *a,**kw:Response(b'badbad'))
    with pytest.raises(ValueError,match='checksum'):
        fetch_file(item(body),tmp_path,tmp_path/'STOP')
    assert not (tmp_path/'month.csv').exists()


def test_stop_and_existing_mismatch_preserve_files(tmp_path):
    stop = tmp_path/'STOP'
    stop.write_text('stop')
    with pytest.raises(InterruptedError):
        fetch_file(item(b'abc'),tmp_path,stop)
    (tmp_path/'month.csv').write_bytes(b'bad')
    with pytest.raises(ValueError,match='Existing file'):
        fetch_file(item(b'abc'),tmp_path,stop)
    assert (tmp_path/'month.csv').read_bytes() == b'bad'
