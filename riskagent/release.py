"""Release evaluation and standalone local demo. V1/V2 remain immutable archives."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import time
from .agent import Chat,compact
from .pipeline import ROOT,read_rows,fingerprint
from .study import signature,stable,score,paired,check_trace,BASE
from .grading import grade
from .typed import typed_ask
from .review import export

DEST=ROOT/'reports/release'


def answer(question, fallback=None, offline=False):
    from .boundary import resolve
    from .formulas import solve as formula
    from .quant import solve as query
    if not isinstance(question,str) or not question.strip() or len(question)>512:
        raise ValueError('Question must be 1 to 512 characters')
    start=time.perf_counter()
    for name,handler in [('policy',resolve),('formula',formula),('quant',query)]:
        trace=[]
        result=handler(question,trace)
        if result is not None:
            return dict(result,trace=trace,mode='agent',route=name,invalid=[],calls=0,
                        seconds=round(time.perf_counter()-start,6),
                        usage=dict(prompt_tokens=0,completion_tokens=0))
    if offline:
        return dict(status='insufficient',value=None,unit='none',mode='agent',
                    answer='未匹配本地规则，需复核。 / No local rule matched. Review required.',
                    trace=[],refs=[],route='offline',calls=0,invalid=[],seconds=0,
                    usage=dict(prompt_tokens=0,completion_tokens=0))
    result=deepcopy(fallback() if fallback else typed_ask(question,Chat()))
    result['original_route']=result['route']
    result['route']='fallback'
    return result


def freeze(root,create=False):
    path=root/'manifest.json'
    state=signature()
    for name in ('formulas','boundary','release'):
        file=ROOT/'riskagent'/f'{name}.py'
        state[file.relative_to(ROOT).as_posix()]=sha256(file.read_bytes()).hexdigest()
    if create:
        root.mkdir(exist_ok=True,parents=True)
        with path.open('x',encoding='utf8') as f:
            json.dump(state,f,indent=2)
    if state!=json.loads(path.read_text(encoding='utf8')):
        raise ValueError('Frozen source or data differs from the manifest')


def baseline(folder,workers):
    cases=read_rows(ROOT/'benchmark/final.jsonl')
    client=Chat()
    cfg=dict(model=client.model,base=client.base,fingerprint=fingerprint(cases,True),workers=workers)
    folder.mkdir(exist_ok=True,parents=True)
    meta=folder/'config.json'
    if meta.exists() and json.loads(meta.read_text(encoding='utf8'))!=cfg:
        raise ValueError('Different run settings, choose a fresh folder')
    meta.write_text(json.dumps(cfg,indent=2),encoding='utf8')
    path=folder/'results.jsonl'
    done=read_rows(path) if path.exists() else []
    if [r['case'] for r in done]!=cases[:len(done)]:
        raise ValueError('Bad checkpoint')
    def infer(c):
        r=typed_ask(c['question'],Chat())
        return dict(case=c,result=r,grade=grade(c,r),origin='live')
    with path.open('a',encoding='utf8') as f,ThreadPoolExecutor(workers) as pool:
        for i in range(len(done),len(cases),workers*2):
            for row in pool.map(infer,cases[i:i+workers*2]):
                f.write(compact(row)+'\n')
                f.flush()
                print(row['case']['id'],flush=True)


def evaluate(old):
    rows=[]
    for row in old:
        c=row['case']
        check_trace(row['result'])
        if row['grade']!=grade(c,row['result']):
            raise ValueError('Invalid baseline score')
        r=answer(c['question'],lambda:row['result'])
        check_trace(r)
        rows.append(dict(case=c,result=r,grade=grade(c,r),
                         origin='cached_model' if r['route']=='fallback' else 'local_rule'))
    return rows


def compare(root,branch,verify=False):
    if branch=='regression':
        old=[]
        for part in ('regression','holdout'):
            old.extend(read_rows(BASE/f'baseline-{part}'/'results.jsonl'))
        cases=read_rows(ROOT/'benchmark/cases.jsonl')+read_rows(ROOT/'benchmark/holdout.jsonl')
    else:
        cases=read_rows(ROOT/'benchmark/final.jsonl')
        src=root/f'baseline-{branch}'
        meta=json.loads((src/'config.json').read_text(encoding='utf8'))
        if meta['fingerprint']!=fingerprint(cases,True):
            raise ValueError('Wrong data or baseline code')
        old=read_rows(src/'results.jsonl')
    if [r['case'] for r in old]!=cases:
        raise ValueError('Baseline is incomplete')
    rows=evaluate(old)
    dst=root/f'hybrid-{branch}'
    results=dict(baseline=score(old),hybrid=score(rows),paired=paired(old,rows))
    if verify:
        if list(map(stable,read_rows(dst/'results.jsonl')))!=list(map(stable,rows)):
            raise ValueError('Replay mismatch')
        if results!=json.loads((dst/'summary.json').read_text(encoding='utf8')):
            raise ValueError('Summary mismatch')
    else:
        dst.mkdir(exist_ok=False)
        (dst/'results.jsonl').write_text(''.join(compact(r)+'\n' for r in rows),encoding='utf8')
        (dst/'summary.json').write_text(json.dumps(results,indent=2),encoding='utf8')
        export(dst)
    print(branch,compact(results))


def main():
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['ask','freeze','baseline','score','verify'])
    p.add_argument('question',nargs='?')
    p.add_argument('--root',type=Path,default=DEST)
    p.add_argument('--workers',type=int,choices=range(1,9),default=2)
    p.add_argument('--branch',choices=['regression','main','small'],default='main')
    p.add_argument('--offline',action='store_true')
    a=p.parse_args()
    if a.action=='ask':
        print(json.dumps(answer(a.question,offline=a.offline),ensure_ascii=False,indent=2))
        return
    freeze(a.root,a.action=='freeze')
    if a.action=='baseline':
        if a.branch=='regression':
            p.error('Run riskagent.experiment to collect V1 regression answers.')
        baseline(a.root/f'baseline-{a.branch}',a.workers)
    elif a.action=='score':
        compare(a.root,a.branch)
    elif a.action=='verify':
        for d in sorted(a.root.glob('hybrid-*')):
            compare(a.root,d.name.split('-')[1],True)


if __name__=='__main__':
    main()

