"""Freeze first. Run the same input through both versions using cached fallback calls."""
from collections import Counter
import argparse
import json
from hashlib import sha256
from pathlib import Path
from math import comb
from .experiment import cases_for
from .agent import compact
from .pipeline import read_rows,ROOT,fingerprint
from .grading import grade
from .report import summary
from .review import export

BASE=ROOT/'reports/v2'


def signature():
    files=['agent','typed','tools','grading','hybrid','policy','quant','experiment','study']
    paths=[ROOT/'riskagent'/f'{name}.py' for name in files]+sorted((ROOT/'data').glob('*.*'))
    return {p.relative_to(ROOT).as_posix():sha256(p.read_bytes()).hexdigest() for p in paths}


def freeze(folder):
    folder.mkdir(exist_ok=True,parents=True)
    record=folder/'frozen.json'
    digests=signature()
    if record.exists():
        if json.loads(record.read_text(encoding='utf8'))!=digests:
            raise ValueError('Model or study code changed. Start a new experiment.')
    else:
        record.write_text(json.dumps(digests,indent=2),encoding='utf8')


def score(rows):
    s=summary(rows)['agent']
    s.pop('median_s')  # Cache replay is not a latency experiment.
    s['routes']=dict(Counter(r['result']['route'] for r in rows))
    s['numeric_strict']=sum(r['grade']['passed'] is True for r in rows)
    s['status_hits']=sum(r['grade']['checks']['status'] for r in rows)
    return s


def paired(rows,other):
    if [r['case'] for r in rows]!=[r['case'] for r in other]:
        raise ValueError('Unpaired records')
    changes=Counter()
    for old,new in zip(rows,other):
        if old['case']['expected']['value'] is None:
            continue
        a,b=old['grade']['task_passed'],new['grade']['task_passed']
        changes['both' if a and b else 'gain' if b else 'loss' if a else 'neither']+=1
    n=changes['gain']+changes['loss']
    k=min(changes['gain'],changes['loss'])
    p=min(1.,2*sum(comb(n,i) for i in range(k+1))/(2**n))
    return {key:changes[key] for key in ['both','gain','loss','neither']} | {'mcnemar_exact':p}


def check_trace(r):
    from .tools import call
    for e in r['trace']:
        if not e.get('error'):
            obs=call(e['tool'],e['args'])['items']
            if not e['items'] or obs[:len(e['items'])]!=e['items']:
                if e['items'] or obs:
                    raise ValueError('Unreproducible evidence')


def simulate(old):
    from .hybrid import route
    result=[]
    for row in old:
        c=row['case']
        if grade(c,row['result'])!=row['grade']:
            raise ValueError('Unreproducible baseline grade')
        check_trace(row['result'])
        r=route(c['question'],lambda:row['result'])
        check_trace(r)
        result.append(dict(case=c,result=r,grade=grade(c,r),
                           origin='cached_model' if r['route']=='fallback' else 'local_rule'))
    return result


def stable(row):
    result=dict(row['result'])
    result.pop('seconds',None)
    return dict(row,result=result)


def study(folder,dataset,verify=False):
    if not (folder/'frozen.json').exists():
        raise ValueError('Use freeze before computing final metrics')
    freeze(folder)
    src=folder/('baseline-'+dataset)
    cases=cases_for(dataset)
    cfg=json.loads((src/'config.json').read_text(encoding='utf8'))
    old=read_rows(src/'results.jsonl')
    if cfg['fingerprint']!=fingerprint(cases,True) or [r['case'] for r in old]!=cases:
        raise ValueError('Incomplete or mismatched study')
    rows=simulate(old)
    target=folder/('hybrid-'+dataset)
    result={'dataset':dataset,'model':cfg['model'],'baseline':score(old),'hybrid':score(rows),
            'paired':paired(old,rows),'by_category':{}}
    for cat in sorted(set(c['category'] for c in cases)):
        part=[r for r in rows if r['case']['category']==cat]
        result['by_category'][cat]=score(part)
    if verify:
        prev=read_rows(target/'results.jsonl')
        if list(map(stable,prev))!=list(map(stable,rows)):
            raise ValueError('Replay mismatch')
        if json.loads((target/'summary.json').read_text(encoding='utf8'))!=result:
            raise ValueError('Summary mismatch')
    else:
        target.mkdir(parents=True,exist_ok=False)
        (target/'results.jsonl').write_text(''.join(compact(r)+'\n' for r in rows),encoding='utf8')
        (target/'summary.json').write_text(json.dumps(result,indent=2),encoding='utf8')
        export(target)
    print(compact({k:v for k,v in result.items() if k!='by_category'}))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['freeze','regression','holdout','verify'])
    p.add_argument('--root',type=Path,default=BASE)
    a=p.parse_args()
    if a.action=='freeze':
        freeze(a.root)
    elif a.action=='verify':
        for ds in ('regression','holdout'):
            study(a.root,ds,True)
    else:
        study(a.root,a.action)

