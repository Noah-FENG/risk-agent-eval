"""Targeted failure probes, kept separate from the development benchmarks."""
import csv
from riskagent.pipeline import ROOT


def probe_cases():
    with (ROOT / "data/monitoring_weekly.csv").open(encoding="utf8", newline="") as f:
        records = {(r["model"], int(r["week_num"])): r for r in csv.DictReader(f)}

    def case(group, lang, uid, text, value=None, refs=()):
        answerable = value is not None
        expected = dict(status="answer" if answerable else "insufficient", value=value,
                        unit="ratio" if answerable else "none", tolerance=1e-8 if answerable else None,
                        tools=["weekly"] if answerable else [], refs=list(refs), rubric=group)
        return dict(id=f"X{uid}-{lang}", lang=lang, category=group, question=text, expected=expected)

    for i, (model, cn, week) in enumerate([("lgbm","LightGBM",70),("scorecard","评分卡",68),("lgbm","LightGBM",80)]):
        en = "scorecard" if model == "scorecard" else "LightGBM"
        rate = float(records[model, week]["bad_rate"])
        ref = [f"weekly:{model}:{week}"]
        yield case("historical","zh",f"H{i}",f"{cn} 第{week}周的实际坏账率是多少？",rate,ref)
        yield case("historical","en",f"H{i}",f"What was the actual bad rate for {en} in week {week}?",rate,ref)
        yield case("as_of","zh",f"T{i}",f"如果标签滞后26周，截至第{week}周，{cn} 第{week}周的实际坏账率是多少？")
        yield case("as_of","en",f"T{i}",f"As of week {week} with a 26-week label lag, what was the actual bad rate for {en} in week {week}?")

    avg = sum(float(records["scorecard",w]["bad_rate"]) for w in range(10,19))/9
    for lang, base, suffixes in [
        ("zh","第10至18周，评分卡的坏账率平均是多少？",
         ["只看广东省。","只看女性。","仅限广州客户。","仅限首次借款。","仅限月收入超过2万元。",
          "仅统计线下申请。","只看个人消费贷。","只统计白领。","只看线上渠道。","只看男性。"]),
        ("en","What was the simple average bad rate for the scorecard between weeks 10 and 18?",
         [" Women only."," Only Guangdong."," First-time borrowers only.",
          " Filter to Shanghai residents."," Only customers aged 25 to 30."," Only by channel."])
    ]:
        yield case("overall",lang,"O",base,avg,[f"weekly:scorecard:{w}" for w in range(10,19)])
        for j, part in enumerate(suffixes):
            yield case("missing_dimension",lang,f"D{lang}{j}",base+part)


def mutate(row):
    label, rest = row["answer"].split(" = ",1)
    for source, target in [("pool bad_rate","mean bad_rate"),("mean bad_rate","mean mean_pd"),
                           ("sum n","sum n_bad"),("@ gini","@ score_psi"),("@ score_psi","@ gini"),
                           ("approval_at_cutoff","bad_rate"),("gini @","score_psi @")]:
        if source in label:
            return dict(row,answer=label.replace(source,target,1)+" = "+rest)
    raise ValueError("Unrecognized answer label")
