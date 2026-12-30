"""Bind weekly dimensions, filters and projections separately. No data values here."""
import re
import unicodedata

from ..planner import (METRIC, HIGH, LOW, MEAN, POOL, ALERT, LIST, SPAN,
                       event_source, weeks_for)
from ..quant import Query, QUALITATIVE
from ..series import Unavailable
from .plan import Window


def normalize(question):
    text = unicodedata.normalize("NFKC", question)
    # Python word boundaries include Han characters. Separate adjacent Latin tokens.
    text = re.sub(r"(?<=[一-龥])(?=[A-Za-z])|(?<=[A-Za-z])(?=[一-龥])", " ", text)
    return re.sub(r"标签(?:要等|需等|需要等待)|labels? (?:arrive|arrived) (?:after )?", "lag ", text,
                  flags=re.I)


def inputs(question):
    q = Query(normalize(question))
    q.q = re.sub(r"评[ ]*分[ ]*卡", "评分卡", q.q)
    return q


def fields(text):
    text = re.sub(r"没有被标为坏样本|非坏样本", "正常贷款", text)
    text = re.sub(r"预测\s*pd", "mean_pd", text)
    text = re.sub(r"(?<![a-z])mean_pd(?![a-z])", " mean_pd ", text)
    text = re.sub(r"share of all loans.*?turned out bad", "bad rate", text)
    text = re.sub(r"weekly bad rates?", "bad rate", text)
    text = re.sub(r"\bsample (?=grow|increase|change)", "sample size ", text)
    text = re.sub(r"坏账笔数", "坏样本数", text)
    pattern = re.compile(r"(?P<ae_ratio>a\s*/\s*e)|(?P<z>\bz\b)|" + METRIC.pattern)
    hits = [(m.lastgroup, m.start(), m.end()) for m in pattern.finditer(text)]
    if re.search(r"(?:gini|基尼).*(?:区间.*宽|widest|width)|widest.*interval", text):
        return text, [("width", 0, 0)]
    return text, hits


FILTER = re.compile(
    r"(?P<key>坏样本|坏账笔数|样本量|bad loans|score psi|分数\s*psi|gini|坏账率)"
    r"\s*(?:strictly )?(?P<cmp>不低于|不高于|超过|高于|低于|不足|above|below|at least|at most|>=|<=|>|<|≥|≤)"
    r"\s*(?P<v>\d+(?:\.\d+)?)(?P<pct>%?)"
    r"|(?P<few>fewer than|less than|at least|至少)\s*(?P<num>\d+)\s*(?:bad loans|笔坏样本)"
)
COMPARE = {"超过": ">", "高于": ">", "低于": "<", "不足": "<", "above": ">", "below": "<",
           "不低于": ">=", "不高于": "<=", "≥": ">=", "≤": "<=", "at most": "<=",
           "fewer than": "<", "less than": "<", "at least": ">=", "至少": ">="}
RANK = re.compile(r"第\s*(\d+|[一二三四五六七八九十])\s*(?=高|低|大|小|多|少)|"
                  r"\b(first|second|third|fourth|fifth|\d+(?:st|nd|rd|th))[- ]+(?=highest|lowest|largest|smallest)")
DIRECTION = HIGH + "|" + LOW + r"|第\s*(?:\d+|[一二三四五六七八九十])\s*[高低大小多少]|widest"


def filter_clause(text):
    filters = list(FILTER.finditer(text))
    if not filters:
        return text, ()
    if len(filters) != 1:
        raise Unavailable("Multiple conditions")
    m = filters[0]
    field = "n_bad" if m["few"] else fields(m["key"])[1][0][0]
    symbol = m["few"] or m["cmp"]
    op = COMPARE.get(symbol, symbol)
    threshold = float(m["num"] or m["v"])
    if m["pct"]:
        if field != "bad_rate":
            raise Unavailable("Percent threshold on non-rate")
        threshold /= 100
    if re.search(r"排除|剔除|exclude|excluding|omit", text[:m.start()]):
        op = {"<": ">=", ">": "<=", "<=": ">", ">=": "<"}[op]
    return text[:m.start()] + " " + text[m.end():], (field, op, threshold)


def ordinal(match):
    if not match:
        return 1
    token = match[1] or match[2]
    if token[0].isdigit():
        return int(re.match(r"\d+", token)[0])
    if match[1]:
        return "一二三四五六七八九十".index(token) + 1
    return ("first", "second", "third", "fourth", "fifth").index(token) + 1


def compile_window(q):
    """Return None outside the supported algebra; reject ambiguous partial matches."""
    if len(q.models) != 1 or q.delays or q.has(ALERT + "|" + QUALITATIVE):
        return None
    if not (SPAN.search(q.q) or LIST.search(q.q) or len(q.weeks) > 1):
        return None
    windows = weeks_for(q, True)
    if len(windows) < 2:
        return None
    if q.has(r"各自|分别|同时给|顺便|also give|respectively|each separately|并给出|分别列出"):
        raise Unavailable("Request one output")
    if q.has(r"(?<!第)几周|多少周|周数|how many weeks|number of weeks|range of|极差"):
        return None
    if q.has(r"去掉.*(?:最高|最低)|剔除.*(?:最高|最低)|excluding the (?:highest|lowest)"):
        raise Unavailable("Excluding an extremum needs an explicit plan")
    if q.has(r"第\s*[一二三四五六七八九十百]{2,}\s*[高低大小多少]|"
             r"(?:sixth|seventh|eighth|ninth|tenth|last|next)[ -](?:highest|lowest|largest|smallest)"):
        raise Unavailable("Use an explicit numeric rank")
    weights = q.has(r"(?<!非)加权|(?<!un)weighted|weight each")
    rest, where = filter_clause(q.q)
    text, hits = fields(rest)
    metrics = list(dict.fromkeys(h[0] for h in hits))
    if "n" in metrics and len(metrics) > 1 and weights:
        metrics.remove("n")
    if q.has("实际坏账笔数.*预测坏账笔数.*比|observed.*expected.*ratio") and not where:
        return Window(q.models[0], windows, "ae_ratio", "observed_expected")
    if len(metrics) == 1 and not where and q.has("增长率|relative increase|relative change"):
        if len(q.weeks) != 2:
            raise Unavailable("Need a start and an end")
        a, b = q.weeks
        base = re.search(r"以第\s*(\d+)\s*周为基|week (\d+) as (?:the )?base", q.q)
        if base:
            num = int(base[1] or base[2])
            if num not in (a, b):
                raise Unavailable("Base not in window")
            if b == num:
                a, b = b, a
        elif q.has("相对第"):
            a, b = b, a
        return Window(q.models[0], (a, b), metrics[0], "relative")
    if not metrics:
        if where and re.search("sample sizes|样本量", text):
            metrics = ["n"]
        else:
            return None
    sel = re.search(DIRECTION, text)
    if sel and re.search(HIGH, text) and re.search(LOW, text):
        if len(metrics) == 1 and re.search("times as|倍|multiplier", text):
            return Window(q.models[0], windows, metrics[0], "range_ratio", where=where)
        return None
    if sel:
        if re.search(r"阈值|关注线|threshold|[\d.]\s*%|\d+\.\d+|相差|差多少|百分点|percentage points", text):
            if where:
                raise Unavailable("Unresolved comparison")
            return None
        if len(metrics) > 2:
            raise Unavailable("Too many metrics")
        def distance(hit):
            return max(hit[1]-sel.end(), sel.start()-hit[2], 0)
        sort = min((h for h in hits if h[0] in metrics), key=distance)[0]
        target = next((m for m in metrics if m != sort), sort)
        if re.search(r"哪一?周|第几周|周号|which (?:of )?(?:the )?weeks?|week number", text):
            if target != sort and not re.search(r"that week|那周|该周", text):
                raise Unavailable("Ambiguous projection")
            target = "week_num"
        op = "low" if re.search(LOW + "|低|小|少", sel[0]) else "high"
        return Window(q.models[0], windows, target, op, sort, ordinal(RANK.search(text)), where)
    if len(metrics) != 1:
        if where:
            raise Unavailable("Unresolved filter")
        return None
    key = metrics[0]
    if re.search(r"中位数|median", text):
        op = "median"
    elif re.search("unweighted|非加权", text):
        op = "mean"
    elif weights or re.search(POOL + r"|sum the", text):
        op = "pool" if key in ("mean_pd", "bad_rate") else "sum"
    elif re.search(MEAN, text):
        op = "mean"
    elif where:
        raise Unavailable("Filter without aggregation")
    else:
        return None
    if re.search(r"增长|相对|变化|差值|growth|relative|minus|difference|maximum change", text):
        return None
    return Window(q.models[0], windows, key, op, where=where)


def event_window(q):
    """Select rows relative to an alert, then compute on those weekly observations."""
    if not q.has(ALERT) or not q.models or len(q.delays) > 1:
        return None
    previous = q.has(r"前一周|上一周|two consecutive weeks|previous week|preceding week")
    following = q.has(r"following week|next week|后一周|下一周")
    if len(q.models) == 1 and q.has("approval rate|通过率") and q.has("change|变化|变了") and q.has("seen|visible|可见") and q.has("was met|触发|满足|trigger"):
        source = Query(q.q.replace("was met", "trigger"))
        event = event_source(source, "approval_at_cutoff")
        if not event:
            raise Unavailable("Ambiguous event")
        item = q.get("alert", model=q.models[0], rule=event[0], lag=event[1])
        return Window(q.models[0], (item["first_week"], item["known_at_week"]), "approval_at_cutoff", "change")
    if previous and q.has(r"坏样本|坏账笔数|bad loans|bads") and q.has(
            r"合计|共计|总共|合并|across|together|total|sum"):
        field, op, offsets = "n_bad", "sum", (-1, 0)
    elif following and q.has(r"approval rate|通过率") and q.has(r"change|变化|minus|减"):
        field, op, offsets = "approval_at_cutoff", "change", (0, 1)
    elif q.has(r"预测\s*pd|mean pd|预测违约") and q.has(r"坏账率|bad rate") and q.has("高多少|exceed|减去"):
        field, op, offsets = "error", "read", (0,)
    elif len(q.models) == 2 and q.has(r"feature\s*psi|特征\s*psi") and q.has(r"分数\s*psi|score psi"):
        field, op, offsets = "score_psi", "read", (0,)
    else:
        return None
    source = Query(q.q)
    source.models = q.models[:1]
    if previous:
        source.q = source.q.replace("triggered", "trigger")
    event = event_source(source, field)
    if not event:
        raise Unavailable("No unique alert")
    rule, lag, names = event
    item = q.get("alert", model=q.models[0], rule=rule, lag=lag)
    anchor = item[names[0]]
    if anchor is None:
        raise Unavailable("No event in range")
    return Window(q.models[-1], tuple(anchor+i for i in offsets), field, op)
