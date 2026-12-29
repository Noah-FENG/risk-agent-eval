"""Constrained quantitative planning. Only the executor sees metric values."""
import json
import re
import time
from .agent import ask, compact, observe, record

WEEK = {'mean_pd':'ratio','bad_rate':'ratio','n':'count','n_bad':'count','gini':'number',
        'ci_low':'number','ci_high':'number','ae_ratio':'number','z':'number',
        'score_psi':'number','approval_at_cutoff':'ratio','approval_shift':'ratio'}
# Numeric, single-valued rows in the versioned strategy table. No metric values.
STRATEGY = {
    1:('bad_rate_ceiling','ratio'),2:('scorecard_cutoff','score'),
    3:('valid_scorecard_approval_rate','ratio'),4:('valid_scorecard_bad_rate','ratio'),
    5:('oot_scorecard_approval_rate','ratio'),6:('oot_scorecard_bad_rate','ratio'),
    7:('valid_approve_all_bad_rate','ratio'),8:('lgbm_cutoff_at_ceiling','score'),
    9:('valid_lgbm_approval_at_ceiling','ratio'),10:('lgbm_cutoff_matched_approval','score'),
    11:('valid_fewer_bad_loans_matched_approval','count'),
    12:('valid_avoided_bad_loans_share','ratio'),14:('valid_swap_in_bad_rate','ratio'),
    15:('valid_swap_out_bad_rate','ratio'),16:('oot_fewer_bad_loans_fixed_cutoffs','count'),
    18:('valid_approve_all_actual_loss_rate','ratio'),19:('valid_scorecard_actual_loss_rate','ratio'),
    21:('oot_scorecard_EL_over_actual','number'),22:('oot_lgbm_EL_over_actual','number'),
    33:('profit_max_approval_base','ratio'),34:('profit_cost_at_ceiling','ratio'),
    35:('profit_max_approval_quarter_revenue','ratio')}
RULES = {'ae':r'a\s*/\s*e|实际与预计','missing':'缺失|missing','gini':'gini',
         'approval':'通过率|审批率|approval','feature_psi':'特征|feature','score_psi':'分数|score psi'}
INSTRUCTIONS = """Plan one quantitative question. Select field IDs from the list, never invent data.
Use read for a lookup, subtract for A minus B, pp for (A minus B)*100 in percentage points,
divide for A/B, relative for (A-B)/B, skip if unsupported. Use b=none for read.
A earlier than B by how many weeks means B minus A. Below target means target minus actual.
平均预测违约率 or 平均预测违约概率 = mean_pd, 实际坏账率 = bad_rate, 评分卡 = scorecard,
可见周 = known_at_week, 触发周 = first_week, 通过率 = approval_at_cutoff.
Output JSON with keys op, a, b only."""


def catalog(question):
    q = question.lower()
    if re.search(r'为什么|能否|原因|哪位|个人|姓名|电话|地址|\b(why|explain|name|phone|address|borrower|denied)\b',q):
        return {}
    models = [m for m,p in [('lgbm','lgbm|lightgbm|挑战者|challenger'),
                            ('scorecard','评分卡|冠军|scorecard|champion')] if re.search(p,q)]
    fields = {}
    if re.search(r'告警|预警|alert|trigger',q):
        delays = re.findall(r'(?:\d+)\s*(?=周|weeks?)',q)
        if len(delays)>1 or (delays and int(delays[0]) not in (13,26,39,52)):
            return {}
        lag = int(delays[0]) if delays else 26
        for model in models:
            for rule,pat in RULES.items():
                if re.search(pat,q):
                    for col in ('known_at_week','first_week'):
                        fields[f'{model}_{rule}_{col}'] = ('alert',dict(model=model,rule=rule,lag=lag),col,'week')
        return fields
    weeks = [int(a or b) for a,b in re.findall(r'第\s*(\d+)\s*周|\bweek\s+(\d+)',q)]
    if len(weeks)>2 or any(w>91 for w in weeks):
        return {}
    for model in models:
        for w in weeks:
            for col,unit in WEEK.items():
                fields[f'{model}_w{w}_{col}'] = ('weekly',dict(model=model,week=w),col,unit)
    if re.search('valid|oot|swap|cutoff|matched approval|策略|验证|门槛|基准|换入|换出|利润|分数线',q):
        for i,(name,unit) in STRATEGY.items():
            fields[name] = ('strategy',dict(query=f'strategy:{i}'),'value',unit)
    return fields


def constrain(question,fields):
    """Use explicit unit and time semantics before inference. No lookup of target values."""
    q = question.lower()
    candidates = fields.copy()
    if re.search(r'可见|看到|观测|visible|observable',q) and not re.search('触发周|event week',q):
        candidates = {k:v for k,v in candidates.items() if v[2]!='first_week'}
    pp = bool(re.search(r'百分点|percentage[- ]points?|\bpp\b',q))
    count = bool(re.search(r'多少笔|几笔|how many (?:fewer )?(?:bad )?loans|number of loans',q))
    unit = 'ratio' if pp else 'count' if count else None
    if unit:
        candidates = {k:v for k,v in candidates.items() if v[3]==unit}
    if re.search('approval rate|通过率|审批率',q) and not re.search('坏账率|bad rate',q):
        candidates = {k:v for k,v in candidates.items() if 'approval' in k}
    if ('validation' in q or '验证' in q) and not re.search('oot|样本外|测试期|out of time',q):
        candidates = {k:v for k,v in candidates.items() if not k.startswith('oot_')}
    if pp and re.search('偏离|偏移|shift',q) and len([k for k in candidates if k.endswith('approval_shift')])==1:
        return {},[]
    if pp:
        return candidates,['pp','skip'] if len(candidates)>1 else ['skip']
    if len(candidates)==1 or (count and 'fewer' in q and not re.search('between|from|change',q)):
        return candidates,['read','skip']
    if re.search(r'早多少周|晚多少周|how many weeks (earlier|later)',q):
        return candidates,['subtract','skip']
    if candidates and all(v[0]=='weekly' for v in candidates.values()) and len(weeks_in(candidates))==1:
        if not re.search(r'变化|区间|减|差|比|relative|difference|width|minus|change',q):
            return candidates,['read','skip']
    return candidates,['read','subtract','divide','relative','skip']


def weeks_in(fields):
    return {(args['model'],args['week']) for name,args,_,_ in fields.values() if name=='weekly'}


def execute(plan,fields,trace):
    op = plan['op']
    if op not in ('read','subtract','pp','divide','relative'):
        raise ValueError('unsupported')
    ids = [plan['a']] if op=='read' else [plan['a'],plan['b']]
    if len(set(ids))!=len(ids) or any(k not in fields for k in ids):
        raise ValueError('invalid projection')
    cache, refs, values, units = {}, [], [], []
    for key in ids:
        name,args,col,unit = fields[key]
        request = dict(tool=name,args=args)
        if compact(request) not in cache:
            observe(request,trace)
            if not trace[-1]['items']:
                raise ValueError('missing data')
            cache[compact(request)] = trace[-1]['items'][0]
        item = cache[compact(request)]
        if type(item[col]) not in (int,float):
            raise ValueError('no numeric observation')
        if item['ref'] not in refs:
            refs.append(item['ref'])
        values.append(item[col])
        units.append(unit)
    if len(set(units))>1 or (op=='pp' and units[0]!='ratio'):
        raise ValueError('unit mismatch')

    def calc(kind,a,b):
        observe(dict(tool='calculate',args=dict(op=kind,a=a,b=b)),trace)
        if not trace[-1]['items']:
            raise ValueError('undefined calculation')
        return trace[-1]['items'][0]['value']

    value,unit = values[0],units[0]
    if op in ('subtract','pp','relative'):
        value = calc('sub',value,values[1])
    if op=='pp':
        value,unit = calc('mul',value,100),'pp'
    if op in ('divide','relative'):
        value,unit = calc('div',value,values[1]),'ratio'
    expression = ids[0] if op=='read' else f"{op}({', '.join(ids)})"
    display = f'{value:.5%}' if unit=='ratio' else f'{value:.8g} {unit}'
    return dict(status='answer',value=value,unit=unit,refs=refs,answer=f'{expression} = {display}')


def typed_ask(question,client):
    start = time.monotonic()
    fields,ops = constrain(question,catalog(question))
    if not fields:
        return dict(ask(question,'agent',client),route='general')
    keys = list(fields)
    schema = record(op={'enum':ops},a={'enum':keys},
                    b={'enum':['none'] if ops==['read','skip'] else keys+['none']})
    messages = [dict(role='system',content=INSTRUCTIONS),
                dict(role='user',content='Fields: '+', '.join(keys)+'\nAllowed operations: '+
                     ', '.join(ops)+'\nQuestion: '+question)]
    content,usage = client.send(messages,schema)
    plan,trace,invalid = {},[],[]
    try:
        plan = json.loads(content)
        if not isinstance(plan,dict) or plan.get('op') not in ops:
            raise ValueError('invalid operation')
        result = execute(plan,fields,trace)
    except (ValueError,TypeError,KeyError) as exc:
        invalid.append(str(exc)[:120])
        result = dict(status='insufficient',value=None,unit='none',refs=[],
                      answer='无法用选定字段完成可靠计算。' if re.search('[一-龥]',question)
                      else 'The selected fields do not support a reliable calculation.')
    return dict(result,mode='agent',trace=trace,calls=1,route='typed',plan=plan,
                seconds=round(time.monotonic()-start,3),invalid=invalid,
                usage={k:usage.get(k,0) for k in ('prompt_tokens','completion_tokens')})

