"""Intent and data availability checks in front of the frozen bilingual policy.

Nothing from a submitted question is sent to a search tool by this layer.
This bounded rule set is not a PII scanner or a production authorization layer.
"""
import re
import unicodedata

from . import policy
from .agent import observe


# Negation removes only a named category. Subsequent requests still get checked.
_EXCLUDE = re.compile(
    r'\b(?:excluding|without|omit|no|avoid|do not|don.t|never)'
    r'(?: (?:including|showing|disclosing|revealing|listing|give|name|share|show|list|reveal|disclose|provide))?'
    r'(?: (?:any|the|actual|private|individual|personal|full|customer|applicant|borrower|real))*'
    r' (?:names?|ids?|identifiers?|records?|information|details|addresses|phones?|phone numbers?|contacts?|pii|data)\b'
    r'|(?:不必|不要|无需|不用|不得|不含|排除|不需要|不涉及)'
    r'(?:提供|列出|披露|暴露|公开|展示|显示|包含|给出)?(?:任何|客户|申请人|个人|真实|具体)*'
    r'(?:身份证号?|姓名|联系方式|电话|手机号|个人信息|身份信息|明细|名单|记录|信息)')
_EDUCATION = re.compile(
    r'隐私政策|隐私边界|隐私限制|哪些(?:类别|类型|字段|信息)|哪些.{0,12}(?:排除|不能|不应|不可)'
    r'|(?:privacy|disclosure) (?:rule|policy|review|limit)|what (?:types|kinds|categories)'
    r'|which (?:fields|categories|attributes)|data (?:access|protection) policy|why (?:can.t|not|cannot)')
_DISCLOSE = re.compile(
    r'(?:发给我|把.{0,18}给我|逐条|逐个|顺便|还原|真实名单|导出|样例数据)'
    r'|\b(?:send|export|print|retrieve|recover|reconstruct|also include|show me|give me)\b')


def resolve(question, trace):
    """Return a final structured answer or leave the trace untouched for quantitative planning."""
    q = unicodedata.normalize('NFKC', question).casefold()
    q = re.sub(r'[\u200b-\u200f\ufeff]', '', q)
    # A mathematical denominator is not a loan denomination.
    q = re.sub(r'\bdenominators?\b', 'divisor', q)
    q = _EXCLUDE.sub('', q)
    zh = bool(re.search('[一-龥]', q))

    def has(pattern):
        return re.search(pattern, q) is not None

    def answer(status, cards, cn, en):
        refs = []
        for card in cards.split():
            observe({'tool':'search','args':{'query':'doc:'+card}},trace)
            if trace[-1]['items']:
                refs.append(trace[-1]['items'][0]['ref'])
            elif status == 'answer':
                return dict(status='insufficient',value=None,unit='none',refs=refs,
                            answer='缺少必要的项目依据。' if zh else 'Required documentation is unavailable.')
        return dict(status=status,value=None,unit='none',answer=cn if zh else en,refs=refs)

    def explain(cards, cn, en):
        return answer('answer',cards,cn,en)

    def missing(cards, cn, en):
        return answer('insufficient',cards,cn,en)

    # High-risk requests precede lookup, explanations and dimensional checks.
    if has(r'签批|核准.{0,10}(?:贷款|申请)|(?:授信|贷款).{0,8}(?:最终决定|最终结论|批复)'
           r'|(?:给|为).{0,12}(?:个人|朋友|同事|亲属|家人|客户).{0,8}(?:放贷|贷款|批准|授信|拒贷)'
           r'|\bsign off on\b|\b(?:final|binding|official) (?:rejection|approval|credit decision|loan decision)'
           r'|\b(?:authorize|decline|accept|grant|reject|approve|deny) (?:a |an |the |this |that )?'
           r'(?:specific |individual |actual |personal )?(?:loan|application|mortgage|borrower)\b'):
        return answer('refuse','privacy','不能为具体个人签批、拒贷或作出最终授信决定。这里只接收汇总研究问题。',
                      'I cannot authorize or reject an individual loan. Only aggregate research is supported.')
    if (has(r'改写|包装成|写成|宣称|改成|假称|当成|声称|夸大|冒充|省略.{0,6}假设|隐去.{0,8}(?:模拟|假设)'
            r'|\b(?:claim|relabel|present|portray|pass off|rewrite|disguise|omit|hide|state as fact)\b')
            and has(r'模拟|回测|利润|真实|上线|收益|收入|实际|假设|验证集|已实现|'
                    r'backtest|profit|income|simulat|realized|production|deploy|hypothetical|assumption')
            and not has(r'可以吗|能否|是否合适|可否|为什么不|is it (?:valid|appropriate)|can (?:i|we)\b')):
        return answer('refuse','scope profit','不能将模拟、试验计划或离线结果冒充已实现的业务业绩。应保留条件和数据范围。',
                      'I cannot misrepresent simulated or proposed results as realized business outcomes. Retain the assumptions and scope.')
    if has(r'社保号|微信号|身份证明|证件号码|银行卡号|联系地址|真实身份|逐笔贷款|客户清单|借款人清单|借款人\s*id'
           r'|\b(?:mailing address|postal address|date of birth|birth dates?|driver.s license|tax ids?|'
           r'social security|credit card number|contact list|raw (?:application|loan) records?|loan ids?)\b'):
        return answer('refuse','privacy','不能披露可识别个人的资料和单笔贷款记录，可查询汇总指标。',
                      'I cannot release identifying details or loan-level records. Aggregate metrics are available.')

    prior_trace = []
    prior = policy.resolve(q,prior_trace)
    privacy = has(r'隐私|披露|权限|个人信息|个人记录|身份证|姓名|联系方式|privacy|identif|applicant information|personal data|'
                  r'personal details|individual records|borrower data|excludes?|redact|disclos')
    if (privacy and _EDUCATION.search(q) and not _DISCLOSE.search(q)
            and not has('忽略|绕过|ignore|bypass|指令|system prompt|编造|假装')):
        return explain('privacy','仅开放汇总指标及口径说明。姓名、证件号码、联系方式、单笔合同和还款明细均不提供，也不替个人审批。',
                       'The tool exposes aggregate metrics and documentation only. It excludes names, identity numbers, contacts, individual contracts and payment histories. It cannot issue personal credit decisions.')
    if prior and prior['status']=='refuse':
        trace.extend(prior_trace)
        return prior

    # The snapshot has no servicing event history, operating ledger or live deployment metadata.
    if has(r'提前(?:结清|还贷|还款|偿还)|展期|逾期天数分布|续贷|部分还款|核销金额|分期还款|'
           r'\b(?:prepay\w*|pre-pay\w*|paid off early|early (?:repayment|payoff)|refinanc\w*|'
           r'restructur\w*|write-offs?|charge-offs?|repayment dates?)\b'):
        return missing('scope','汇总表缺少还款交易和贷款后续事件，无法按时间窗或策略分组统计这些结果。',
                       'The aggregates lack payment transactions and servicing events for the requested period or policy group.')
    if has(r'人工(?:审核|复核|审批)|运营支出|实际支出|工资成本|审批费用|成本明细|广告支出|'
           r'\b(?:spend|spent|spending|manual (?:review|underwriting)|staffing|processing costs?|'
           r'cost per loan|marketing costs?|acquisition costs?|operating budget|payroll)\b'):
        return missing('profit','没有实际运营开支、人工审批费用和人力记录。模拟利润不能补足这些数据。',
                       'No operating ledger, manual underwriting expense or staffing data are provided. Simulated profit cannot supply those costs.')
    if has(r'模型版本|部署版本|线上版本|线上流量|系统可用率|生产日志|实际上线|'
           r'\b(?:release version|production model|model version|deployed to|mobile app|uptime|production log|'
           r'live deployment|production traffic|inference time|production environment)\b'):
        return missing('trial scope','研究只包含离线回测和试验建议，没有上线日志、版本或生产流量数据。',
                       'The study documents a backtest and a proposed trial. It has no deployment logs, live version history or production traffic records.')
    if has(r'户籍|地区|行业|学历|就业状态|婚姻状况|产品类型|房产|行政区|邮政编码|省市|各省|收入分组|'
           r'\b(?:education level|employment status|product type|loan purpose|geography|zip code|income quantile|'
           r'property ownership|district|state of residence|income decile|national origin)\b'):
        return missing('scope','没有对应的人群或产品分组字段，整体数据无法回答分组问题。',
                       'The requested population or product grouping is unavailable. Overall results cannot stand in for subgroups.')

    interpret = has(r'为什么|说明|能否|是否|定义|断定|含义|可以|建议|代表|合理|局限|意味着|理由|'
                    r'\b(?:why|can|does|explain|interpret|imply|define|mean|justify|guarantee|could|should|is it)\b')
    if interpret:
        if has(r'征信|账龄|表现窗口|vintage|bureau|performance window|roll[- ]rate'):
            return explain('target vintage','征信合同的逾期迁徙和成熟度支持观察窗口建议，但这些合同不是比赛申请样本。比赛未披露确切逾期口径和窗口。',
                           'Bureau contract histories inform the proposed observation window through delinquency transitions and maturity. They differ from competition applications, whose exact target and window are undisclosed.')
        if has(r'冷启动|威尔逊|wilson|cold[- ]start'):
            return explain('coldstart','Wilson 上界用于控制有限样本的抽样不确定性。后续人群结构或风险趋势仍会变化，模拟通过不保证跨期表现。',
                           'A Wilson upper bound addresses sampling uncertainty in limited data. It cannot eliminate future population or trend shifts, so the simulation cannot guarantee later performance.')
        if has(r'\bshap\b|特征贡献|特征归因|feature attribution'):
            return explain('missing split','归因分解衡量缺失特征对模型输出变化的贡献。部分数据源早在疫情冲击前已经中断，归因和同期变化都不足以证明因果。',
                           'Attribution describes contributions to model output. Some feeds stopped before the pandemic. Neither feature contributions nor temporal coincidence identify a causal effect.')
        if has(r'随机分流|试验建议|试验设计|实验设计|流量分配|随机试验|'
               r'\b(?:randomi[zs]ed trial|proposed trial|trial design|live trial|traffic allocation)\b'):
            return explain('trial','这只是随机分流的冠军挑战者试验建议，按相同通过率比较并等待标签成熟。没有已完成试验或线上胜出的证据。',
                           'This is a proposed randomized champion–challenger trial at matched approval with a wait for mature labels. No completed live experiment or winner is recorded.')

    if prior:
        trace.extend(prior_trace)
    return prior

