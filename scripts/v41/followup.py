"""Follow-up diagnostics. SQL is fixed by the evaluator, never supplied by users."""
import csv
import hashlib
import sqlite3
from .design import ROOT
from .reference import GROUPS

LOCK = "94f11d621679d8a7553c650c93fd2361661e2d005ffdc9dc36b660d54922aa5c"


def frozen():
    body = (ROOT / "v41/__init__.py").read_text(encoding="utf8")
    if hashlib.sha256(body.encode()).hexdigest() != LOCK:
        raise ValueError("V4.1 changed after follow-up design")


# Four tasks per group. Wording and SQL are specified together before execution.
TEST = [
    ("lgbm", 8, 13, "ratio", "SELECT sum(n_bad)*1.0/sum(n) FROM w",
     "LightGBM 第8至13周的贷款合到一起，坏账率是多少？",
     "For LightGBM, what was the pooled bad rate between weeks 8 and 13?"),
    ("scorecard", 44, 49, "week", "SELECT week_num FROM w ORDER BY gini DESC LIMIT 1",
     "评分卡在第44到第49周里，Gini 最好的是哪个周？",
     "Between weeks 44 and 49, which week had the highest scorecard Gini?"),
    ("scorecard", 13, 18, "ratio", "SELECT avg(bad_rate) FROM w",
     "评分卡第13周到第18周的每周坏样本率，做未加权平均会得到多少？",
     "What is the arithmetic mean of the scorecard's weekly default rates from week 13 to week 18?"),
    ("lgbm", 78, 84, "count", "SELECT sum(n) FROM w",
     "LightGBM 从第78周到第84周的总样本量有多少？",
     "How many observations were there in total for LightGBM across weeks 78 through 84?"),
    ("lgbm", 51, 57, "week", "SELECT week_num FROM w WHERE n_bad>=160 ORDER BY score_psi LIMIT 1",
     "第51到第57周看 LightGBM，只留至少有160个坏样本的周，分数PSI最低的是哪个周？",
     "Between weeks 51 and 57, which week had the lowest score PSI for LightGBM among weeks with at least 160 bad loans?"),
    ("scorecard", 39, 47, "ratio", "SELECT approval_at_cutoff FROM w ORDER BY n DESC LIMIT 1 OFFSET 1",
     "评分卡第39至47周里，样本量第二大的那周批准率是多少？",
     "What was the approval rate for the week with the second largest sample size for the scorecard between weeks 39 and 47?"),
    ("lgbm", 8, 15, "number", "SELECT gini FROM w ORDER BY bad_rate LIMIT 1",
     "LightGBM 第8到第15周，实际坏账率最低那一周的 Gini 是多少？",
     "For LightGBM from week 8 to week 15, report Gini for the week with the lowest observed bad rate."),
    ("scorecard", 74, 80, "count", "SELECT sum(n) FROM w WHERE n_bad>200",
     "第74至80周里，评分卡在坏样本数量超过200的那些周的总样本量是多少？",
     "For the scorecard, sum the sample sizes for weeks with more than 200 bad loans between weeks 74 and 80."),
    ("scorecard", 24, 32, "ratio", "SELECT avg(bad_rate) FROM w WHERE n < (SELECT max(n) FROM w)",
     "评分卡第24到32周先排除样本量最大的周，再算每周坏账率的简单平均，结果是多少？",
     "For the scorecard between weeks 24 and 32, what is the simple average of weekly bad rates after omitting the week with the largest sample size?"),
    ("lgbm", 41, 50, "week", "SELECT count(*) FROM w WHERE approval_at_cutoff>0.91",
     "第41至50周，LightGBM 固定门槛下的通过率超过91%的有多少周？",
     "Between weeks 41 and 50, how many weeks had a LightGBM approval rate above 91%?"),
    ("scorecard", 60, 66, "week", "SELECT week_num FROM w ORDER BY abs(ae_ratio-1) LIMIT 1",
     "第60周到第66周，评分卡的 A/E 最接近 1 的是哪个周？",
     "Which week had the scorecard A/E closest to one between weeks 60 and 66?"),
    ("lgbm", 18, 25, "pp", "SELECT 100*(max(approval_at_cutoff)-min(approval_at_cutoff)) FROM w",
     "第18到25周，LightGBM 批准率最高和最低相差多少个百分点？",
     "What was the spread in LightGBM approval rates between weeks 18 and 25, in percentage points?"),
]


def cases():
    frozen()
    db = sqlite3.connect(":memory:")
    try:
        with (ROOT / "data/monitoring_weekly.csv").open(encoding="utf8", newline="") as f:
            table = csv.reader(f)
            header = next(table)
            cols = [f"{k} " + ("TEXT" if k in ("model", "few_bads") else "REAL") for k in header]
            db.execute("CREATE TABLE weekly (" + ",".join(cols) + ")")
            db.executemany("INSERT INTO weekly VALUES (" + ",".join("?" for _ in cols) + ")", table)
        for i, (model, start, end, unit, sql, zh, en) in enumerate(TEST, 1):
            prefix = "WITH w AS (SELECT * FROM weekly WHERE model=? AND week_num BETWEEN ? AND ?) "
            value, = db.execute(prefix+sql, (model, start, end)).fetchone()
            integer = unit in ("week", "count")
            refs = [f"weekly:{model}:{w}" for w in range(start, end + 1)]
            expected = dict(value=int(value) if integer else round(value, 12), unit=unit, status="answer",
                            tolerance=0 if integer else 1e-7, tools=["weekly"], refs=refs, rubric=sql)
            for lang, question in (("zh", zh), ("en", en)):
                yield dict(id=f"F41-{i:02}-{lang}", lang=lang, category=GROUPS[(i-1)//4],
                           question=question, expected=expected)
    finally:
        db.close()
