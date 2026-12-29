"""Paired study: archive-backed V1 vs deterministic routing with V1 fallback."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import os
from .agent import Chat, compact
from .grading import grade
from .pipeline import ROOT, read_rows, select, fingerprint
from .typed import typed_ask


def cases_for(dataset):
    if dataset=='regression':
        return select('all')
    if dataset=='holdout':
        return read_rows(ROOT/'benchmark/holdout.jsonl')
    raise ValueError('unknown dataset')


def saved():
    cache={}
    for folder in ['validated','test']:
        path=ROOT/'reports'/folder
        meta=json.loads((path/'config.json').read_text(encoding='utf-8'))
        prior=read_rows(path/'results.jsonl')
        if meta['fingerprint']!=fingerprint([r['case'] for r in prior],True):
            raise ValueError('archived run mismatch')
        for r in prior:
            cache[r['case']['id']]=r
    return cache


def baseline(out,dataset,workers,reuse):
    out.mkdir(exist_ok=True,parents=True)
    cases=cases_for(dataset)
    archived=saved() if reuse else {}
    client=Chat()
    if reuse and (not client.local or client.model!='qwen-local' or dataset!='regression'):
        raise ValueError('Archived rows only available for original local Qwen regression')
    meta=dict(dataset=dataset,model=client.model,endpoint=client.base,workers=workers,
              fingerprint=fingerprint(cases,True),reuse=reuse,
              format=os.getenv('RISK_FORMAT','schema'),n=len(cases))
    cfg=out/'config.json'
    if cfg.exists() and json.loads(cfg.read_text(encoding='utf8'))!=meta:
        raise ValueError('Run settings changed. Use another directory')
    cfg.write_text(json.dumps(meta,indent=2),encoding='utf8')
    path=out/'results.jsonl'
    done=read_rows(path) if path.exists() else []
    if [r['case'] for r in done]!=cases[:len(done)]:
        raise ValueError('Unexpected checkpoint')
    def infer(c):
        old=archived.get(c['id'])
        if old:
            if old['case']!=c:
                raise ValueError('Changed reference question')
            return dict(old,origin='archive')
        r=typed_ask(c['question'],Chat())
        return dict(case=c,result=r,grade=grade(c,r),origin='live')
    with path.open('a',encoding='utf8') as log, ThreadPoolExecutor(workers) as pool:
        for i in range(len(done),len(cases),workers*2):
            for r in pool.map(infer,cases[i:i+workers*2]):
                log.write(compact(r)+'\n')
                log.flush()
                print(r['case']['id'],r['origin'],flush=True)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('dataset',choices=['regression','holdout'])
    parser.add_argument('--out',required=True,type=Path)
    parser.add_argument('--workers',type=int,default=2,choices=range(1,9))
    parser.add_argument('--reuse',action='store_true')
    args=parser.parse_args()
    baseline(args.out,args.dataset,args.workers,args.reuse)


if __name__=='__main__':
    main()

