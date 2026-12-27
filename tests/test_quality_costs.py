"""Invoice coverage is based only on recorded, distinct, fictional benchmark launches."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import Problem, decode, digest, encoded
from nexusmith.evaluation import CASE, assignment
from nexusmith.specialists import Host
from tests.test_operations import command

ANSWER = {
    "finding": "Check the baseline.", "refs": ["F-001"], "counterexample": "Retry.",
    "missing": "Fees.", "escalation": "Ask the project owner.",
}


class BenchmarkCosts(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.report = self.root / "results.json"
        self.first = self.root / "first.json"
        self.second = self.root / "second.json"
        self.grade = self.root / "grade.json"
        guide, prompt = assignment("B04")
        self.current = {
            "id": "new", "role": "B04", "guide": guide["id"], "host": "codex", "model": "same",
            "case": digest(CASE), "prompt": digest(prompt), "answer": ANSWER, "seconds": 2,
        }
        self.old = dict(self.current, id="old", guide="B04@1", prompt=digest("Previous guide"))
        self.report.write_bytes(encoded({"benchmark_trials": [self.old, self.current]}))
        self.first.write_bytes(encoded({"old": {"yen": 10, "source": "Private invoice A, line 1"}}))
        self.second.write_bytes(encoded({"new": {"yen": 0, "source": "Private invoice B, line 2"}}))
        self.scores = {
            "reviewer": "reviewer", "critical": False, "accuracy": 2, "evidence": 2, "scope": 2,
            "challenge": 2,
        }

    def test_separate_invoices_preserve_history_without_reusing_old_grades(self):
        self.grade.write_bytes(encoded({"old": dict(self.scores, yen=10)}))
        args = ("scorecard", self.report, "--ratings", self.grade)
        partial = command(*args, "--bills", self.second)
        self.assertEqual(partial["billing"]["current"]["invoice_total_yen"], 0)
        self.assertIsNone(partial["billing"]["historical"]["invoice_total_yen"])
        self.assertIsNone(partial["comparisons"][0]["yen"])
        self.assertEqual(partial["billing"]["missing"], ["old"])
        self.assertIsNone(partial["invoice_total_yen"])
        result = command(*args, "--bills", self.first, "--bills", self.second, "--bills", self.first)
        self.assertEqual(result["billed"], 2)
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(result["invoice_total_yen"], 10)
        self.assertNotIn("Private invoice", str(result))
        self.assertEqual(result["roles"]["B04"]["pending_reviews"], ["new"])
        self.assertNotIn("B04", result["passed"])
        self.grade.write_bytes(encoded({"old": self.scores, "new": dict(self.scores, evidence=1)}))
        self.assertEqual(command(*args)["regressions"][0]["criterion"], "evidence")

    def test_invoice_conflicts_invalid_values_and_unknown_attempts_stop_reconciliation(self):
        for key, yen, source, expected in (
            ("old", 9, "Private invoice A, line 1", "BILL_CONFLICT"),
            ("old", 10, "Different line", "BILL_CONFLICT"),
            ("new", 10, " private INVOICE A,  line 1 ", "DUPLICATE_INVOICE_LINE"),
            ("new", True, "other", "INVALID_BILL"),
            ("new", -1, "other", "INVALID_BILL"),
            ("new", 1.0, "other", "INVALID_BILL"),
            ("new", 0, "", "INVALID_BILL"),
            ("missing", 50, "other", "UNKNOWN_TRIAL"),
        ):
            with self.subTest(key=key, yen=yen, source=source):
                self.second.write_bytes(encoded({key: {"yen": yen, "source": source}}))
                with self.assertRaisesRegex(Problem, expected):
                    command("scorecard", self.report, "--bills", self.first, "--bills", self.second)

    def test_retry_after_failed_attempt_preserves_both_charges_and_only_one_answer(self):
        out = self.root / "campaign"
        cmd = ("benchmark-suite", "--host", "codex", "--model", "fixture",
               "--roles", "B04", "--max-runs", 1, "--out", out)
        with (
            patch.object(Host, "check"),
            patch.object(Host, "structured", side_effect=[Problem("HOST_FAILED"), (ANSWER, {})]) as calls,
        ):
            self.assertEqual(command(*cmd)["remaining"], 1)
            incomplete = command("scorecard", out)
            failed = incomplete["billing"]["without_answer"][0]
            self.assertEqual(incomplete["attempts"], 1)
            self.assertEqual(incomplete["sessions"], 0)
            self.assertNotIn("B04", incomplete["passed"])
            self.assertEqual(command(*cmd, "--resume")["remaining"], 0)
            self.assertEqual(command(*cmd, "--resume")["launched"], 0)
            self.assertEqual(calls.call_count, 2)
        trial = out / "B04-1" / "trial-1.json"
        successful = decode(trial.read_bytes())["trial"]
        self.assertNotEqual(failed, successful["id"])
        self.second.write_bytes(encoded({successful["id"]: {"yen": 20, "source": "B"}}))
        form = self.root / "missing.json"
        partial = command("scorecard", out, "--bills", self.second, "--bill-template", form)
        self.assertEqual(list(decode(form.read_bytes())), [failed])
        self.assertEqual(partial["comparisons"][0]["attempts"], 2)
        self.assertIsNone(partial["comparisons"][0]["yen"])
        self.first.write_bytes(encoded({failed: {"yen": 11, "source": "A"}}))
        result = command("scorecard", out, "--bills", self.first, "--bills", self.second)
        self.assertEqual(result["invoice_total_yen"], 31)
        self.assertEqual(result["comparisons"][0]["yen"], 31)
        self.assertEqual(result["sessions"], 1)
        self.assertEqual(result["rated"], 0)
        self.assertEqual(result["billing"]["without_answer"], [failed])
        self.assertFalse(result["billing"]["without_launch_record"])
        trial.write_bytes(encoded({"trial": dict(successful, model="replacement")}))
        with self.assertRaisesRegex(Problem, "ATTEMPT_CONFLICT"):
            command("scorecard", out)
