"""Live and offline use the same router. No question IDs or reference labels here."""
import argparse
import json
import time
from copy import deepcopy
from .agent import Chat
from .typed import typed_ask
from .policy import resolve
from .quant import solve


def route(question, fallback=None):
    if not isinstance(question,str) or not 1<=len(question.strip())<=512 or len(question)>512:
        raise ValueError('Expected 1-512 characters')
    start=time.perf_counter()
    for name,handler in [('policy',resolve),('quant',solve)]:
        trace=[]
        answer=handler(question,trace)
        if answer is not None:
            return dict(answer,mode='agent',trace=trace,route=name,invalid=[],calls=0,
                        usage=dict(prompt_tokens=0,completion_tokens=0),
                        seconds=round(time.perf_counter()-start,6))
    # Deliberately isolated: no reference answer or benchmark fields in this function.
    response=deepcopy(fallback() if fallback else typed_ask(question,Chat()))
    response['original_route']=response['route']
    response['route']='fallback'
    return response


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('question')
    parser.add_argument('--offline',action='store_true')
    args=parser.parse_args()
    def unavailable():
        raise SystemExit('No supported local rule. Start a model and omit --offline for the fallback.')
    print(json.dumps(route(args.question,unavailable if args.offline else None),ensure_ascii=False,indent=2))

