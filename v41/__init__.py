"""V4.1: conservative normalization and checks for weekly reporting questions."""
import re

from riskagent.preflight import inspect_question
from riskagent.planner import SPAN, ALERT
from riskagent.quant import QUALITATIVE
from riskagent.v4 import ask as previous, decline
from riskagent.v4.compiler import inputs, FILTER
from riskagent.v4.quality import consistent

# Each rewrite is scoped to a single model and one inclusive range.
BETWEEN = re.compile(r"\bbetween\s+weeks?\s+(\d+)\s+and\s+(?:week\s+)?(\d+)\b")
REWRITES = (
    (BETWEEN, r"weeks \1 through \2"),
    (r"哪个周", "哪一周"),
    (r"未加权|不加权", "等权"),
    (r"固定阈值下", "固定门槛下"),
    (r"批准率", "审批率"),
    (r"总样本量", "样本量合计"),
    (r"\b(?:average |mean )?probability of default(?:\s*\(pd\))?", "mean pd"),
    (r"cumulative observed bad rate", "pooled bad rate"),
    (r"至少(?:有)?\s*(\d+)\s*[个笔]坏样本", r"坏样本>=\1"),
    (r"坏样本(?:数量|数|笔数)?(?:严格)?(超过|少于|大于|不足|不低于|不高于)", r"坏样本\1"),
    (r"坏样本少于", "坏样本不足"),
    (r"坏样本大于", "坏样本超过"),
    (r"(?:strictly )?more than (\d+) bad loans", r"bad loans above \1"),
)
UNSUPPORTED = (
    r"排除[^。，,?]*最[大小高低]|(?:exclud\w*|omit\w*)[^.?,]*(?:highest|lowest|largest|smallest)|"
    r"(?:增长|上升|增幅|环比).*最[大小高低]|(?:largest|greatest|biggest) (?:increase|decline)|"
    r"closest to|最接近|相邻两周|adjacent pairs|"
    r"占(?:总|所有|全部).*比例|(?:proportion|share).*out of all|"
    r"加权.*(?:未加权|非加权|等权)|(?:pooled|weighted).*unweighted.*(?:minus|difference)|"
    r"最高.*最低.*绝对差|最高.*最低.*差距"
)


def review(q, reason):
    return dict(decline(q, reason), calls=0, usage={})


def ask(question):
    if not isinstance(question, str) or not question.strip() or len(question) > 512:
        raise ValueError("Provide a 1-512 character question")
    q = inputs(question)
    if (len(q.models) != 1 or q.delays or q.has(QUALITATIVE + "|" + ALERT)
            or not (SPAN.search(q.q) or BETWEEN.search(q.q)) or inspect_question(question)):
        return previous(question)
    if q.has(UNSUPPORTED):
        return review(q, "Operation outside single-window planner")
    normalized = q.q
    for pattern, replacement in REWRITES:
        normalized = re.sub(pattern, replacement, normalized)
    match = SPAN.search(normalized)
    start, end = map(int, match.groups())
    if start > end or end > 91 or SPAN.search(normalized, match.end()):
        return review(q, "Invalid or multiple windows")
    if normalized == q.q:
        return previous(question)
    result = previous(normalized)
    if result["status"] == "answer":
        plan = result.get("plan") or {}
        if not consistent(result):
            return review(q, "Inconsistent display")
        if FILTER.search(normalized) and not plan.get("where"):
            return review(q, "Filter not bound")
        # Range aggregation and selection must include all source weeks.
        if BETWEEN.search(q.q) and not q.has(r"from .* to .*change|relative change"):
            required = {f"weekly:{q.models[0]}:{w}" for w in range(start, end + 1)}
            if not required.issubset(result["refs"]):
                return review(q, "Missing weeks in range")
    return dict(result, normalized=normalized)
