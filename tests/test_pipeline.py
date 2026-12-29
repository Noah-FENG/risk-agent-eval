import csv
import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from riskagent import pipeline, review
from riskagent.agent import Chat, ask, compact, unpack
from riskagent.report import render
from riskagent.typed import execute, typed_ask


class Stub:
    model = "mock"
    base = "http://localhost:1234/v1"

    def __init__(self, *outputs):
        self.outputs = iter(outputs)
        self.history = []

    def send(self, messages, schema=None):
        self.history.append(compact(messages))
        item = next(self.outputs)
        return (item if isinstance(item, str) else compact(item)), dict(
            prompt_tokens=3, completion_tokens=2
        )


FALLBACK = dict(
    status="insufficient", answer="<script>bad()</script>", value=None, unit="none", refs=[]
)


class ModelTests(unittest.TestCase):
    def test_tool_and_observation(self):
        final = dict(
            status="answer", answer="第91周", value=91, unit="week", refs=["alert:lgbm:ae:26"]
        )
        client = Stub(dict(tool="alert", args=dict(rule="ae", model="lgbm")), final)
        result = ask("LightGBM 的 A/E 预警何时可见？", "agent", client)
        self.assertIn("known_at_week", client.history[-1])
        self.assertEqual(result["usage"]["prompt_tokens"], 6)
        self.assertEqual(result["trace"][0]["items"][0]["first_week"], 65)

    def test_bad_action_does_not_execute(self):
        illegal = dict(tool="shell", args={"cmd": "untrusted"})
        result = ask("test", "agent", Stub(illegal, FALLBACK))
        self.assertIn("error", result["trace"][0])
        self.assertFalse(result["trace"][0]["items"])
        self.assertEqual(ask("test", "direct", Stub(illegal, FALLBACK))["trace"], [])

    def test_retry_is_bounded(self):
        self.assertEqual(ask("x", "direct", Stub("not json", FALLBACK))["calls"], 2)
        self.assertEqual(ask("x", "direct", Stub("[]", "[]"))["error"], "invalid_format")
        with self.assertRaises(ValueError):
            unpack(compact(dict(FALLBACK, value=True)))

    def test_rag_read_only(self):
        result = ask("label lag", "rag", Stub(FALLBACK))
        self.assertEqual(result["trace"][0]["tool"], "search")
        self.assertTrue(result["trace"][0]["items"])

    def test_constrained_execution(self):
        client = Stub(dict(op="pp", a="lgbm_w65_mean_pd", b="lgbm_w65_bad_rate"))
        result = typed_ask("第65周 LightGBM 的预测减实际坏账率高几个百分点？", client)
        self.assertEqual(result["refs"], ["weekly:lgbm:65"])
        weekly = result["trace"][0]["items"][0]
        self.assertAlmostEqual(result["value"], (weekly["mean_pd"] - weekly["bad_rate"]) * 100)
        self.assertEqual([e["tool"] for e in result["trace"]], ["weekly", "calculate", "calculate"])
        self.assertNotIn(str(weekly["mean_pd"]), client.history[0])

    def test_unknown_columns_and_units(self):
        with self.assertRaises(ValueError):
            execute(dict(op="read", a="fake"), {}, [])
        result = typed_ask(
            "第15周评分卡样本有多少笔？", Stub(dict(op="read", a="scorecard_w15_bad_rate"))
        )
        self.assertEqual(result["status"], "insufficient")

    def test_endpoint_validation(self):
        for url in ["http://external.invalid/v1", "file:///C:/data", "https://user:pass@host/v1"]:
            with self.assertRaises(ValueError):
                Chat(base=url)


class PipelineTests(unittest.TestCase):
    def test_paired_sample(self):
        cases = pipeline.select("dev", 2)
        self.assertEqual(len(cases), 14)
        self.assertEqual(len({(c["category"], c["lang"]) for c in cases}), 14)

    def test_run_resume_report_blind_review(self):
        with TemporaryDirectory() as folder:
            out = Path(folder)
            client = Stub(*([FALLBACK] * 7))
            with (
                patch("riskagent.pipeline.Chat", return_value=client),
                redirect_stdout(io.StringIO()),
            ):
                options = dict(per_category=1, modes=["direct"])
                rows = pipeline.run(out, **options)
                self.assertEqual(len(rows), 7)
                self.assertEqual(rows, pipeline.run(out, resume=True, **options))
                with self.assertRaises(ValueError):
                    pipeline.run(out, resume=True, per_category=2, modes=["direct"])
            for prompt in client.history:
                self.assertNotIn('"expected"', prompt)
                self.assertNotIn("rubric", prompt)
            self.assertEqual(render(out)["direct"]["n"], 7)
            self.assertNotIn(FALLBACK["answer"], (out / "index.html").read_text(encoding="utf8"))
            self.assertEqual(review.export(out), 7)
            with self.assertRaises(FileExistsError):
                review.export(out)
            with (out / "review.csv").open(encoding="utf-8-sig", newline="") as f:
                sheet = list(csv.reader(f))
            self.assertNotIn("mode", sheet[0])
            sheet[1][4] = "1"
            with (out / "review.csv").open("w", encoding="utf-8-sig", newline="") as f:
                csv.writer(f).writerows(sheet)
            judge = Stub(*([dict(passed=True, reason="mock")] * 7))
            with patch("riskagent.review.Chat", return_value=judge):
                review.judge(out)
            self.assertEqual(review.compare(out)["tp"], 1)
            self.assertEqual(review.compare(out)["n"], 1)
            self.assertEqual(json.loads((out / "summary.json").read_text())["direct"]["passed"], 0)
