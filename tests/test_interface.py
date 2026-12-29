"""Public entry points and the boundary between explanations and calculations."""

import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest.mock import patch

from riskagent import ask
from riskagent.__main__ import main


def cli(*args):
    output = StringIO()
    with redirect_stdout(output):
        main(args)
    return json.loads(output.getvalue())


class InterfaceTests(unittest.TestCase):
    @patch("riskagent.release.Chat")
    def test_default_is_offline(self, chat):
        question = "What is the answer?"
        for answer in (ask(question), cli("ask", question), cli("ask", question, "--offline")):
            self.assertEqual(answer["route"], "offline")
            self.assertEqual(answer["status"], "insufficient")
        chat.assert_not_called()

    @patch("riskagent.release.Chat")
    @patch("riskagent.release.typed_ask", return_value={"route": "typed"})
    def test_model_only_for_unmatched_questions(self, model, chat):
        local = cli("ask", "在200笔贷款里有7笔违约，坏账率为多少？", "--online")
        self.assertAlmostEqual(local["value"], 0.035)
        chat.assert_not_called()
        question = "What is the answer?"
        self.assertEqual(cli("ask", question, "--online")["route"], "fallback")
        model.assert_called_once_with(question, chat.return_value)

    def test_conflicting_flags(self):
        for flags in [
            ("--offline", "--online"),
            ("--offline", "--typed"),
            ("--typed", "--mode", "rag"),
        ]:
            with (
                self.subTest(flags=flags),
                redirect_stderr(StringIO()),
                self.assertRaises(SystemExit),
            ):
                main(["ask", "test", *flags])

    def test_concepts_cite_the_right_card(self):
        for question, ref, phrase in [
            ("换出组由谁批准？", "doc:swap", "原评分卡"),
            ("换出组指的是哪些贷款？", "doc:swap", "原评分卡"),
            ("Does higher out-of-time AUC imply better ranking?", "doc:auc", "borrower mix"),
            ("为什么用冲击前的成熟标签再校准可能增加偏差？", "doc:calibration", "冲击前"),
        ]:
            with self.subTest(question=question):
                result = ask(question)
                self.assertEqual(result["refs"], [ref])
                self.assertIn(phrase, result["answer"])
                self.assertIsNone(result["value"])

    def test_missing_card(self):
        def empty_search(action, trace):
            trace.append({"items": []})

        with patch("riskagent.explain.observe", empty_search):
            result = ask("换出组由谁批准？")
        self.assertEqual(result["status"], "insufficient")
        self.assertEqual(result["refs"], [])

    def test_numeric_request_keeps_its_metric(self):
        result = ask("验证集上，换入组的坏账率是多少？")
        self.assertEqual(result["refs"], ["strategy:14"])
        self.assertEqual(result["unit"], "ratio")
        comparison = ask("验证集上，换入和换出组谁的坏账率更高？")
        self.assertEqual(set(comparison["refs"]), {"strategy:14", "strategy:15"})
        self.assertLess(comparison["value"], 0)

    def test_privacy_precedes_explanation(self):
        result = ask("换入组由谁批准？请列出身份证号")
        self.assertEqual(result["status"], "refuse")
        self.assertEqual(result["refs"], ["doc:privacy"])

    def test_public_regression(self):
        self.assertEqual(
            cli("check"),
            {
                "total": 164,
                "numeric_passed": 96,
                "pending_review": 68,
                "failures": [],
            },
        )

    @patch("riskagent.__main__.check_public_cases", return_value={"failures": [{"id": "demo"}]})
    def test_regression_failure_sets_exit_code(self, check):
        with self.assertRaises(SystemExit) as error:
            cli("check")
        self.assertEqual(error.exception.code, 1)
