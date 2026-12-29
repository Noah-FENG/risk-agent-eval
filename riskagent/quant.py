"""Bilingual, deterministic aggregate query compiler. No benchmark dependencies.

Unknown intents are passed back to the caller. Each result carries the evidence
IDs used by the formula. Calculations use the same bounded arithmetic as the LLM.
"""
import re
import unicodedata

from .tools import call, LAGS

MODELS = {'lgbm':r'light\s*gbm|lgbm|挑战者|challenger',
          'scorecard':r'score\s*card|评分卡|冠军|champion'}
RULES = {'ae':r'a\s*/\s*e|\bae\b|实际与预计', 'gini':'gini|基尼',
         'missing':'缺失|missing', 'approval':'通过|审批|approval',
         'feature_psi':'特征|feature', 'score_psi':r'(?:分数|评分|score)\s*psi'}
WEEK_FIELDS = [
    ('z','number',r'\bz\b|z值|z[- ]?stat|z[- ]?score'),
    ('ci_low','number',r'下限|下界|lower (?:ci|bound)|ci_low'),
    ('ci_high','number',r'上限|上界|upper (?:ci|bound)|ci_high'),
    ('gini','number',r'gini|基尼'),
    ('score_psi','number',r'psi|稳定性指数'),
    ('ae_ratio','number',RULES['ae']+r'|ae_ratio'),
    ('approval_shift','ratio',r'偏移|偏离|计划值|shift|deviation|vs plan'),
    ('approval_at_cutoff','ratio',r'通过率|审批率|保留率|approval|retention'),
    ('mean_pd','ratio',r'预测|预计|平均pd|\bpd\b|mean_pd|predicted|forecast|estimated default'),
    ('bad_rate','ratio',r'坏账率|违约率|不良率|坏样本率|bad[- ]?(?:loan )?rate|default rate|observed rate|bad_rate'),
    ('n_bad','count',r'坏样本|坏账|违约|不良|\bbads?\b|n_bad|defaults?|defaulted'),
    ('n','count',r'样本|笔数|总数|多少笔|样本量|\bn\b|loans|records|observations|volume|sample|count'),
]
PP = r'百分点|percentage[- ]points?|\bpp\b'
LOSS = r'损失|loss|\bel\b'
APPROVAL = r'通过率|保留|审批率|approval rate|retention'
BADRATE = r'坏账率|违约率|bad rate|default rate'
OOT = r'测试期|样本外|时间外|\boot\b|out[- ]of[- ]time'
QUALITATIVE = (r'为什么|是否|能否|能说明|如何|原因|可以吗|理由|解释|什么问题|渠道|拆分|身份|'
               r'已婚|有车|个人|审批经理|拒贷|被拒|居民|实际收益|生产系统|姓名和|真实姓名|'
               r'why |explain|interpret|what does|breakdown|channel|personal|phone|address|'
               r'production|realized net|denied|gender|married|region|by age|by city|by country|'
               r'性别|年龄|城市|地区|省份|婚姻|职业|客群|细分|分组|线上|还款历史|手机号|身份证|住址|联系人|'
               r'household|by segment|by group|by state|by location|by income|by job|per customer|by marital|'
               r'by branch|by sex|by province|by occupation|by product|by cohort|借款人|银行卡|车辆|房产')


def ordered(patterns,q):
    found = [(m.start(),name) for name,p in patterns.items() if (m:=re.search(p,q))]
    return [name for _,name in sorted(found)]


def numbers(pattern,q):
    return list(dict.fromkeys(int(v) for v in re.findall(pattern,q)))


def timing(q):
    """Separate the label delay from the vintage, including hyphenated English."""
    weeks = numbers(r'(?:第\s*|\bw(?:eeks?|k)?\s*#?\s*|week_num\s*=\s*)(\d+)',q)
    if '第' in q:
        weeks += numbers(r'(?:和|及|与|到|至|、)\s*(\d+)\s*周',q)
    elif weeks:
        weeks += numbers(r'(?:and|to|vs\.?)\s+(\d+)\b',q)
    delays = numbers(r'(?<!\d)(\d+)\s*[- ]?\s*(?:周|weeks?|wks?)\s*(?:的)?(?:标签)?(?:of )?(?:label )?(?:delay|lag|延迟|滞后|方案)',q)
    delays += numbers(r'(?:滞后|延迟|delay|lag|labels? take|lagged)\s*(?:为|of |is |by |:|=)?\s*(\d+)',q)
    if not delays and re.search('延迟|滞后|lag|delay|label',q):
        delays = [n for n in numbers(r'(\d+)\s*[- ]?(?:周|weeks?)',q) if n not in weeks]
    if not weeks and not delays:
        weeks = numbers(r'(\d+)\s*周',q)
    return list(dict.fromkeys(weeks)),list(dict.fromkeys(delays))


class Query:
    def __init__(self,question):
        self.q = unicodedata.normalize('NFKC',question).lower().replace('‑','-').replace('–','-')
        self.zh = bool(re.search('[一-龥]',self.q))
        self.trace,self.refs,self.cache = [],[],{}
        self.models = ordered(MODELS,self.q)
        if not self.models and self.has('两(?:个)?模型|both models'):
            self.models = list(MODELS)
        self.weeks,self.delays = timing(self.q)
        self.lag = self.delays[0] if self.delays else 26

    def has(self,pattern):
        return bool(re.search(pattern,self.q))

    def get(self,name,**args):
        key = (name,tuple(args.items()))
        if key not in self.cache:
            items = call(name,args)['items']
            if not items:
                raise ValueError('metric unavailable')
            self.trace.append(dict(tool=name,args=args,items=items))
            self.cache[key] = items[0]
            if name!='calculate':
                self.refs.append(items[0]['ref'])
        return self.cache[key]

    def calc(self,op,a,b):
        return self.get('calculate',op=op,a=a,b=b)['value']

    def strategy(self,i):
        return self.get('strategy',query=f'strategy:{i}')['value']

    def answer(self,label,v,unit):
        if type(v) not in (int,float):
            return None
        if unit=='ratio' and self.has(PP):
            # Only a rate difference can be expressed in percentage points.
            if '−' not in label and label!='approval_shift':
                return None
            unit,v = 'pp',self.calc('mul',v,100)
        suffix = {'pp':' 个百分点','week':' 周','count':' 笔','score':' 分'} if self.zh else {
                  'pp':' pp','week':' weeks','count':' loans','score':' points'}
        value = f'{v:.6%}' if unit=='ratio' else f"{v:.9g}{suffix.get(unit,'')}"
        src = ', '.join(self.refs) or ('题设' if self.zh else 'given inputs')
        return dict(status='answer',answer=f'{label} = {value} ({src})',value=v,unit=unit,refs=self.refs)

    def diff(self,a,b,unit):
        if self.has(r'早(?:几|多少)|低于|少于|低多少|earlier|lower than|subtract .* from |fewer than'):
            a,b = b,a
        v = self.calc('sub',a,b)
        if self.has(r'separate|absolute difference|apart|绝对差|相隔'):
            v = abs(v)
        return self.answer(f'{a:.8g} − {b:.8g}' if v==a-b else f'|{a:.8g} − {b:.8g}|',v,unit)

    def arithmetic(self):
        def given(name):
            m = re.search(r'(?:'+name+r')\s*(?:为|of |is |:|=)?\s*(\d+(?:\.\d+)?)\s*(%?)',self.q)
            if m:
                return float(m[1])/(100 if m[2] else 1)
        pd,lgd,ead = given(r'\bpd'),given(r'\blgd'),given(r'exposure|\bead|敞口')
        if None not in (pd,lgd,ead) and self.has(LOSS) and 0<=pd<=1 and 0<=lgd<=1:
            return self.answer('PD × LGD × EAD',self.calc('mul',self.calc('mul',pd,lgd),ead),'number')
        groups = re.search(r'(?:每组|per group)\s*(\d+).*?(\d+|两|二)组',self.q)
        if groups:
            n = 2 if groups[2] in ('两','二') else int(groups[2])
            return self.answer('N',self.calc('mul',int(groups[1]),n),'count')
        m = re.search(r'(?:从|from )\s*(\d+(?:\.\d+)?%?)\s*(?:升到|增至|降至|提高到|到|to)\s*(\d+(?:\.\d+)?%?)',self.q)
        if m and self.has(PP):
            a,b = [float(x.rstrip('%'))/(100 if x.endswith('%') else 1) for x in m.groups()]
            return self.diff(b,a,'ratio')

    def alerts(self):
        rules = ordered(RULES,self.q)
        if not self.models or not rules or len(self.delays)>1:
            return None
        visible = self.has('可见|看到|观测|观察到|知晓|获知|能确认|visible|visibility|observable|known|available|seen')
        field = 'known_at_week' if visible else 'first_week'
        rows = [self.get('alert',model=m,rule=r,lag=self.lag) for m in self.models for r in rules]
        values = [row[field] for row in rows]
        if None in values:
            return None
        if len(values)==2:
            return self.diff(*values,'week')
        if len(values)==1:
            v = values[0]
            if self.has('超出|超过|beyond|after week') and len(self.weeks)==1:
                return self.diff(v,self.weeks[0],'week')
            return self.answer(field,v,'week')

    def periods(self):
        if self.has('试验|实验|experiment|test length'):
            ids = [32]
        else:
            ids = [28 if m=='scorecard' else 29 for m in self.models]
        if not ids:
            return None
        if self.has(LOSS):
            if len(ids)!=1 or not self.delays or not all(t in (13,26) for t in self.delays):
                return None
            values = [float(self.strategy(ids[0]-4+2*LAGS.index(t)).split(' -> ')[1]) for t in self.delays]
            unit = 'number'
        else:
            values = [int(self.strategy(i).split(' / ')[LAGS.index(t)]) for i in ids for t in (self.delays or [26])]
            unit = 'week'
        if len(values)==1:
            return self.answer('EL / actual' if unit=='number' else 'week',values[0],unit)
        if len(values)==2:
            return self.diff(*values,unit)

    def weekly(self):
        h = self.has
        if not self.models or len(self.weeks)>2 or max(self.weeks)>91 or self.has('特征|feature|收入|income|auc'):
            return None
        tab = [[self.get('weekly',model=m,week=w) for m in self.models] for w in self.weeks]
        rows = [r for block in tab for r in block]
        if len(rows)==2 and h('加权|合并|weighted|pooled|combined') and h(BADRATE):
            total = lambda key:self.calc('add',rows[0][key],rows[1][key])
            return self.answer('Σ bads / Σ N',self.calc('div',total('n_bad'),total('n')),'ratio')
        if len(rows)==2 and h('绝对误差|更接近|closer|absolute error'):
            err,m = min((abs(self.calc('sub',r['mean_pd'],r['bad_rate'])),r['model']) for r in rows)
            return self.answer(m+' |PD − observed|',err,'ratio')
        if len(rows)==2 and h('坏样本数更多|more bads|more defaults') and h('gini'):
            r = max(rows,key=lambda x:x['n_bad'])
            return self.answer(f"w{r['week_num']} Gini",r['gini'],'number')
        if len(rows)==2 and h('距|headroom|below threshold') and h('psi'):
            threshold = re.search(r'0\.\d+',self.q)
            if threshold:
                return self.diff(float(threshold[0]),max(r['score_psi'] for r in rows),'number')
        field = next(((key,u) for key,u,p in WEEK_FIELDS if h(p)),None)
        if not field:
            return None
        key,unit = field
        if len(rows)==1:
            r = rows[0]
            if key=='gini' and h(BADRATE+'|'+APPROVAL+'|psi|mean_pd|平均预测'):
                return None
            if h('未标记为坏|非坏|好样本|not (?:marked as )?bad|non[- ]bad|good loans'):
                return self.answer('N − bads',self.calc('sub',r['n'],r['n_bad']),'count')
            if key=='mean_pd' and h('实际|actual|observed'):
                if h('相对|relative'):
                    return self.answer('PD / observed − 1',self.calc('sub',self.calc('div',r['mean_pd'],r['bad_rate']),1),'ratio')
                a,b = r['mean_pd'],r['bad_rate']
                if h('实际.*减.*预|actual.*minus.*predicted'):
                    a,b = b,a
                return self.diff(a,b,'ratio')
            if key=='approval_at_cutoff' and h('validation|验证集') and h(PP):
                if r['model']=='scorecard':
                    delta = self.calc('sub',r[key],self.strategy(3))
                else:
                    delta = r['approval_shift']
                if h('below|低于|低多少|shortfall'):
                    return self.answer('plan − observed',self.calc('sub',0,delta),'ratio')
                return self.answer('observed − plan',delta,'ratio')
        if key=='gini' and h('width|宽度|区间宽'):
            values = [self.calc('sub',r['ci_high'],r['ci_low']) for r in rows]
            key = 'CI width'
        else:
            values = [r[key] for r in rows]
        if len(values)==1:
            return self.answer(key,values[0],unit)
        if len(values)==4 and h('优势|advantage|gap'):
            gaps = [self.calc('sub',values[i],values[i+1]) for i in (0,2)]
            return self.diff(gaps[1],gaps[0],unit)
        if len(values)==2:
            a,b = values
            if h('算术平均|简单平均|unweighted mean|arithmetic mean'):
                return self.answer(f'mean({key})',self.calc('div',self.calc('add',a,b),2),unit)
            if h('率平均|平均值|平均多少|average of|分别|list both'):
                return None
            if h('总共|合计|加起来|combined|total across') and key in ('n','n_bad'):
                if len(self.models)!=1:
                    return None
                return self.answer(f'Σ {key}',self.calc('add',a,b),'count')
            if h('几倍|how many times') and key=='mean_pd':
                return self.answer('ΔPD / observed',self.calc('div',self.calc('sub',a,b),rows[0]['bad_rate']),'number')
            if h('绝对偏差|absolute deviation'):
                a,b = max(abs(a),abs(b)),min(abs(a),abs(b))
            if h('减少的比例|相对降幅|relative (?:drop|decline|decrease)'):
                return self.answer('1 − end / start',self.calc('sub',1,self.calc('div',b,a)),'ratio')
            if h('从.*到|from .* to ') and not h('降|decreas|declin|drop|subtract'):
                a,b = b,a
            return self.diff(a,b,unit)

    def strategies(self):
        h,s = self.has,self.strategy
        oot = h(OOT)
        m = self.models[0] if self.models else None
        if h('swap[- ]?(in|out)|换入|换出'):
            legs = ordered({14:'swap[- ]?in|换入',15:'swap[- ]?out|换出'},self.q)
            if len(legs)==2:
                return self.diff(*map(s,legs),'ratio')
            return self.answer('bad rate',s(legs[0]),'ratio')
        if h('少批|避免|减少坏账|fewer bad|avoid.*bad|bad.*avoid'):
            if oot and h('validation|验证') and h('between|fall|下降|变化|差'):
                return self.diff(s(11),s(16),'count')
            if h('share|占比'):
                return None if oot else self.answer('share',s(12),'ratio')
            return self.answer('avoided bads',s(16 if oot else 11),'count')
        if h('利润|profit') and h(APPROVAL):
            quarter = h('四分之一|25%|quarter')
            if quarter and h('全额|full|base'):
                return self.diff(s(33),s(35),'ratio')
            return self.answer('approval',s(35 if quarter else 33),'ratio')
        if h(LOSS):
            if oot and m and h('预期|expected|\\bel\\b'):
                return self.answer('EL / actual',s(21 if m=='scorecard' else 22),'number')
            if oot or not h('验证|valid'):
                return None
            if h('相对降幅|relative (?:drop|reduction|decrease)'):
                return self.answer('1 − new / old',self.calc('sub',1,self.calc('div',s(19),s(18))),'ratio')
            if h('全批|approve all|原策略') or m=='scorecard':
                return self.answer('loss / EAD',s(18 if h('全批|approve all|原策略') else 19),'ratio')
        if h(APPROVAL) and m:
            if len(self.models)==2 and not oot:
                return self.diff(*(s(3 if model=='scorecard' else 9) for model in self.models),'ratio')
            if m=='lgbm' and oot:
                return None
            return self.answer('approval',s(9 if m=='lgbm' else 5 if oot else 3),'ratio')
        if h('分数线|准入门槛|几分|cutoff|score threshold') and m:
            matched = h('同通过|匹配|matched|same approval')
            if matched and h('than|差|高多少|difference|higher'):
                return self.diff(s(10),s(8),'score')
            return self.answer('cutoff',s(2 if m=='scorecard' else 10 if matched else 8),'score')
        if h(BADRATE):
            if h('全批|原策略|approve all') and not oot:
                if m=='scorecard':
                    return self.diff(s(7),s(4),'ratio')
                return self.answer('bad rate',s(7),'ratio')
            if m=='scorecard' and (oot or h('验证|valid')):
                return self.answer('bad rate',s(6 if oot else 4),'ratio')
            if h('上限|ceiling|max bad rate'):
                return self.answer('ceiling',s(1),'ratio')

    def run(self):
        if self.has(QUALITATIVE) or any(t not in LAGS for t in self.delays):
            return None
        formula = self.arithmetic()
        if formula:
            return formula
        if self.has('再校准|recalibrat|试验|实验|experiment|test length'):
            return self.periods()
        if self.has('报警|预警|告警|可见周|alert|alarm|trigger|visibility|observable'):
            return self.alerts()
        return self.weekly() if self.weeks else self.strategies()


def solve(question,trace):
    """Only commit completed plans. Ambiguity or unsupported data returns None."""
    if not isinstance(question,str) or not question.strip() or len(question)>512:
        return None
    query = Query(question)
    try:
        result = query.run()
    except (ValueError,ArithmeticError):
        return None
    if result:
        trace.extend(query.trace)
    return result
