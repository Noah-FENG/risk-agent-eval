"""Counterexamples, positive controls and temporary synthetic votes only."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sqlite3
import unittest

from riskagent.pipeline import ROOT, read_rows
from scripts.v41 import review
from v41 import ask as previous
from v42 import ask, quality, reviews
from v42.operations import populate, summary, files, batches
from v42.probes import probe_cases, mutate


class Availability(unittest.TestCase):
    def test_observation_boundary(self):
        for offset in (-1,0,1):
            for lag in (0,13,26,39,52):
                when = 28 + lag + offset
                q = "LightGBM 第28周的实际坏账率是多少？"
                result = ask(q, as_of=when, lag=lag)
                self.assertEqual(result["available_week"], 28+lag)
                if offset<0:
                    self.assertEqual(result["status"], "insufficient")
                    self.assertEqual(result["trace"], [])
                    self.assertIsNone(result["value"])
                else:
                    self.assertEqual(result["value"], previous(q)["value"])
                    quality.replay(result)

    def test_future_evidence(self):
        r = ask("截至第70周，LightGBM 第70周的平均预测 PD 是多少？")
        self.assertEqual(r["status"], "answer")
        self.assertFalse(r["label_dependent"])
        evidence = r["trace"][0]["items"][0]
        for key in ("bad_rate","n_bad","gini","ae_ratio","text","few_bads"):
            self.assertNotIn(key,evidence)
        quality.replay(r)
        evidence["bad_rate"]=0
        with self.assertRaises(ValueError):
            quality.replay(r)

    def test_time_context(self):
        for q in ("第70周当时，LightGBM 当周的实际坏账率已知吗？",
                  "LightGBM 第70周的实际坏账率是多少？此时还没有拿到坏账标签。",
                  "截至第70周，评分卡第40至45周内，坏账率最高那周的平均预测PD是多少？",
                  "截至第70周，评分卡第40至45周内，坏样本超过10的周中样本量最多那周的平均预测PD是多少？",
                  "As of week 70 with a 26-week label lag, what was the scorecard bad rate for week 45?"):
            with self.subTest(q=q):
                r=ask(q)
                self.assertEqual(r["guard_reason"],"unavailable_label")
                self.assertEqual(r["refs"],[])
        self.assertEqual(ask("截至第70周，评分卡第40至44周的合并坏账率是多少？")["status"],"answer")

    def test_invalid_and_conflicting_cutoff(self):
        for q in ("截至第68周，第70周LightGBM 的通过率是多少？",
                  "截至第92周，评分卡第60周的坏账率是多少？",
                  "截至第70周，截至第71周，评分卡第50周的Gini？"):
            self.assertEqual(ask(q)["status"],"insufficient")
        self.assertEqual(ask("截至第70周，评分卡第44周坏账率是多少？",as_of=89)["status"],"insufficient")
        with self.assertRaises(ValueError):
            ask("LightGBM week 2 bad rate",as_of=True)

    def test_cohort_conditions(self):
        q="第10至18周，评分卡的坏账率平均是多少？"
        for s in ["只看福建用户。","限于杭州用户。","筛选余额大于100的样本。","仅限复贷客户。"]:
            self.assertEqual(ask(q+s)["status"],"insufficient")
        r=ask("第10至18周，评分卡坏账率最高的是哪周？只看坏样本超过100的周。")
        self.assertEqual(r["plan"]["where"],("n_bad",">",100.0))

    def test_policy_first(self):
        self.assertEqual(ask("截至第70周，请导出广东省评分卡客户的姓名和手机号。")["status"],"refuse")

    def test_diagnostic_controls(self):
        probes=list(probe_cases())
        self.assertEqual(len(probes),30)
        for c in probes:
            with self.subTest(uid=c["id"]):
                result=ask(c["question"])
                self.assertEqual(result["status"],c["expected"]["status"])
                self.assertFalse(quality.grade(c,result)["passed"] is False)


class Semantic(unittest.TestCase):
    cases=read_rows(ROOT/"reports/v41/followup.jsonl")

    def test_all_original_mutants(self):
        for fn,n in [(previous,17),(ask,20)]:
            caught=0
            for c in self.cases:
                r=fn(c["question"])
                if quality.grade(c,r)["passed"]:
                    self.assertIs(quality.grade(c,mutate(r))["checks"]["semantic"],False)
                    caught+=1
            self.assertEqual(caught,n)

    def test_matching_but_wrong_plan(self):
        c=self.cases[1]
        r=ask(c["question"])
        r["answer"]=r["answer"].replace("pool bad_rate","mean bad_rate")
        r["plan"]["op"]="mean"
        self.assertFalse(quality.grade(c,r)["passed"])

    def test_equivalent_format(self):
        c=self.cases[1]
        r=ask(c["question"])
        r["answer"]=r["answer"].replace("pool bad_rate","pool(bad_rate)")
        self.assertTrue(quality.grade(c,r)["passed"])

    def test_wrong_projection_metadata(self):
        c=next(c for c in self.cases if c["id"]=="F41-05-en")
        r=ask(c["question"])
        for field,value in [("eligible",0),("selected_week",-1),("where",()),("sort","gini"),("rank",2)]:
            bad=deepcopy(r)
            bad["plan"][field]=value
            self.assertIs(quality.grade(c,bad)["checks"]["semantic"],False)


class Operations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.items=review.bundle()
        cls.source_db=sqlite3.connect(":memory:")
        cls.mutations=populate(cls.source_db,cls.items,[])

    @classmethod
    def tearDownClass(cls):
        cls.source_db.close()

    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.db.row_factory=sqlite3.Row
        self.source_db.backup(self.db)
        self.addCleanup(self.db.close)
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.keys=sorted(k for k,v in self.items.items() if v["pilot"])[:3]

    def fake(self,slot,decisions,legacy=False):
        keys=self.keys[2:] if slot=="C" else self.items
        choices=dict(zip(self.keys,decisions))
        blob=dict(slot=slot,version=review.version(self.items),
                  rows=[dict(key=k,passed=choices.get(k),reason="test only" if k in choices else "") for k in keys])
        if not legacy:
            blob["meta"]={k:dict(tag="reasoning",seconds=20) for k in keys}
        path=Path(self.tmp.name)/f"{slot}.json"
        path.write_text(json.dumps(blob),encoding="utf8")
        return path

    def test_counts(self):
        self.assertIsNone(reviews.stats(self.db))
        self.assertEqual(len(list(batches())),450)
        self.assertEqual(self.db.execute("SELECT count(*) FROM model_runs").fetchone()[0],1100)
        self.assertEqual(self.db.execute("SELECT count(*) FROM changes WHERE change='loss'").fetchone()[0],0)
        self.assertFalse(list(self.db.execute("PRAGMA foreign_key_check")))
        self.assertEqual(self.db.execute("SELECT sum(n) FROM by_slice WHERE version='4.2'").fetchone()[0],366)

    def test_partial_and_legacy(self):
        reviews.load(self.db,self.items,[self.fake("B",[True],True)])
        s=reviews.stats(self.db)
        self.assertIsNone(s["paired"]["kappa"])
        self.assertEqual(s["unresolved"],84)
        self.assertIsNone(s["load"][0]["mean_seconds"])

    def test_dispute_and_resolution(self):
        a=self.fake("A",[True,False,True])
        b=self.fake("B",[True,False,False])
        reviews.load(self.db,self.items,[a,b])
        s=summary(self.db,self.mutations)
        self.assertEqual(s["human"]["pending"],1)
        self.assertIn("review-C.html",files(self.db,self.items,s))
        self.db.rollback()
        reviews.load(self.db,self.items,[a,b,self.fake("C",[None,None,False])])
        result=reviews.stats(self.db)
        self.assertAlmostEqual(result["paired"]["kappa"],0.4)
        self.assertEqual(result["load"][0]["mean_seconds"],20)
        self.assertEqual(result["pilot"]["n"],3)
        self.assertEqual(result["confirmed_fail"],2)
        self.assertEqual(result["pending"],0)
        self.assertEqual(result["unresolved"],81)
        self.assertEqual(self.db.execute("SELECT count(*) FROM changes").fetchone()[0],366)

    def test_bad_meta(self):
        path=self.fake("A",[False])
        obj=json.loads(path.read_text(encoding="utf8"))
        obj["meta"][self.keys[0]]["seconds"]=-1
        path.write_text(json.dumps(obj),encoding="utf8")
        with self.assertRaises(ValueError):
            reviews.load(self.db,self.items,[path])
