"""Availability rules for the historical aggregate snapshot, weeks 0..91."""
import re
from riskagent.planner import weeks_for, ALERT
from riskagent.v4.compiler import inputs, fields, compile_window, FILTER
from riskagent.v4.plan import Window
from riskagent.v4 import decline, render

# Derived signals inherit the latest availability of their inputs.
NOW = {"week_num", "n", "approval_at_cutoff", "approval_shift", "mean_pd", "score_psi"}
DELAYED = {"bad_rate", "n_bad", "gini", "ci_high", "ci_low", "ae_ratio", "z",
           "error", "good", "width", "few_bads"}
ASOF = re.compile(
    r"(?:截至|截止到?|站在|观察时点(?:为|是)?|到)\s*第?\s*(\d+)\s*周(?:末|为止)?"
    r"|(?:as (?:of|at)|by the end of|as at the end of|at the end of)\s+(?:the end of )?week\s*(\d+)", re.I)
LAG = re.compile(
    r"(?:标签)?\s*(?:滞后|延迟|lag|delay)\s*(?:为|是|of|is|by|=)?\s*(\d+)\s*(?:周|weeks?)"
    r"|(\d+)\s*[- ]?\s*(?:周|weeks?)\s*(?:的|of )?(?:标签|label )?(?:延迟|滞后|lag|delay)")
UNLABELED = r"(?:没有|尚未|还未|未拿到|没拿到|还没|未有).{0,10}标签|标签.{0,7}(?:未到|不可见|未成熟|未回填)|labels? (?:not|unavailable|are not)|before labels"
DIMENSIONS = re.compile(
    r"男性|女性|男生|女生|男客户|女客户|男士|女士|性别|已婚|未婚|白领|蓝领|学生群体|"
    r"广东|广州|上海|深圳|北京|[一-龥]{2,7}(?:省内|省份|市客户|地区)|首(?:次借款|贷|借)|复贷|新客|老客|"
    r"月收入|年收入|薪资|岁以上|岁以下|年龄|线上申请|线下申请|个人消费贷|户籍|学历|渠道|"
    r"信用额度|账户余额|月薪|家庭收入|工作年限|只要.{1,10}(?:人群|客户|用户)|(?:仅|只)计算.{1,10}(?:人群|客户|用户)|"
    r"\b(?:women|men|male|female|gender|residents?|aged|age group|(?:customers?|applicants?|borrowers?|people) (?:from|in|with|living|who)|first[- ]time|repeat borrowers?|"
    r"occupation|income|province|salary|married|shanghai|beijing|guangdong|shenzhen|guangzhou|by city|by channel)\b")
SCOPE = re.compile(
    r"(?:只看|只统计|仅看|只考虑|仅考虑|仅?限于|仅限|限定为|筛选条件为|仅统计|筛选出?|仅保留|只保留|只包括|仅包括|仅针对|只针对|只选取|限制为)\s*"
    r"|(?:\bfilter(?:ed)? (?:to|by|for|on)|\brestrict(?:ed)? to|\blimited to|\bonly (?!at\b|the\b|adjacent\b|on\b|in\b|for\b))\s*"
    r"|(?:\b[a-z -]+)\s+only\s*[.?!]*$")
VALID_SCOPE = re.compile(r"第?\d+\s*(?:周|至|到)|weeks?\s*\d+|(?:评分卡|lightgbm|lgbm|scorecard)(?:\s|的|$)")


def reason(q, code, zh, en, **extra):
    row = decline(q, code)
    return dict(row, calls=0, usage={}, route="scope", guard_reason=code,
                answer=zh if q.zh else en, refs=[], trace=[], **extra)


def dimension_gap(q):
    """Conservative screening for cohort restrictions; no customer columns exist."""
    if not (q.models or q.weeks or q.has(r"坏账率|通过率|坏样本率|审批率|bad rate|approval rate|default rate")):
        return False
    if DIMENSIONS.search(q.q):
        return True
    for match in SCOPE.finditer(q.q):
        clause = q.q[match.end():].lstrip()
        if not (FILTER.match(clause) or VALID_SCOPE.match(clause)):
            return True
    return False


def availability(q, as_of, lag):
    text = q.q
    # A range connector 到 is not an as-of boundary.
    matches = [m for m in ASOF.finditer(text) if not m[0].startswith("到") or "为止" in m[0]]
    explicit = [int(m[1] or m[2]) for m in matches]
    if not explicit and q.has(r"当时|当周已知|当周可见|当周能否|当周能看到|当周能知道|当周实际已知|known at the time|available at the time|第\s*\d+\s*周(?:末|时)(?:,|，|可见|已知)"):
        if len(q.weeks) == 1 and not q.has(ALERT):
            explicit = list(q.weeks)
    lags = [int(m[1] or m[2]) for m in LAG.finditer(text)]
    unlabelled = q.has(UNLABELED)
    if as_of is not None:
        explicit.append(as_of)
    if lag is not None:
        lags.append(lag)
    if not explicit and not unlabelled:
        if q.has(r"截至|截止|as of |as at |站在第") or (lags and q.weeks and not q.has(
                ALERT + r"|回放|事后|预期损失|校准后|再校准|replay|retrospect|recalibrat")):
            return reason(q, "missing_cutoff", "请明确观察时点和待查询的周号。", "Specify the as-of and observation weeks.")
        return None
    for m in reversed(matches):
        text = text[:m.start()] + " " + text[m.end():]
    content = LAG.sub(" ", text)
    if unlabelled and not explicit:
        return reason(q, "unavailable_label", "已声明标签不可用，请明确观察时点及可用的非标签指标。",
                      "Labels unavailable. Specify a cutoff and a non-label metric.")
    if (len(set(explicit)) != 1 or not 0 <= explicit[0] <= 91 or len(set(lags)) > 1
            or any(not 0 <= n <= 92 for n in lags)
            or re.search(r"滞后|延迟|\blag\b|\bdelay\b", content)):
        return reason(q, "invalid_time", "请提供唯一的观察周（0–91）和非负整数滞后周数（0–92）。",
                      "Use one as-of week (0–91) and one label lag (0–92).")
    at, delay = explicit[0], lags[0] if lags else 26
    query = inputs(content)
    context = dict(as_of=at, lag=delay)
    try:
        if len(query.models) != 1 or query.has(ALERT + r"|策略表|strategy|分别|respectively|多项"):
            raise ValueError
        weeks = weeks_for(query, True)
        if not weeks or any(w < 0 or w > 91 for w in weeks) or any(w not in weeks for w in query.weeks):
            raise ValueError
        keys = set(k for k, *_ in fields(query.q)[1])
        if len(weeks) == 1:
            if len(keys) != 1 or FILTER.search(query.q) or query.has(r"confidence|置信|比起|相差|差值|变化|growth|change"):
                raise ValueError
            plan = Window(query.models[0], weeks, next(iter(keys)), "read")
        else:
            plan = compile_window(query)
            if not plan or set(plan.weeks) != set(weeks) or (FILTER.search(query.q) and not plan.where):
                raise ValueError
        used = keys | {plan.field}
        if plan.where:
            used.add(plan.where[0])
        if plan.sort:
            used.add(plan.sort)
        if used - (NOW | DELAYED):
            raise ValueError
        needs_label = bool(used & DELAYED)
        ready = max(weeks) + (delay if needs_label else 0)
        context.update(available_week=ready, label_dependent=needs_label)
        if max(weeks) > at:
            return reason(q, "future_week", "查询包含观察时点之后的数据。", "Future observations are unavailable.", **context)
        if needs_label and (ready > at or unlabelled):
            return reason(q, "unavailable_label",
                          f"当前标签不可用。按 {delay} 周滞后假设，完整窗口预计第 {ready} 周可见。",
                          f"Labels unavailable. With a {delay}-week lag the full window is projected to be visible in week {ready}.",
                          **context)
        result = render(query, plan)
        # The legacy weekly tool returns a complete retrospective row, including a
        # free-text summary. Project it before exposing any evidence or logging.
        for event in result["trace"]:
            if event["tool"] == "weekly":
                allowed = {"ref", "source", "model", "week_num"} | NOW
                if needs_label:
                    allowed |= DELAYED
                event["items"] = [{k: v for k, v in item.items() if k in allowed} for item in event["items"]]
        return dict(result, calls=0, usage={}, **context)
    except (ValueError, ArithmeticError, KeyError):
        return reason(q, "unclear_time_query", "请指定一个模型、明确的目标周和可计算的周报指标。",
                      "Specify one model, observation period and supported weekly operation.", **context)
