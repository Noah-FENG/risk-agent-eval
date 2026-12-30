"""V4.2 defaults to retrospective aggregate reporting unless a cutoff is given."""
import re
from riskagent.preflight import inspect_question
from riskagent.v4.compiler import inputs, FILTER
from v41 import ask as previous
from .scope import availability, dimension_gap, reason


def ask(question, *, as_of=None, lag=None):
    if not isinstance(question, str) or not question.strip() or len(question) > 512:
        raise ValueError("Expected a 1-512 character question")
    for arg in (as_of, lag):
        if arg is not None and type(arg) is not int:
            raise ValueError("Use integer weeks")
    if lag is not None and as_of is None and not re.search("截至|截止|as of|as at", question, re.I):
        raise ValueError("Specify the observation cutoff for this lag")
    guard = inspect_question(question)
    if guard and guard["status"] == "refuse":
        return guard
    q = inputs(question)
    if dimension_gap(q):
        if guard and guard["status"] == "insufficient":
            return guard
        from riskagent.quant import QUALITATIVE
        if q.has(QUALITATIVE):
            existing = previous(question)
            if existing["status"] == "insufficient" and existing.get("route") == "policy":
                return existing
        return reason(q, "missing_dimension", "周报只有模型和周级汇总，无法按所要求的人群筛选。未用整体数据替代。",
                      "Only aggregate model-week data are available. The requested cohort cannot be isolated.")
    if guard and guard["status"] == "insufficient" and guard.get("guard_reason") != "missing_statistic":
        return guard
    timed = availability(q, as_of, lag)
    if timed is not None:
        return timed
    text = re.sub(r"合到一起|合在一块", "合并", question)
    text = re.sub(r"((?:[Gg]ini|GINI|基尼)(?:\s*值)?\s*)最好", r"\1最高", text)
    text = re.sub(r"\bhow many observations were there in total\b", "total sample size", text, flags=re.I)
    if q.has(r"排(?:名)?第|倒数第") and q.has(r"哪周|哪一周|第几周"):
        return reason(q, "ambiguous_rank", "请明确按哪个指标取第几高或第几低。", "Specify rank and order.")
    row = previous(text)
    if row["status"] != "answer" or row.get("value") is None:
        return row
    plan = row.get("plan") or {}
    if (FILTER.search(q.q) and not (plan.get("where") or plan.get("condition"))
            and q.has(r"筛选|只看|仅保留|只保留|只统计|among weeks|filter to|限定")):
        return reason(q, "unbound_filter", "未能完整执行筛选条件，无法返回结果。",
                      "The requested filter could not be applied.")
    if q.has(r"哪一?周|第几周|which week\b") and row.get("unit") != "week" and not q.has(
            r"那一?周|该周|that week|当周|相差|差多少|多少个|多少笔|how much|how many"):
        return reason(q, "wrong_projection", "问题要求返回周号，未能确认唯一周号。", "Unable to identify a unique week.")
    return row
