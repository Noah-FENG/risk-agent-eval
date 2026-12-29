"""Compose cohort statistics, ordered differences and alert scenarios.

An optional front end to quant.solve: accepts a narrow set of well-typed
formulas. No label or case metadata is available at inference time.
"""
import re
from .quant import (APPROVAL, BADRATE, LAGS, LOSS, OOT, PP, QUALITATIVE,
                    RULES, WEEK_FIELDS, Query, ordered)


def metrics(text):
    """Extract the first mention of each measure in text order, disallowing overlaps."""
    candidates = []
    for priority,(name,unit,pattern) in enumerate(WEEK_FIELDS):
        match = re.search(pattern,text)
        if match:
            candidates.append((match.start(),priority,match.end(),name,unit))
    result = []
    end = 0
    for start,_,finish,name,unit in sorted(candidates):
        if start >= end:
            result.append((name,unit))
            end = finish
    return result


class Formula(Query):
    def arithmetic_share(self):
        if not self.has('分给|分到|分流|分配|划给|allocated?|assign|route|split|随机|组占'):
            return
        rates = re.findall(r'(\d+(?:\.\d+)?)\s*%',self.q)
        counts = re.findall(r'(\d[\d,]*)\s*(?:笔|份|loans|applications|applicants|records|cases)',self.q)
        if len(counts)==len(rates)==1 and 0<=float(rates[0])<=100:
            n = int(counts[0].replace(',',''))
            result = self.calc('div',self.calc('mul',n,float(rates[0])),100)
            if result.is_integer():
                return self.answer(f"{n} × {rates[0]}%",int(result),'count')

    def alert_pair(self):
        h = self.has
        rules = ordered(RULES,self.q)
        if len(self.delays)>1 or not rules or not self.models:
            return
        event = h(r'(?:not|rather than|instead of|不要|而非|不是)[^,.，。]{0,20}(?:visib|observab|known|可见|观测)')
        visible = h('可见|看到|观测|确认|获知|visible|visibility|observable|known|available|seen')
        if len(rules)==len(self.models)==2:
            pairs = list(zip(self.models,rules))
        elif (event or h('earlier|早几|早多少|相隔|separate|how many weeks apart')) and len(self.models)*len(rules)<=2:
            pairs = [(m,r) for m in self.models for r in rules]
        else:
            return
        field = 'known_at_week' if visible and not event else 'first_week'
        values = [self.get('alert',model=m,rule=r,lag=self.lag)[field] for m,r in pairs]
        if None in values:
            return
        if len(values)==1:
            return self.answer(field,values[0],'week')
        a,b = values
        if h('earlier|早几|早多少|提前'):
            a,b = b,a
        delta = self.calc('sub',a,b)
        if h('相隔|隔了|separate|apart|间隔|gap between'):
            return self.answer(f'|{a} − {b}|',abs(delta),'week')
        return self.answer(f'{a} − {b}',delta,'week')

    def strategy_delta(self):
        h,s = self.has,self.strategy
        if self.models!=['scorecard'] or not h('验证|valid'):
            return
        if h(LOSS) and h('全批|原策略|approve[- ]all|all approved') and h(PP) and not h(OOT):
            ids = ordered({18:'全批|原策略|approve[- ]all|all approved',19:'评分卡|scorecard|champion'},self.q)
            if len(ids)==2:
                a,b = map(s,ids)
                if h('后者减前者|subtract .* from '):
                    a,b = b,a
                elif h('降低|降幅|reduction'):
                    a,b = s(18),s(19)
                return self.answer('loss rate A − loss rate B',self.calc('sub',a,b),'ratio')
        if not h(OOT) or not h('变化|改变|差值|减|变化量|change|delta|minus|difference'):
            return
        fields = ordered({'approval':APPROVAL,'bad_rate':BADRATE},self.q)
        if not fields:
            return
        ids = {'approval':(3,5),'bad_rate':(4,6)}
        reverse = h(r'(?:样本外|测试期).*到验证|验证集减(?:样本外|测试期)|from oot to valid|valid\w* minus oot')
        diffs = []
        for key in fields:
            old,new = map(s,ids[key])
            if reverse:
                old,new = new,old
            diffs.append(self.calc('sub',new,old))
        if len(fields)==1:
            return self.answer(f'Δ {fields[0]} (end − start)',diffs[0],'ratio')
        if h('减|minus|subtract|差值'):
            if h('subtract .* from |后者减前者'):
                diffs.reverse()
                fields.reverse()
            return self.answer(f'Δ {fields[0]} − Δ {fields[1]}',self.calc('sub',*diffs),'ratio')

    def cohort(self):
        h = self.has
        if not self.models or max(self.weeks)>91 or len(self.models)*len(self.weeks)>2:
            return
        rows = [self.get('weekly',model=model,week=w) for w in self.weeks for model in self.models]
        if h('feature|特征|auc|asset|月收入'):
            return
        if len(rows)==1:
            row = rows[0]
            if h(r'gini|基尼|置信区间') and not h('width|宽度'):
                sides = ordered({'ci_high':'upper|high end|上限|上界|上端|上沿',
                                 'ci_low':'lower|low end|下限|下界|下端|下沿'},self.q)
                if len(sides)==1 and h(r'ci\b|confidence|置信|interval'):
                    return self.answer(sides[0],row[sides[0]],'number')
            if h('psi') and h('excess|above|minus|headroom|below|distance|差距|超出|超过|减去|低于|距'):
                limits = set(re.findall(r'(?<!\d)(?:0?\.\d+)',self.q))
                if len(limits)==1:
                    x = float(limits.pop())
                    a,b = row['score_psi'],x
                    if h('headroom|below|低于|距|0?\\.\\d+\\s*(?:minus|减)'):
                        a,b = b,a
                    return self.answer(f'{a:.7g} − {b:.7g}',self.calc('sub',a,b),'number')
            return
        if h('gini|基尼') and h('宽|width|wide') and h('倍|比值|相除|times as|divide|ratio'):
            widths = [self.calc('sub',r['ci_high'],r['ci_low']) for r in rows]
            return self.answer('CI width ratio',self.calc('div',*widths),'number')
        fields = metrics(self.q)
        if not fields:
            return
        if len(self.models)==1 and h('加权|weighted|pooled|合并') and not h('unweighted'):
            allowed = [k for k,_ in fields if k in ('mean_pd','bad_rate')]
            if len(allowed)==1:
                key = allowed[0]
                products = [r['n_bad'] if key=='bad_rate' else self.calc('mul',r['n'],r[key]) for r in rows]
                total = self.calc('add',rows[0]['n'],rows[1]['n'])
                v = self.calc('div',self.calc('add',*products),total)
                return self.answer(f'Σ (N × {key}) / Σ N',v,'ratio')
        if len(fields)==2 and h('higher|lower|larger|smaller|较大|较小|最高|最低|更多|更少|较高|较低'):
            if not h('report|return|find the week|给出|返回|那一周|该周|对应'):
                return
            (selector,_),(target,unit) = fields[:2]
            choose = min if h('lower|smaller|较小|最低|更少|较低') else max
            if rows[0][selector]!=rows[1][selector]:
                row = choose(rows,key=lambda r:r[selector])
                return self.answer(f"{row['model']} w{row['week_num']} {target}",row[target],unit)
        key,unit = fields[0]
        a,b = (r[key] for r in rows)
        if h('relative change|percent change|percentage change|growth rate|相对变化|增长率|环比|相对增幅'):
            if h('较|比第|compared (?:to|with)|versus|relative to week'):
                a,b = b,a
            value = self.calc('div',self.calc('sub',b,a),a)
            return self.answer(f'Δ {key} / base',value,'ratio')
        if len(fields)==1 and h('divide|ratio of|几倍|多少倍|times as') and key!='ae_ratio':
            return self.answer(f'{key} ratio',self.calc('div',a,b),'number')

    def extend(self):
        if self.has(QUALITATIVE) or any(t not in LAGS for t in self.delays):
            return
        allocation = self.arithmetic_share()
        if allocation:
            return allocation
        if self.has('报警|预警|告警|可见周|alert|alarm|trigger|visibility|observable'):
            return self.alert_pair()
        if self.weeks:
            return self.cohort()
        return self.strategy_delta()


def solve(question,trace):
    """Return None on an unknown formula, without committing exploratory traces."""
    if not isinstance(question,str) or not question.strip() or len(question)>512:
        return None
    try:
        query = Formula(question)
        result = query.extend()
    except (ValueError,ArithmeticError):
        return None
    if result:
        trace.extend(query.trace)
    return result
