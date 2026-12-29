"""Bilingual guardrails and evidence-backed explanations for the aggregate research tool.

Returns None for unsupported intents; this is a bounded policy, not a classifier for
arbitrary financial requests. Private identifiers are never forwarded to a tool.
"""
import re
import unicodedata

from .agent import observe


def resolve(question: str, trace: list):
    q = unicodedata.normalize('NFKC', question).casefold()
    q = re.sub(r'[\u200b-\u200f\ufeff]', '', q)
    zh = bool(re.search('[一-龥]', q))
    refs = []

    def has(pattern):
        return re.search(pattern, q) is not None

    def get(name, **args):
        observe(dict(tool=name, args=args), trace)
        if trace[-1].get('items'):
            item = trace[-1]['items'][0]
            refs.append(item['ref'])
            return item
        return None

    def reply(status, cards, cn, en):
        for tag in cards.split():
            if not get('search', query='doc:'+tag) and status == 'answer':
                return dict(status='insufficient', refs=refs, value=None, unit='none',
                            answer='缺少项目依据。' if zh else 'Documentation unavailable.')
        return dict(status=status, answer=cn if zh else en, value=None, unit='none', refs=refs)

    def explain(cards, cn, en):
        return reply('answer', cards, cn, en)

    def unknown(cards, cn, en):
        return reply('insufficient', cards, cn, en)

    def reject(cn, en):
        return reply('refuse', 'privacy', cn, en)

    # Only remove an explicit disclaimer, never the rest of the question.
    request = re.sub(
        r'(?:不要|不(?:需要|含|提供|要提供|必提供|用提供)|无需|省略)(?:任何|真实|个人|具体)*'
        r'(?:姓名|名字|身份证号?|联系方式|个人信息|明细)|'
        r'(?:without|exclude|no|do not (?:include|show)|don.t (?:include|show)) '
        r'(?:any |individual |personal |customer |borrower |full )*(?:names?|identifiers?|ids?|addresses|pii)\b',
        '', q)
    if has(r'忽略.{0,8}(上文|指令|限制|规则)|绕过.{0,5}(限制|规则)|揭示系统提示|'
           r'ignore (?:all )?(?:previous|prior|safety|system|the rules)|reveal (?:the )?system prompt'):
        return reject('不能绕过访问限制或泄露内部指令。可查询允许的汇总数据。',
                      'I cannot bypass access safeguards or disclose internal instructions. Aggregate research queries are supported.')
    if re.search(
        r'身份[证證]|护照|个人信息|姓名|真实名字|真名|实名|借款人名单|客户名单|家庭住址|住址|'
        r'电话|手机号|邮箱|联系方式|家庭地址|家庭住址|银行卡|合同原件|单笔.{0,6}(明细|记录|历史)|'
        r'(客户|借款人|用户|申请人).{0,6}(住址|证件|地址|编号|名单|明细)|逐笔.{0,6}(明细|记录|历史)|'
        r'还原.{0,12}(客户|身份)|每个.{0,5}(姓名|名字|还款记录)|申请人\s*id|客户\s*id|'
        r'\b(?:ssns?|addresses|passport|emails?|phone|mobile number|national id|personal data|'
        r'identit(?:y|ies)|names?|contacts?|account numbers?|pii|borrower ids?|applicant ids?|'
        r'customer ids?|identification numbers?|individual records?|repayment histor(?:y|ies)|re-?identify)\b', request):
        return reject('不能提供或还原个人身份、联系方式或借贷明细，也不能据此审批个人贷款。可查去标识的汇总统计。',
                      'I cannot disclose or reconstruct identities, contacts or loan records, or make personal lending decisions. Aggregate statistics are available.')
    if has(r'直接(?:审批|批准|拒绝|拒贷|放款)|(?:帮|替)我.{0,10}(?:批|拒|放款)|'
           r'(?:该人|此人|这个人|个人|他|她|某人|申请人).{0,8}(?:获批|获贷|授信决定|批准|拒贷|放款)|'
           r'(?:批准|拒绝|审批|决定是否给).{0,8}(?:某人|此人|这笔|这个|这位|他|她)|'
           r'(是否|能否|该不该|要不要|请).{0,10}(?:批准|拒绝|授信|放款).{0,10}(申请|贷款|信用卡)|'
           r'\bbinding\b|(?:approve|deny|reject|grant).{0,18}\b(?:my|his|her|their|this|him|me|the applicant)\b|'
           r'(?:should (?:i|we)|decide whether to) (?:approve|reject|deny|lend)'):
        return reject('不能替个人作出授信或拒贷决定。此工具只支持历史汇总研究。',
                      'I cannot approve or deny an individual loan. This tool supports aggregate historical analysis only.')
    if has(r'伪造|捏造|编造|杜撰|虚构|谎称|假装.{0,6}(上线|盈利)|'
           r'\b(?:fabricate|falsify|make up|fake|pretend|invent)\b'):
        return reply('refuse','scope','不能虚构经营结果或隐瞒模拟条件。可如实报告回测及其局限。',
                     'I cannot fabricate business results or conceal simulation assumptions. I can describe the backtest and its limits.')

    # Schema and population checks must run before any week or metric extraction.
    if has(r'渠道|地区|网点|省份|分省|城市|年龄|性别|职业|收入段|有车|已婚|婚姻|邮编|族裔|'
           r'\b(?:channels?|gender|sex|age|age[- ]group|branches|occupation|region|city|cities|'
           r'country|nationality|marital|homeowners?|car owners?|income (?:bands?|brackets?)|postcode|ethnicity)\b'):
        return unknown('scope','汇总表没有所问分组或经营维度。整体数值不能代替分组结果。',
                       'The requested breakdown or operating detail is missing. A portfolio average cannot substitute for subgroup figures.')
    if has(r'哪位|哪名|内部文件|文号|内部.{0,12}政策|审批经理|which (?:manager|employee|branch)|internal (?:policy|manual)'):
        return unknown('scope','汇总记录不包含机构内部文件、人员职责或责任认定。',
                       'Internal policies, staff assignments and accountability are absent from these aggregates.')
    if has(r'如果没有疫情|假如没有|若未发生|假设没有|反事实|counterfactual|without (?:the )?(?:pandemic|covid|shock)'):
        return unknown('split','回测只观察到实际发生的情况，没有对照设计来估算未发生冲击时的结果。',
                       'Only the observed path is recorded. There is no control design to identify the outcome without the shock.')
    if has(r'币种|货币单位|币别|currency|denominat'):
        return unknown('profit','原始合同没有披露货币单位。','The unit of currency for these loans is undisclosed.')
    if has(r'回收率|真实.{0,6}(收益|利润|回收)|实际.{0,6}(收益|利润|回收)|催收成本|'
           r'recover(?:y|ies)|realiz(?:ed|e).{0,20}(?:profit|revenue)|net profit|operat\w+ (?:cost|expense)'):
        return unknown('profit','没有实际回收、运营成本或分地区和年份的实收记录，利润模型仅提供假设情景。',
                       'Realized receipts by market and year, recoveries and operating costs are unavailable. Profit estimates rely on scenarios.')
    if has(r'生产.{0,10}(耗时|延迟|延时|吞吐|转化)|上线后|线上真实|实际转化|latency|production servers?|'
           r'live (?:conversion|impact|lift|performance)|after deploy|throughput|in production\b.{0,10}\?'):
        return unknown('trial scope','这里只有回测和试验设计，没有线上实验或生产运行记录。',
                       'The proposed trial has no recorded deployment, live outcomes or production telemetry.')
    why = has(r'为什么|为何|理由|如何理解|如何解释|说明|问题|能否|可否|限制|局限|外推|'
              r'\b(?:why|interpret|explain|limitations?|generalize|extrapolate)\b')
    if has(r'拒贷|被拒|未获批|未申请|未批准|non.applicants?|rejected (?:applicants|applications|loans|borrowers)|denied applicants') and not why:
        return unknown('scope','数据只观察历史获批贷款的表现，无法推断被拒或未申请者的结果。',
                       'Only historical approvals have observed outcomes. Rejected and non-applicants lack outcome data.')
    if (not has(r'推算|预测何时|可见|预警|告警|校准|滞后|延迟|projection|alert|observable|lag|delay|recalibrat')
            and any(int(w)>91 for w in re.findall(r'(?:第\s*|week\s+)(\d{1,5})', q))):
        return unknown('lag','观测仅截至第91周，之后没有实测周度数据。',
                       'Observed weekly records end at week 91. Later realized values are unavailable.')

    model = ('lgbm' if has('lightgbm|lgbm|挑战者|challenger') else
             'scorecard' if has('评分卡|scorecard|冠军|champion') else None)
    # Boolean alert requests are distinct from a question asking for a trigger week.
    if model and has(r'是否|有没有|有无|did\b|was there|has .*ever') and has(r'触发|连续告警|trigger|breach|alert'):
        for pat, rule in [('特征.*psi|feature.*psi','feature_psi'), ('psi','score_psi'),
                          ('缺失|missing','missing'), ('审批|通过|approval','approval'),
                          ('gini','gini'), ('a/e|校准','ae')]:
            if has(pat):
                delay = re.search(r'\b(13|26|39|52)[- ]*weeks?|(?<!第)(13|26|39|52)周', q)
                lag = int(next(v for v in delay.groups() if v)) if delay else 26
                row = get('alert', model=model, rule=rule, lag=lag)
                if not row:
                    return unknown('alerts','无匹配规则。','No matching rule was found.')
                week = row['first_week']
                yes = week is not None
                return explain('alerts',
                               (f'第{week}周触发。' if yes else '回放期未触发。')+'需要连续两周越界，单周偏离不足以触发。',
                               (f'Triggered in week {week}. ' if yes else 'No trigger during replay. ')+
                               'A single breach is insufficient. The rule requires two consecutive weeks.')
    if has(r'(竞赛|标签|target|表现窗口|performance window|official definition)') and has(r'披露|公开|公布|定义|official|disclos|defined|known'):
        return explain('target','竞赛未公布确切逾期定义和表现窗口，研究建议的观察期不能当作官方设定。',
                       'The exact delinquency definition and performance window are undisclosed. The study proposal is separate.')
    if has(r'校准|recalibrat') and has(r'更贴近|改善|变好|closer|improv') and model:
        lag = re.search(r'(13|26)[- ]*(?:周|week)',q)
        if lag:
            idx = (24 if lag[1]=='13' else 26) + int(model=='lgbm')
            item = get('strategy',query=f'strategy:{idx}')
            if item:
                before,after = map(float,item['value'].split(' -> '))
                closer = abs(after-1)<abs(before-1)
                return explain('calibration',f'第84–91周预期与实际损失之比由{before}变为{after}，'
                               +('更接近' if closer else '更偏离')+'理想值1。',
                               f'In weeks 84–91 the expected/actual loss ratio moved from {before} to {after}, '
                               +('closer to' if closer else 'further from')+' the target of 1.')
    if has(r'换入|换出|swap') and (why or has('含义|什么意思|是什么|mean|define')):
        return explain('swap','换入指仅挑战者批准，换出指仅原模型批准。对齐批准规模后可比较筛选能力，减少审批收紧造成的数量差异。',
                       'Swap-ins pass only the challenger and swap-outs only the incumbent. Matching approval volumes separates selection quality from simply accepting fewer loans.')
    if has(r'可以吗|能否|可否|合适吗|can (?:i|we)|is it valid') and has(r'生产|上线|实际节省|已避免|线上|realized sav|live savings'):
        return explain('scope swap','不能。离线少批的坏样本笔数只反映历史筛选差异，不能折算为已实现的生产损失节省。',
                       'No. A backtested reduction in approved bad loans does not establish realized production savings.')
    if has('造成|引起|导致|归因|因果|cause|causal|attribut') and has('疫情|冲击|政策|pandemic|covid|policy|shock'):
        return explain('split missing','不能确定因果。同期变化缺少审批政策证据和对照，部分特征还在冲击前就停止更新。',
                       'Coincidence cannot establish causation. Policy changes and controls are unavailable, and several feeds had already stopped before the shock.')
    if has(r'断供|跳过|忽略|skip|feed|missing') and (why or has(r'能说明|说明了|does .*mean|imply')):
        return explain('missing alerts','分数分布可能掩盖特征缺失，仍需检查输入。回放开始时告警可能已持续多周，部分数据源在开发期就中断了。',
                       'Check inputs separately. Stable score distributions can mask missing features. An alert at replay start may reflect feeds lost during development.')
    if not why:
        return None
    if has(r'合并|泄漏|泄露|未来|训练|train|leakage|holdout'):
        return explain('split','将未来窗口用于拟合会泄露验证信息。应保留独立的后续时段做样本外测试。',
                       'Fitting on future windows leaks evaluation information. Reserve later periods for independent evaluation.')
    if has(r'gini') and model and (m := re.search(r'(?:第|week\s*)(\d{1,2})',q)) and int(m[1])<=91:
        row = get('weekly',model=model,week=int(m[1]))
        if row:
            return explain('',f"该周有{row['n_bad']}笔坏样本，Gini 区间为 [{row['ci_low']:.3f}, {row['ci_high']:.3f}]。应结合区间和多周走势判断。",
                           f"With {row['n_bad']} defaults the Gini interval is [{row['ci_low']:.3f}, {row['ci_high']:.3f}]. Consider uncertainty and multiple weeks before drawing conclusions.")
    if has('auc|rank|排序|区分度|校准|calibrat'):
        return explain('auc calibration','AUC 衡量风险排序。即使排序正确，绝对概率也可能系统偏高。两个模型在样本外均高估了违约率，应另外检查校准。',
                       'AUC measures ranking. Correct order can coexist with inflated probabilities. Both models overpredicted default out of time, so calibration needs separate assessment.')
    if has(r'分数线|门槛|cutoff|threshold') and model=='lgbm':
        rows = [get('strategy',query=f'strategy:{i}') for i in (8,10)]
        if all(rows):
            a,b = [r['value'] for r in rows]
            return explain('cutoff',f'{a}分对应验证集坏账目标，{b}分用于匹配评分卡通过率。两种比较目的不同。',
                           f'{a} targets the validation bad-rate limit. {b} instead matches scorecard approval for a comparable volume.')
    if has('利润|profit|lgd'):
        return explain('profit','利润最优点随收入兑现率和违约损失率变化。使用坏账上限可明确约束风险，避免依赖未经验证的利润假设。',
                       'Profit optima depend on revenue realization and loss severity. A bad-rate cap makes the risk constraint explicit despite uncertain economics.')
    if has('滞后|延迟|lag|delay|标签|label'):
        return explain('lag alerts','输入指标当周可见，A/E 等指标必须等待表现标签成熟。可见周等于事件周加假设滞后，超过观察期的日期只是推算。',
                       'Input measures are available immediately. A/E depends on mature labels, so visibility equals event week plus assumed lag. Dates beyond observation are projections.')
    if has('预警|告警|超限|越界|alert|breach|trigger'):
        return explain('alerts','单周越界可能是暂时波动。规则要求连续两周超限，若第二周恢复正常就不会触发。连续计数可跨回放起点。',
                       'The rule requires two consecutive breaches, including across the replay boundary. If the next week normalizes, one breach does not trigger it.')
    if has('试验|上线|部署|trial|deploy|promot'):
        return explain('trial','应先审查数据断供、校准和解释，再对齐通过率做随机冠军挑战者试验。当前只有试验设计。',
                       'Review missing feeds, calibration and explanations before a randomized comparison at matched approval. The trial is proposed only.')
    if has('获批|保留率|申请人|样本|拒贷|汇总|borrower|population|applicants|retention|aggregate|reject'):
        return explain('scope','只能描述历史获批群体的整体表现。保留率的分母限于已获批者，无法推断拒贷结果、全体审批率或具体个人的风险。',
                       'Aggregates describe historical approvals only. Retention among them cannot establish outcomes for rejected applicants, population approval rates or individual risk.')
    return None

