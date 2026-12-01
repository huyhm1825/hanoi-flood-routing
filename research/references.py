"""Verify bibliographic metadata against the DOI registry; never fabricate missing fields."""
from concurrent.futures import ThreadPoolExecutor,as_completed
import json
from pathlib import Path
import urllib.parse
import urllib.request
import unicodedata

from research.common import ROOT,save_json,utc_now

DEST=ROOT/'research_revision/output/analysis/references'


def retrieve(entry):
    path=DEST/'metadata'/f"{entry['key']}.json"
    if path.exists():
        metadata=json.loads(path.read_text(encoding='utf-8'))
    else:
        url='https://api.crossref.org/works/'+urllib.parse.quote(entry['doi'],safe='')
        request=urllib.request.Request(url,headers={'User-Agent':'FloodResearch/1.0 (academic bibliography verification)'})
        with urllib.request.urlopen(request,timeout=30) as response:
            metadata=json.load(response)['message']
        save_json(path,metadata)
    title=metadata['title'][0]
    normalize=lambda text: ''.join(c for c in unicodedata.normalize('NFKC',text).casefold() if c.isalnum())
    if normalize(entry['title_contains']) not in normalize(title):
        raise ValueError(f"Title mismatch: {entry['key']} -> {title}")
    if metadata['DOI'].casefold()!=entry['doi'].casefold():
        raise ValueError('DOI mismatch')
    authors=[{'given':a.get('given',''),'family':a.get('family',a.get('name',''))} for a in metadata.get('author',[])]
    return {**entry,'title':title,'authors':authors,'venue':metadata.get('container-title',[]),
            'volume':metadata.get('volume'),'issue':metadata.get('issue'),'pages':metadata.get('page'),
            'article_number':metadata.get('article-number'),'published':metadata.get('published'),
            'publisher':metadata.get('publisher'),'url':metadata.get('URL'),
            'metadata_verified':True,'claim_verified':entry['read_status'] not in ('metadata only','publisher search abstract only; full page unavailable')}


def main():
    DEST.mkdir(parents=True,exist_ok=True)
    seeds=json.loads(Path(__file__).with_name('references_seed.json').read_text(encoding='utf-8'))
    records,errors=[],[]
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending={pool.submit(retrieve,entry):entry for entry in seeds}
        for future in as_completed(pending):
            try:
                result=future.result();records.append(result)
                print(json.dumps({'key':result['key'],'title':result['title'],'verified':True}),flush=True)
            except Exception as error:
                record={'key':pending[future]['key'],'doi':pending[future]['doi'],'error':str(error)}
                errors.append(record);print(json.dumps(record),flush=True)
    save_json(DEST/'bibliography_manifest.json',{'at_utc':utc_now(),'records':sorted(records,key=lambda r:r['key']),
                                               'errors':errors,'note':'Metadata verification is not full-text claim verification. Read each cited passage before relying on its claims.'})


if __name__=='__main__':main()
