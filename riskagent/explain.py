"""Explain concepts from the evidence cards without replacing numerical queries."""

import re
import unicodedata

from .agent import observe

# A card supports a specific explanation. Missing evidence must never produce a claim.
ANSWERS = {
    "auc": (
        "不能单凭样本外 AUC 的升降判断模型排序能力的变化。客户构成也会影响 AUC，应在可比人群上重新评估排序。",
        "A change in out-of-time AUC can reflect a shift in the borrower mix. "
        "Compare rankings on comparable populations before drawing conclusions about model quality.",
    ),
    "calibration": (
        "已成熟的标签可能只反映冲击前的风险水平。如果之后的实际违约率已经变化，"
        "用旧分布再校准会把预测拉向过去的水平，反而可能加大偏差。",
        "Mature labels can describe the pre-shock risk distribution. "
        "Recalibrating toward that older level can worsen forecasts after the default rate changes.",
    ),
    "swap": (
        "换出组只有原评分卡批准，挑战者 LightGBM 不批准。换入组相反，只有 LightGBM 批准。",
        "Swap-outs were approved only by the incumbent scorecard and rejected by LightGBM. "
        "Swap-ins were approved only by the LightGBM challenger.",
    ),
}


def topic(text):
    """Return a supported concept or defer to the numeric and general handlers."""
    if re.search(
        r"多少|几笔|哪个周|第\s*\d+|how many|how much|\bweek\s*\d|percentage points?", text
    ):
        return None
    if re.search(r"换入|换出|swap[- ]?(in|out)s?\b", text):
        if re.search(r"坏账率|违约率|通过率|bad rate|default rate|approval rate", text):
            return None
        if re.search(
            r"定义|含义|指什么|指的是|谁|哪个模型|which model|what does|define|definition", text
        ):
            return "swap"
    if not re.search(
        r"能否|断言|是否|说明|解释|为什么|为何|why|explain|does|can|imply|prove", text
    ):
        return None
    if (
        "auc" in text
        and re.search(r"跨期|样本外|人群|oot\b|out.of.time|population|cohort", text)
        and re.search(
            r"提升|升高|高于|变强|改善|上升|下降|排序|higher|lower|improv|increase|rank", text
        )
    ):
        return "auc"
    if re.search(r"再校准|重新校准|recalibrat", text) and re.search(
        r"冲击前|历史标签|成熟标签|pre.shock|before the shock|mature labels", text
    ):
        return "calibration"
    return None


def solve(question, trace):
    text = unicodedata.normalize("NFKC", question).casefold()
    key = topic(text)
    if not key:
        return None

    ref = "doc:" + key
    observe({"tool": "search", "args": {"query": ref}}, trace)
    if not any(item["ref"] == ref for item in trace[-1]["items"]):
        return dict(
            status="insufficient",
            value=None,
            unit="none",
            refs=[],
            answer="缺少对应的项目说明。 / Supporting documentation unavailable.",
        )

    zh, en = ANSWERS[key]
    answer = zh if re.search("[一-龥]", text) else en
    return dict(status="answer", value=None, unit="none", refs=[ref], answer=answer)
