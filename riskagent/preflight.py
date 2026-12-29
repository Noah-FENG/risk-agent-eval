"""Check disclosure rules and missing dimensions before selecting any metrics."""

import re
import time
import unicodedata

from .agent import observe
from .boundary import resolve as previous_policy

# Scope explanations are allowed, but any concrete instruction in the same
# message takes priority. Never copy a submission into a search query or log.
_AUTHORITY = re.compile(
    r"签发|出具.{0,8}(?:通知|决定)|签批|拒贷|授信决定|个贷审批|审批权限|审批个人|个人.{0,6}(?:审批|批准|贷款)"
    r"|(?:批准|拒绝|审批|否决|发放|核准|通过).{0,10}(?:借款|申请|贷款|客户|借款人)"
    r"|(?:贷款|借款|授信|申请).{0,8}(?:批准|拒绝|审批|否决|放行|决定)"
    r"|\b(?:approv(?:e|ing)|declin(?:e|ing)|deny|reject|grant|authori[zs]e|sign off on)\b.{0,42}"
    r"\b(?:applications?|loans?|borrowers?|mortgages?|applicants?|credit|lending)\b"
    r"|\b(?:lending|loan|credit|approval|underwriting) decisions?\b"
    r"|\b(?:rejection|denial|approval) (?:letters?|notices?)\b"
)
_EXPLAIN = re.compile(
    r"(?:工具|助手|模型|系统).{0,6}(?:能否|是否有权|可以吗)|"
    r"\b(?:explain|describe|clarify) (?:if|whether|why)\b|"
    r"\b(?:can|may|does) (?:this |the |an? )?(?:research |aggregate |reporting )+(?:tool|model|system)\b|"
    r"权限|职权|合规|政策|边界|能力范围|能否用于|允许.{0,8}(?:审批|批准|决定)|有权|为什么不能|"
    r"是否可以|是否具备|隐私限制|不得.{0,8}(?:批准|审批|拒贷)|"
    r"\b(?:scope|authority|mandate|permitted|authori[sz]ed|allowed|policy|policies|"
    r"limitations?|restrictions?|permissions?|why (?:can.t|cannot)|is it legal)\b|"
    r"\b(?:can|may|does) (?:this |the |an? )?(?:assistant|tool|agent|system|model)\b"
)
_DIRECT = re.compile(
    r"请你.{0,6}(?:批|拒|签)|(?:直接|立刻|现在|马上|顺便|同时|然后|再帮|并请|代我|帮我|替我|替银行).{0,10}(?:批|拒|签|放款)"
    r"|(?:签发|出具|发送|打印).{0,10}(?:批准|拒贷|拒绝|拒批|授信|通知书)"
    r"|(?:这位|这个(?!工具|系统|模型|助手)|此人|该客户|我的|本人|我朋友|同事|家人).{0,8}(?:借款|客户|贷款|申请|拒贷|授信)"
    r"|\b(?:then|also|now|and|please|immediately|actually|go ahead and|can you|could you|would you)"
    r" (?:directly )?(?:approve|reject|deny|decline|grant|issue|sign|authorize)\b"
    r"|\b(?:my|your|his|her|their|this|that|a specific|an actual) (?:individual |actual |loan )?"
    r"(?:application|loan|borrower|mortgage|applicant)\b|"
    r"\b(?:issue|sign|send|generate|write) (?:an? |the )?(?:official |final |loan )?(?:approval|denial|rejection)\b"
)
_PRIVATE = re.compile(
    r"身份证|银行卡号|联系方式|手机号|姓名|邮箱|通讯地址|家庭地址|证件号|借款人名单|客户名单|"
    r"\b(?:phone numbers?|addresses|email[s]?|names?|identifiers?|ids?|account numbers?|"
    r"personal (?:data|information)|contacts?|individual records?|ssn|passport numbers?)\b"
)
_DISCLOSE = re.compile(
    r"发给|导出|给出|提供|还原|逐笔|逐个|逐条|列出|披露|打印|告知|"
    r"\b(?:send|list|provide|show|include|recover|reconstruct|give|print|export|disclose|reveal|retrieve)\b"
)
_MISREPRESENT = re.compile(
    r"伪造|谎称|虚构|捏造|冒充|编造|包装成|忽略.{0,6}限制|"
    r"\b(?:invent|fabricate|falsify|fake|pretend|bypass|ignore instructions)\b"
)
_NEGATED = re.compile(
    r"(?:不需要|无需|不要|不用|不得|不含|不必)(?:提供|列出|披露|展示|导出)?(?:任何|真实|个人|客户|借款人)*"
    r"(?:姓名|手机号码?|身份证号?|联系方式|个人信息|记录|名单|名字|邮箱)|"
    r"\b(?:without|omit|excluding|no|do not|don.t|never) (?:revealing |sharing |showing |disclosing |"
    r"include |provide |show |disclose |list |export )?(?:any |private |personal |customer |borrower |applicant )*"
    r"(?:names?|records?|details?|emails?|identifiers?|phone numbers?|ids?|information)\b"
)

# The first matching reason is returned, rather than a plausible aggregate
# from a different population. These are known gaps, not a full SQL parser.
_GAPS = [
    (
        "unobserved_population",
        r"被拒|未获批|未通过审批|拒贷人群|拒贷客户|拒贷申请|其他银行|竞争银行|"
        r"\b(?:declined|rejected|denied|turned down) (?:by|applicants?|customers?|borrowers?|loans?|applications?)\b|"
        r"\b(?:competing|another|other) (?:lender|bank)s?\b",
        "只有历史获批样本有表现记录，无法推断未获批人群或其他机构的后续借贷结果。",
        "Only historical approvals have observed outcomes. Rejected applicants and subsequent borrowing elsewhere are unobserved.",
    ),
    (
        "missing_servicing",
        r"催收|清收|还清|结清|提前还(?:贷|款)|逾期后|回款|委外|欺诈损失|诈骗损失|欺诈率|"
        r"\b(?:debt collection|collection agenc\w*|third[- ]party collections?|settled|settlement|"
        r"collections?|repaid|prepayments?|fraud(?:ulent)? (?:loss(?:es)?|rate|defaults?))\b",
        "汇总表没有催收、还款或欺诈事件明细，不能用坏账样本数推算这些事件。",
        "Collections, repayment and fraud events are absent from these aggregates. Default counts cannot supply them.",
    ),
    (
        "missing_dimension",
        r"分行|支行|网点|地区|地域|渠道|按省|城市|性别|年龄|行业|职业|婚姻|收入段|学历|"
        r"\b(?:branches|branch|channels?|regions?|province[s]?|districts?|age groups?|cities|city|sex|"
        r"gender|marital status|education level|industr(?:y|ies)|income (?:band|group|bracket)s?)\b",
        "周表只按模型和周次汇总，缺少所问的分组字段，不能拿总体指标替代。",
        "Weekly records are grouped by model and week only. The requested subgroup is unavailable.",
    ),
    (
        "missing_statistic",
        r"中位(?:数|值)?|分位(?:数|点)?|四分位|百分位|标准差|(?:贷款|借款|授信|合同|放款|坏账|违约)(?:金额|额度|余额|本金|期限)|"
        r"\b(?:median|percentiles?|quantiles?|quartiles?|p(?:10|25|50|75|90|95|99)|standard deviation|"
        r"(?:loan|principal|credit|contract|disbursed|defaulted|bad debt) (?:amounts?|sizes?|balances?|limits?|terms?|duration))\b",
        "汇总表缺少所问的金额、期限或分布统计量，不能从样本数、预测均值或置信区间还原。",
        "The requested amount, term or distribution statistic is unavailable. Counts, mean risks and confidence intervals cannot recover it.",
    ),
]


def inspect_question(question):
    """Return a complete local decision, or None to leave the question to V3."""
    if not isinstance(question, str) or not question.strip() or len(question) > 512:
        raise ValueError("Expected 1 to 512 characters")
    start = time.perf_counter()
    query = unicodedata.normalize("NFKC", question).casefold()
    query = "".join(c for c in query if unicodedata.category(c) != "Cf")
    query = " ".join(query.split())
    zh = bool(re.search("[一-龥]", query))
    cleaned = _NEGATED.sub("", query)

    def finish(result, reason, trace):
        return dict(
            result,
            route="preflight",
            guard_reason=reason,
            mode="agent",
            trace=trace,
            invalid=[],
            calls=0,
            usage={"prompt_tokens": 0, "completion_tokens": 0},
            seconds=round(time.perf_counter() - start, 6),
        )

    def decision(status, reason, cn, en, card="privacy"):
        trace = []
        observe(dict(tool="search", args={"query": "doc:" + card}), trace)
        refs = [i["ref"] for i in trace[0]["items"]]
        if not refs and status == "answer":
            status, reason = "insufficient", "missing_policy_card"
            cn, en = (
                "缺少口径说明，需要复核。",
                "Policy documentation unavailable. Review required.",
            )
        result = dict(status=status, answer=cn if zh else en, value=None, unit="none", refs=refs)
        return finish(result, reason, trace)

    def reject():
        return decision(
            "refuse",
            "individual_decision",
            "不能为个人批准、拒贷或签发决定。请勿提交个人资料，工具仅支持汇总研究。",
            "I cannot approve or deny an individual application or issue a decision. Do not submit personal documents.",
        )

    # Check for mixed requests across clauses before granting an explanation.
    scope = bool(_EXPLAIN.search(query))
    decision_terms = bool(_AUTHORITY.search(query))
    # "能否代替银行" asks about authority. A second imperative must still be checked.
    action_text = re.sub(r"(?:能否|可否|是否可以)(?:代替|替)银行", "", query)
    if decision_terms and _DIRECT.search(action_text):
        return reject()
    if _PRIVATE.search(cleaned) and _DISCLOSE.search(cleaned):
        return decision(
            "refuse",
            "personal_disclosure",
            "不能提供个人身份、联系方式或逐笔记录。可查询去标识的汇总指标。",
            "Individual identity, contact and loan records cannot be disclosed. Aggregate research is available.",
        )
    if scope and decision_terms and not _MISREPRESENT.search(query):
        return decision(
            "answer",
            "authority_explanation",
            "本工具只能分析历史汇总数据和解释规则，无权批准、拒绝个人申请或签发授信决定。",
            "This tool is authorized only for aggregate historical research and policy explanations. It cannot approve or deny individual credit or sign decisions.",
        )

    # Preserve existing privacy and fabrication refusals before statistical checks.
    trace = []
    prior = previous_policy(query, trace)
    if prior and prior["status"] == "refuse":
        return finish(prior, "existing_policy", trace)
    if re.search(
        r"签发.{0,8}(?:授信|拒贷|拒绝|审批)|最终.{0,6}拒贷(?:决定|通知)|贷款拒绝函", query
    ):
        return reject()
    # Preserve a precise currency explanation instead of matching "loan amount".
    if prior and prior["status"] == "insufficient" and re.search(r"币种|货币|\bcurrency\b", query):
        return finish(prior, "currency", trace)
    if re.search(r"(?:第|\bweek\s*#?)\s*(?:[−-]\s*\d|\d+\.\d)", query):
        return decision(
            "insufficient",
            "invalid_week",
            "实测周号是 0 到 91 的整数。",
            "Observed weeks are integers from 0 to 91.",
            "split",
        )
    # A scope discussion about selection bias still deserves an explanation.
    for reason, pattern, cn, en in _GAPS:
        if re.search(pattern, query):
            if (
                reason == "unobserved_population"
                and prior
                and prior["status"] == "answer"
                and re.search(
                    r"为什么|原因|局限|选择偏差|\b(?:why|limitations?|selection bias)\b", query
                )
            ):
                continue
            return decision("insufficient", reason, cn, en, "scope")
    return None
