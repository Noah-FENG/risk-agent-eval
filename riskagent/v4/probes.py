"""Controlled diagnostic pairs; no benchmark labels or production tools used to compute answers."""
import csv
from statistics import mean
from ..tools import DATA

# 10 intents x 5 windows x 2 languages. Templates are public regression tests.
PROMPTS = [
    ("坏账率最高的那周，平均预测PD是多少？", "What was the mean PD in the week with the highest bad rate?"),
    ("坏账率第二高的是哪一周？", "Which week had the second highest bad rate?"),
    ("通过率最低那周的坏账率是多少？", "Give the bad rate for the week with the lowest approval rate."),
    ("分数 PSI 第三低的周号是多少？", "Which week had the third lowest score PSI?"),
    ("合并坏账率是多少？", "What was the pooled bad rate?"),
    ("坏账率的简单平均是多少？", "Give the simple average of weekly bad rates."),
    ("按样本数加权的平均预测违约率是多少？", "Give the loan-weighted mean PD."),
    ("坏账笔数合计多少？", "Give the total number of bad loans."),
    ("样本量最多那周的 Gini 是多少？", "What was Gini in the week with the largest sample size?"),
    ("Gini 第二高那周的通过率是多少？", "Give the approval rate in the week with the second highest Gini."),
]


def pairs():
    with (DATA / "monitoring_weekly.csv").open(encoding="utf8", newline="") as fh:
        table = list(csv.DictReader(fh))
    for k, (zh, en) in enumerate(PROMPTS):
        for j in range(5):
            a = 17*j + k % 5
            b = a + 7 + k % 3
            model, cn = ("lgbm", "LightGBM") if (k+j) % 2 else ("scorecard", "评分卡")
            rows = [r for r in table if r["model"] == model and a <= int(r["week_num"]) <= b]
            def at(key, rank, field, high=True):
                ordered = sorted(rows, key=lambda r: float(r[key]), reverse=high)
                x = ordered[rank-1]
                if sum(r[key] == x[key] for r in rows) != 1:
                    raise ValueError("Non-unique rank")
                return float(x[field])
            n = sum(int(r["n"]) for r in rows)
            bad = sum(int(r["n_bad"]) for r in rows)
            v, unit = [
                (at("bad_rate", 1, "mean_pd"), "ratio"),
                (at("bad_rate", 2, "week_num"), "week"),
                (at("approval_at_cutoff", 1, "bad_rate", False), "ratio"),
                (at("score_psi", 3, "week_num", False), "week"),
                (bad/n, "ratio"), (mean(float(r["bad_rate"]) for r in rows), "ratio"),
                (sum(float(r["mean_pd"])*int(r["n"]) for r in rows)/n, "ratio"),
                (bad, "count"), (at("n", 1, "gini"), "number"),
                (at("gini", 2, "approval_at_cutoff"), "ratio")
            ][k]
            for lang, text in [("zh", f"第{a}至{b}周内，{cn}{zh}"),
                               ("en", f"For {model} weeks {a} through {b}, {en}")]:
                refs = [f"weekly:{model}:{week}" for week in range(a, b + 1)]
                yield dict(id=f"P{k}{j}-{lang}", lang=lang, category="paired", question=text,
                           expected=dict(value=v, unit=unit, status="answer", tolerance=1e-8,
                                         tools=["weekly"], refs=refs, rubric="Full window evidence"))


def capture(client, path, guided=False):
    from .model import propose
    from time import perf_counter
    import json
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf8") as fh:
        for case in pairs():
            start = perf_counter()
            text, usage = propose(client, case["question"], guided=guided)
            record = dict(question=case["question"], model=client.model, raw=text, usage=usage,
                          seconds=round(perf_counter()-start, 3))
            print(json.dumps(record, ensure_ascii=False), file=fh, flush=True)
