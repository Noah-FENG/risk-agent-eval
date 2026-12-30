"""V4 public interface. Original package and archived experiments remain V3.6."""
import re
from time import perf_counter

from .. import ask as legacy
from ..preflight import inspect_question
from ..quant import PP, QUALITATIVE
from ..series import Unavailable
from .compiler import FILTER, compile_window, event_window, inputs
from .comparison import comparison
from .plan import compute
from .quality import consistent


def render(query, plan):
    value, unit, meta = compute(query, plan)
    if query.has(PP):
        if unit != "ratio" or (plan.op != "change" and plan.field != "error"):
            raise Unavailable("Expected a difference of rates")
        value, unit = query.calc("mul", value, 100), "pp"
    label = f"{plan.op} {plan.field}"
    if plan.sort:
        label = f"{plan.field} @ {plan.sort} {plan.op} #{plan.rank}"
    if unit == "pp":
        label = "Δ " + label
    result = query.answer(label, value, unit)
    if result is None:
        raise Unavailable("Missing value")
    return dict(result, plan=meta, trace=query.trace, route="window", mode="agent")


def decline(q, reason):
    answer = ("无法可靠确定唯一结果，请核对指标、时间范围和计算方式。" if q.zh
              else "No reliable single result. Check the measure, time window and operation.")
    return dict(status="insufficient", answer=answer, value=None, unit="none",
                refs=q.refs, trace=q.trace, reason=str(reason), route="review", mode="agent")


def unsafe_partial(q, row):
    """Do not send a confident scalar when an older handler lost an operand."""
    if row["status"] != "answer":
        return False
    if row.get("unit") == "week" and q.has(PP):
        return True
    if row["route"] == "policy" and q.has("how many|多少周|多少笔"):
        return True
    if row["route"] == "quant":
        # The old two-operand shortcut cannot bind derived operands or ranks.
        if q.has(r"absolute .*deviation|how many more|planned .*approval|计划通过率|"
                 r"share of all|previous week|two consecutive weeks|upper end|置信下限减|"
                 r"第[一二三四五六七八九十\d]+[高低]|second highest|third lowest"):
            return True
        if q.has("晚多少周|how many weeks beyond") and not any(
                e["tool"] == "calculate" for e in row["trace"]):
            return True
    if q.has(r"relative increase|增长率") and row.get("unit") != "ratio":
        return True
    if q.has(r"label[s]? after|两种滞后|不同滞后|固定分数线.*分别") and q.has("alert|告警"):
        return True
    return False


def ask(question, *, client=None, candidate=None, guided=False):
    """Offline by default. Explicit local model or replay candidate selects window operators."""
    if not isinstance(question, str) or not question.strip() or len(question) > 512:
        raise ValueError("Provide a 1-512 character question")
    start = perf_counter()
    q = inputs(question)
    guard = inspect_question(question)
    # A median of observed weekly aggregates is computable; loan-level medians aren't.
    weekly_median = q.has(r"median|中位数") and q.has(r"weekly|weeks |周") and not q.has(
        r"单笔|每笔|每位|per loan|individual|amount|金额|期限|客户|borrower|duration")
    if guard and guard.get("guard_reason") == "missing_statistic" and weekly_median:
        guard = inspect_question(re.sub("median|中位数", "mean", question, flags=re.I))
    if guard:
        return guard
    calls, usage = 0, {}
    try:
        if client is not None or candidate is not None:
            from .model import parse, propose
            if (len(q.models) != 1 or not q.weeks or q.has(QUALITATIVE) or q.delays
                    or FILTER.search(q.q) or q.has("分别|exclude|排除|剔除|respectively|alert|告警")):
                raise Unavailable("Model planner supports only single-model week windows")
            if candidate is None:
                calls = 1
                candidate, usage = propose(client, question, guided=guided)
            plan = parse(candidate, q)
        else:
            plan = event_window(q) or compile_window(q)
        if plan:
            row = render(q, plan)
        elif client is None and candidate is None and (result := comparison(q)):
            row = result
        elif weekly_median:
            raise Unavailable("Need weekly observations")
        else:
            row = legacy(q.q if q.has(r"lag\s+\d+") and q.zh else question)
            if unsafe_partial(q, row):
                raise Unavailable("Incomplete or ambiguous calculation")
        if row.get("unit") == "ratio" and row.get("value") is not None and q.has(
            r"小数|as a decimal|decimal (?:fraction|ratio)"
        ):
            label = row["answer"].split(" = ")[0]
            refs = ", ".join(row["refs"]) or "given inputs"
            row["answer"] = f"{label} = {row['value']:.9g} ({refs})"
        if consistent(row) is False:
            raise Unavailable("Inconsistent numeric display")
    except (ArithmeticError, ValueError) as exc:
        row = decline(q, exc)
    return dict(row, calls=calls, usage=usage, seconds=round(perf_counter()-start, 6))
