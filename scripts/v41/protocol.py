"""Recorded editorial decisions made before forecasting. No question is dropped."""
import hashlib
import json
from .design import OUT, SPEC, task
from .reference import GROUPS, oracle

# Correct missing model, metric, direction or scope. Keep other wording as generated.
FIXES = {
    1: ("model", "请计算评分卡从第14周到第19周的累计观察到的坏样本率，将所有贷款视为一个整体。",
        "Please calculate the cumulative observed bad rate for the scorecard from Week 14 to Week 19, treating all loans as one group."),
    6: ("model_metric", "在第58周到第61周之间，LightGBM 哪个周的分数 PSI 最高？",
        "Which week between weeks 58 and 61 has the highest score PSI for LightGBM?"),
    9: ("model_filter", "在第20到第26周中，LightGBM 至少有110个坏样本的周里，Gini值最高的是哪一周？",
        "Which week between weeks 20 and 26 has the highest Gini value for LightGBM, among weeks with at least 110 bad loans?"),
    10: ("filter_metric", "在第64到第70周中，评分卡坏样本数少于90的周里，分数PSI最低的周是哪一周？",
         "Which week between weeks 64 and 70 had the lowest score PSI for the scorecard among weeks with fewer than 90 bad loans?"),
    12: ("metric", "请提供使用LightGBM模型，在第32到第39周内，实际坏样本率第三高的那一周的平均违约概率（PD）。", None),
    13: ("extra_output", "在第4周到第10周的评分卡中，批准率最高的那周的Gini值是多少？",
         "In the scorecard from Week 4 to Week 10, what was the Gini value for the week with the highest approval rate?"),
    14: ("model_projection", "在第79周到第86周中，LightGBM 分数 PSI 最高那周的样本量是多少？",
         "What was the sample size in the week with the highest score PSI for LightGBM between weeks 79 and 86?"),
    15: ("model", None, "For the scorecard, during weeks 48 through 54, please provide the bad rate for the week with the lowest average PD."),
    16: ("model_filter", "请提供LightGBM在第72周到第78周内，坏样本数量严格超过200个的各周的总样本量。",
         "Please provide the total sample size for LightGBM for weeks 72 through 78 that have strictly more than 200 bad loans."),
    17: ("extra_output", "请计算评分卡第81周至第89周排除样本量最大的那一周后的合并坏样本率。", None),
    18: ("scope", "在第12周到第18周之间，LightGBM模型中每周平均PD最高值与最低值之间的绝对差距是多少个百分点？",
         "What is the absolute gap, in percentage points, between the highest and lowest weekly average PD for LightGBM from week 12 to week 18?"),
    19: ("model", "在第35周到第41周中，评分卡实际坏样本率超过平均PD的周数有多少？",
         "How many weeks between weeks 35 and 41 had the actual bad rate exceed the mean PD for the scorecard?"),
    20: ("model", "在第49周到第55周之间，LightGBM 的 A/E 比率最接近1的周是哪一周？",
         "Which week between weeks 49 and 55 had the LightGBM A/E ratio closest to 1?"),
    21: ("model", "在评分卡第68周到第74周期间，第72周的坏样本占总坏样本的比例是多少？用小数表示。",
         "For the scorecard, what is the proportion of bad loans from week 72 out of all bad loans during weeks 68 through 74? (Express as a decimal)"),
    22: ("model", "在第75周到第81周之间，使用相邻两周的数据，找出LightGBM审批率增长最大的那一周，返回较晚的那周。",
         "For LightGBM between weeks 75 and 81, identify the week with the largest increase in approval rate using only adjacent pairs, and return the later week."),
    23: ("model", None, "Please calculate the equal-weight mean of weekly Gini values for the scorecard from Week 22 to Week 29, excluding the highest and lowest Gini weeks."),
    24: ("model_direction", "请计算LightGBM在第62到第69周的按样本量加权平均坏样本率与未加权平均坏样本率之间的差异，以百分点表示，加权平均坏样本率减去未加权平均坏样本率。",
         "Please calculate the difference in percentage points for LightGBM in weeks 62 through 69, taking the pooled bad rate minus the unweighted mean of weekly bad rates."),
}


def cases():
    drafts = [json.loads(line) for line in (OUT / "drafts.jsonl").read_text(encoding="utf8").splitlines()]
    for i, (draft, spec, expected) in enumerate(zip(drafts, SPEC, oracle(), strict=True), 1):
        if draft["id"] != i or draft["task"] != task(spec):
            raise ValueError("Draft does not match specification")
        wording = json.loads(draft["raw"])
        reason, zh, en = FIXES.get(i, (None, None, None))
        for lang, edit in (("zh", zh), ("en", en)):
            yield dict(id=f"C{i:02}-{lang}", question=edit or wording[lang], lang=lang,
                       category=GROUPS[(i-1)//8], edit=reason if edit else None, expected=expected)


def lines(rows):
    return "".join(json.dumps(x, ensure_ascii=False, allow_nan=False) + "\n" for x in rows)


def artifacts():
    labels = list(cases())
    return {"questions.jsonl": lines(dict(id=x["id"], question=x["question"]) for x in labels),
            "labels.jsonl": lines(labels)}


def protocol():
    from riskagent.v4.challenge import frozen
    contents = artifacts()
    contents["drafts.jsonl"] = (OUT / "drafts.jsonl").read_text(encoding="utf8")
    return dict(snapshot=frozen(), primary="strict with full window evidence",
                secondary="numeric value and unit", human=None,
                hashes={name: hashlib.sha256(body.encode()).hexdigest() for name, body in contents.items()})


def verify():
    if protocol() != json.loads((OUT / "protocol.json").read_text(encoding="utf8")):
        raise ValueError("Protocol changed")
    for name, text in artifacts().items():
        if (OUT / name).read_text(encoding="utf8") != text:
            raise ValueError(f"Question or reference changed in {name}")
