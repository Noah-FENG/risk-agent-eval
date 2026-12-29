"""Compile bilingual weekly requests to data-independent plans."""

import re
from dataclasses import asdict

from .quant import LAGS, PP, QUALITATIVE, RULES, Query
from .series import UNITS, Plan, Unavailable, execute

# Specific compound metrics consume their own words before simple fields are matched.
FIELDS = {
    "width": r"(?:置信区间|区间).{0,8}宽|(?:宽度|width|wide).{0,28}(?:interval|gini|ci\b)|(?:interval|ci\b).{0,10}width",
    "good": r"(?:非|未|没有|剔除|去除|去掉|扣除|排除)(?:被)?(?:标记|判定|认定)?(?:为)?(?:违约|坏样本|坏账)|正常贷款|non[- ]?(?:bad|default)\w*|good loans|not (?:marked as )?(?:bad|default\w*)|(?:label|target)\s*(?:of|=|is)?\s*(?:0\b|zero)",
    "mean_pd": r"预测(?:的)?(?:平均)?(?:违约率|违约概率|坏账率)|\b(?:mean[ _])?pd\b|predicted (?:default|bad) rate",
    "bad_rate": r"坏账率|违约率|坏样本率|不良率|(?:bad|default|observed)[ _-]rate|fraction of defaults",
    "n_bad": r"坏(?:账|样本)(?:数|笔数)?|违约(?:笔数|数|贷款)|\b(?:bads?|bad loans?|defaults?|defaulted loans?|n_bad)\b",
    "n": r"样本(?:总?量|总?数)|贷款(?:总数|笔数)|总笔数|sample size|loan count|\bn\b|number of loans|total loans",
    "approval_shift": r"通过率偏(?:移|离)|approval[ _]shift",
    "approval_at_cutoff": r"通过率|审批率|保留率|approval (?:rate|at cutoff)|retention rate",
    "score_psi": r"(?:分数|评分|score[ _]?)?psi(?![a-z])|分数稳定性指数",
    "gini": r"gini|基尼",
}
METRIC = re.compile("|".join(f"(?P<{name}>{pattern})" for name, pattern in FIELDS.items()))
SPAN = re.compile(
    r"(?:第\s*|\bweeks?\s*)([0-9]+)\s*周?\s*(?:到|至|through|to|[-~—])\s*(?:第|week)?\s*([0-9]+)"
)
LIST = re.compile(
    r"(?:第\s*|\bweeks?\s*)\d+(?:\s*周?\s*(?:、|,\s*(?:and)?|和|与|及|and|&)\s*(?:第|week)?\s*\d+)+"
)
HIGH = r"最高|较高|最大|最多|更高|更大|highest|largest|greatest|maximum|higher|most|peak"
LOW = r"最低|较低|最小|最少|更低|更小|lowest|smallest|minimum|lower|fewest"
CHANGE = r"变化|变动|改变|增幅|增长|增加|变了|change|delta|increase|growth"
GAP = r"差|相减|减去|减|gap|difference|minus|subtract|spread"
POOL = r"合并|合在|整体|汇总|加权|合计|总共|总和|累计|共计|总笔数|总数|总量|pool(?:ed|ing)?|combined|together|weighted|total|sum of"
MEAN = r"算术平均|简单平均|等权平均|周均|平均值|平均数|unweighted|simple (?:average|mean)|arithmetic mean|average (?:of|across|over)"
ALERT = r"预警|告警|报警|alert|alarm|trigger"
VISIBLE = r"可见|看到|可观测|获知|visible|observable|known|available|seen"
TRIGGER = r"触发|超限|满足|发生|event|trigger|breach|fired"
COMPARISONS = {
    ">=": r">=|≥|至少|不低于|at least",
    "<=": r"<=|≤|最多|不高于|at most",
    ">": r">|高于|大于|超过|above|exceed(?:s|ed)?|greater than",
    "<": r"<|低于|小于|不到|below|less than",
}


def weeks_for(query, expand):
    """Expand explicit inclusive windows, but keep endpoints for a change."""
    if match := SPAN.search(query.q):
        first, last = map(int, match.groups())
        if SPAN.search(query.q, match.end()):
            raise Unavailable("Multiple windows")
        if expand:
            if not 0 <= first <= last <= 91:
                raise Unavailable("Invalid time window")
            return tuple(range(first, last + 1))
        return first, last
    if match := LIST.search(query.q):
        return tuple(dict.fromkeys(map(int, re.findall(r"\d+", match[0]))))
    return tuple(query.weeks)


def operation(q, metric):
    h = q.has
    if h(r"绝对差|相差|极差|absolute difference|absolute gap|range of|how far apart|spread") or (
        h(HIGH) and h(LOW) and h(GAP)
    ):
        return "spread"
    if h(r"相对|relative|增长率|环比|percent(?:age)? change"):
        return (
            "decline" if h(r"减少|下降|降幅|降低|drop|decline|reduction|decrease") else "relative"
        )
    if h(MEAN) and not h(r"加权|(?<!un)weighted"):
        return "mean"
    if h(POOL):
        if h("合计|总和|总共|累计|共计|total|sum of") and not h("合并|加权|pooled|weighted"):
            return "sum"
        return "pool" if metric in ("mean_pd", "bad_rate") else "sum"
    if h(r"平均|average|\bmean\b") and not h(CHANGE + "|" + GAP) and metric != "mean_pd":
        return "mean"
    if h(r"growth rate"):
        return "relative"
    if h(r"倍|比值|ratio of|divided by|times as"):
        return "divide"
    if h(r"后者减前者|subtract .* from |later.*minus.*earlier|后.*减.*前"):
        return "change"
    if h(r"minus|减去|前者减后者|较第|比第|compared (?:to|with)"):
        return "subtract"
    if h(CHANGE):
        return "change"
    if h(GAP):
        return "subtract"
    return "read"


def event_source(q, metric):
    # Resolve the rule nearest the alert noun, leaving the other field for projection.
    anchor = re.search(ALERT, q.q)
    rules = [
        (abs(m.end() - anchor.start()), key)
        for key, pattern in RULES.items()
        if (m := re.search(pattern, q.q))
    ]
    if not rules or len(q.models) != 1 or len(q.delays) > 1:
        return None
    rule = min(rules)[1]
    if rule == metric or (rule == "approval" and metric == "approval_at_cutoff"):
        return None
    if q.lag not in LAGS:
        raise Unavailable("Unsupported label lag")
    first, seen = q.has(TRIGGER), q.has(VISIBLE)
    if not (first or seen):
        return None
    if first and seen and q.has(CHANGE + "|" + GAP):
        fields = ("first_week", "known_at_week")
    else:
        fields = ("known_at_week" if seen else "first_week",)
    return rule, q.lag, fields


def projection(q):
    """Bind extrema to a selector, which may differ from the output column."""
    matches = list(METRIC.finditer(q.q))
    fields = list(dict.fromkeys(m.lastgroup for m in matches))
    if not fields:
        return None
    if "width" in fields and "gini" in fields:
        fields.remove("gini")
    if "n" in fields and len(fields) > 1 and q.has("加权|权重|weight"):
        fields.remove("n")
    if q.has("置信|confidence|区间|interval") and "width" not in fields:
        return None
    if q.has(r"预测误差|校准差|prediction error|calibration gap") and set(fields) <= {
        "mean_pd",
        "bad_rate",
    }:
        if q.has(r"绝对|absolute|相对|relative|实际.*减|observed.*minus|actual.*minus"):
            return None
        fields = ["error"]
    if fields == ["n_bad"] and q.has(r"占比|比例|\b(?:share|fraction|proportion|percentage) of\b"):
        fields = ["bad_rate"]

    if q.has(HIGH) != q.has(LOW) and not q.has(PP + r"|how much|minus|减去|比值"):
        extreme = re.search(HIGH + "|" + LOW, q.q)
        op = "max" if q.has(HIGH) else "min"
        if len(fields) == 2:

            def distance(m):
                return max(m.start() - extreme.end(), extreme.start() - m.end(), 0)

            selector = min((m for m in matches if m.lastgroup in fields), key=distance).lastgroup
            fields.remove(selector)
            return fields[0], op, selector
        if len(fields) == 1:
            by_week = q.has(r"哪一?周|第几周|周号|which week|week number")
            return "week_num" if by_week else fields[0], op, fields[0]
    if len(fields) == 1:
        return fields[0], operation(q, fields[0]), None
    return None


def count_weeks(q):
    fields = {m.lastgroup for m in METRIC.finditer(q.q)}
    if len(fields) != 1 or len(q.models) != 1:
        raise Unavailable("One series required")
    field = fields.pop()
    thresholds = [
        (op, m)
        for op, pattern in COMPARISONS.items()
        for m in re.finditer(rf"(?:{pattern})\s*(\d+(?:\.\d+)?)\s*(%)?", q.q)
    ]
    if len(thresholds) != 1:
        raise Unavailable("One threshold required")
    symbol, found = thresholds[0]
    if found[2] and UNITS[field] != "ratio":
        raise Unavailable("Incompatible threshold unit")
    limit = float(found[1]) / (100 if found[2] else 1)
    return Plan(tuple(q.models), weeks_for(q, True), field, "count", condition=(symbol, limit))


def compile_plan(q: Query):
    h = q.has
    if (
        not q.models
        or h(QUALITATIVE)
        or h(r"损失|loss|特征|feature|auc|分别|各自|respectively|基点|basis points?")
    ):
        return None
    if (
        not q.delays
        and (SPAN.search(q.q) or LIST.search(q.q))
        and not h(ALERT)
        and h(r"几周|多少(?:个)?周|周数|周有多少|how many weeks|number of weeks")
    ):
        return count_weeks(q)
    # Other thresholds and external operands use the specialized calculators.
    if h(r"\d+\.\d+|\d\s*%|阈值|门限|threshold"):
        return None
    selection = projection(q)
    if not selection:
        return None
    metric, op, selector = selection
    models = tuple(q.models)
    if h(ALERT):
        if h(r"相隔|间隔|几周|how many weeks|which week|week number|何时|^\s*when "):
            return None
        event = event_source(q, metric)
        if not event:
            return None
        if len(event[2]) == 2:
            op = "spread" if op == "spread" else "change"
        return Plan(models, (), metric, op, selector, event, h(PP))

    if q.delays or not q.weeks:
        return None
    weeks = weeks_for(q, op in {"sum", "mean", "pool", "min", "max", "spread"})
    if len(weeks) == 1 and len(models) == 1:
        if metric not in ("good", "width", "error"):
            return None
        op = "read"
    elif len(models) == 2 and len(weeks) > 1:
        if op in ("pool", "mean", "sum"):
            raise Unavailable("Cannot pool across models")
        if not h(GAP) or op not in ("change", "subtract", "spread"):
            return None
        if h(CHANGE) and op != "spread":
            op = "change"
    elif op == "read":
        return None
    elif len(models) == 2 and op not in ("min", "max", "sum", "pool"):
        return None
    elif len(weeks) == 2 and op in ("subtract", "change", "relative", "decline", "divide"):
        if not SPAN.search(q.q) and metric not in ("good", "error", "width"):
            return None
    return Plan(models, weeks, metric, op, selector, pp=h(PP))


def solve(question, trace):
    query = Query(question)
    try:
        plan = compile_plan(query)
        if plan is None:
            return None
        value, unit = execute(plan, query)
        label = f"{plan.operation}({plan.metric})"
        if plan.selector and plan.selector != plan.metric:
            label = f"{plan.metric} @ {plan.operation}({plan.selector})"
        if plan.condition:
            symbol, limit = plan.condition
            label = f"count({plan.metric} {symbol} {limit:g})"
        result = query.answer(label, value, unit)
        result["plan"] = {k: v for k, v in asdict(plan).items() if v is not None}
    except (ValueError, ArithmeticError) as exc:
        result = dict(
            status="insufficient",
            value=None,
            unit="none",
            refs=query.refs,
            reason=str(exc),
            answer="时间、口径或运算不兼容，无法得到唯一结果。"
            if query.zh
            else "The requested time window, units or operation do not give a unique answer.",
        )
    trace.extend(query.trace)
    return result
