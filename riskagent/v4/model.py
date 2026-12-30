"""Local model plans for one time window. The LLM selects operators, never values."""
import json
from ..planner import weeks_for
from ..series import Unavailable
from .plan import Window

FIELDS = ["bad_rate", "mean_pd", "n_bad", "n", "gini", "score_psi",
          "approval_at_cutoff", "approval_shift", "ae_ratio", "week_num", "z"]
SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "op": {"type": "string", "enum": ["high", "low", "mean", "pool", "sum", "median", "skip"]},
        "sort": {"type": "string", "enum": ["none"] + FIELDS[:-2] + ["z"]},
        "rank": {"type": "integer", "enum": list(range(1, 11))},
        "field": {"type": "string", "enum": FIELDS},
    },
    "required": ["op", "sort", "rank", "field"],
}
INSTRUCTIONS = """Map one weekly question to JSON. No numbers from the dataset.
high/low: sort by the selection metric, rank=1 unless second (2), third (3), etc.
field is the FINAL output (week_num for which week), NOT necessarily the sort key.
mean = equal weighted average; pool = pooled rate or loan-weighted mean; sum = counts.
For aggregates set sort=none and rank=1. Unsupported or ambiguous -> skip.
实际坏账率=bad_rate; 平均预测PD=mean_pd; 样本量=n; 坏账笔数=n_bad; 通过率=approval_at_cutoff.
Example: Gini in the week with highest default rate -> {"op":"high","sort":"bad_rate","rank":1,"field":"gini"}.
Example: 合并坏账率 -> {"op":"pool","sort":"none","rank":1,"field":"bad_rate"}."""


def parse(text, query):
    def unique(pairs):
        if len(pairs) != len(dict(pairs)):
            raise ValueError("Duplicate keys")
        return dict(pairs)

    if not isinstance(text, str) or len(text) > 1024:
        raise Unavailable("Invalid plan text")
    raw = json.loads(text, object_pairs_hook=unique)
    if type(raw) is not dict or set(raw) != set(SCHEMA["required"]):
        raise Unavailable("Invalid plan keys")
    for key, spec in SCHEMA["properties"].items():
        if type(raw[key]) is not type(spec["enum"][0]) or raw[key] not in spec["enum"]:
            raise Unavailable("Invalid plan option")
    if len(query.models) != 1 or query.delays:
        raise Unavailable("Single model/window required")
    plan = Window(query.models[0], weeks_for(query, True), raw["field"], raw["op"],
                  "" if raw["sort"] == "none" else raw["sort"], raw["rank"])
    plan.validate()
    return plan


GUIDE = """
Choose the operator before choosing any fields. Only counts can be summed.
Allowed operators by meaning:
找极值、排序、按条件选周 -> high (最大) or low (最小), even if asked for a different metric.
Which week / 哪一周 / 周号 -> field=week_num. PSI means score_psi.
Only combine counts with sum. For combined rates use pool. For equal weights use mean.
Return exactly one JSON object matching these examples:
Q: Which week had the lowest PD?
{"op":"low","sort":"mean_pd","rank":1,"field":"week_num"}
Q: Gini 第三高那周的样本量?
{"op":"high","sort":"gini","rank":3,"field":"n"}
Q: mean approval rate across weeks
{"op":"mean","sort":"none","rank":1,"field":"approval_at_cutoff"}
Q: weighted PD
{"op":"pool","sort":"none","rank":1,"field":"mean_pd"}
Q: 累计总样本数?
{"op":"sum","sort":"none","rank":1,"field":"n"}"""


def propose(client, question, guided=False):
    if not client.local:
        raise ValueError("V4 requires a local planner")
    prompt = INSTRUCTIONS + (GUIDE if guided else "")
    return client.send([{"role": "system", "content": prompt},
                        {"role": "user", "content": question}], schema=SCHEMA)
