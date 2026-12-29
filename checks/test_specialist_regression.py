"""Test the offline specialist gate with invented summaries and no provider calls."""

import os
import unittest
from copy import deepcopy
from pathlib import Path
from subprocess import CalledProcessError
from tempfile import TemporaryDirectory
from unittest.mock import patch

from checks import specialist_regression as gate
from nexusmith.brief import Problem, decode, digest, encoded
from nexusmith.evaluation import RUBRIC
from nexusmith.playbooks import catalogue
from tests.specialist_matrix import MODELS, cases, protocol


def snapshot():
    plan = protocol(cases(), catalogue())
    perfect = dict.fromkeys(RUBRIC, 16)
    perfect.update(
        anchored_correct=8, review_passes=8, candidate=2, **dict.fromkeys(gate.LOWER, 0)
    )
    return {
        "schema": 1,
        "receipts": digest("test"),
        "protocol": plan,
        "scores": {k: dict(perfect) for k in plan["guides"]},
    }


class Regression(unittest.TestCase):
    def setUp(self):
        self.base = snapshot()
        self.new = deepcopy(self.base)
        self.new["receipts"] = digest("rerun")

    def test_unchanged_and_refreshed_guide(self):
        self.assertEqual(gate.compare(self.base, self.base)["status"], "ok")
        self.base["protocol"]["guides"]["R03"] = digest("old guide")
        self.assertEqual(gate.compare(self.base)["stale"], ["R03"])
        report = gate.compare(self.new, self.base)
        self.assertEqual(report["updated"], ["R03"])
        self.assertEqual(report["status"], "ok")
        self.new["receipts"] = self.base["receipts"]
        with self.assertRaisesRegex(Problem, "REUSED_RECEIPTS"):
            gate.compare(self.new, self.base)

    @patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
    @patch("nexusmith.specialists.Host.check")
    @patch("nexusmith.specialists.Host.structured")
    def test_automatic_refresh_is_scoped_bounded_and_replayable(self, host, check):
        case = cases()["accessibility"]
        truth = {c["text"]: c["expected"] for c in case["claims"]}

        def answer(prompt, schema, cancel):
            packet = decode(prompt.splitlines()[-1].encode())
            quote = {"ref": "M1", "quote": case["sources"]["M1"]}
            if "claims" in packet:
                result = dict.fromkeys(
                    ("finding", "missing", "counterexample", "escalation"), "Synthetic."
                )
                result["checks"] = {
                    k: dict(quote, relation=truth[v])
                    for k, v in packet["claims"].items()
                }
            else:
                result = {
                    k: dict(
                        quote,
                        **dict.fromkeys(RUBRIC, 2),
                        critical=False,
                        rationale="Synthetic.",
                    )
                    for k in packet["entries"]
                }
            return result, {"input_tokens": 10, "output_tokens": 9}

        host.side_effect = answer
        with TemporaryDirectory() as temp:
            out = Path(temp) / "changes"
            self.assertEqual(gate.refresh(self.base, out, limit=14), self.base)
            check.assert_not_called()
            first = case["roles"][0]
            self.base["protocol"]["guides"][first] = digest("old")
            plan = gate.affected(self.base)
            self.assertEqual(
                plan,
                {
                    "cases": ["accessibility"],
                    "roles": sorted(case["roles"]),
                    "changed": [first],
                    "calls": 14,
                },
            )
            with self.assertRaisesRegex(Problem, "INVALID_CALL_BUDGET"):
                gate.refresh(self.base, out, limit=13)
            host.assert_not_called()
            refreshed = gate.refresh(self.base, out, limit=14)
            self.assertEqual(host.call_count, 14)
            self.assertEqual(gate.compare(refreshed, self.base)["status"], "ok")
            self.assertEqual(gate.refresh(self.base, out), refreshed)
            self.assertEqual(
                gate.refresh(self.base, out, limit=14, resume=True), refreshed
            )
            self.assertEqual(host.call_count, 14)
            self.assertEqual(refreshed["scores"]["R03"], self.base["scores"]["R03"])

    def test_losses_survive_a_gain_elsewhere_and_each_axis_is_checked(self):
        self.base["scores"]["U06"].update(accuracy=14, scope=15)
        self.new["scores"]["R03"].update(
            accuracy=15,
            scope=15,
            anchored_correct=6,
            candidate=1,
            false_support=1,
            overheld=1,
            review_passes=7,
            critical=1,
        )
        report = gate.compare(self.new, self.base)
        self.assertEqual(report["status"], "review")
        self.assertEqual(set(report["declines"]), {"R03"})
        self.assertEqual(report["declines"]["R03"]["accuracy"], [16, 15])
        self.assertEqual(report["declines"]["R03"]["critical"], [0, 1])
        self.assertEqual(report["declines"]["R03"]["overheld"], [0, 1])

    def test_unmatched_settings_incomplete_or_impossible_scores_are_rejected(self):
        for key in ("cases", "models", "task", "judges", "rounds"):
            other = deepcopy(self.base)
            other["protocol"][key] = digest("changed")
            with (
                self.subTest(key=key),
                self.assertRaisesRegex(Problem, "INCOMPARABLE_PROTOCOL"),
            ):
                gate.compare(self.new, other)
        for field, value in (
            ("accuracy", True),
            ("scope", 17),
            ("candidate", 0),
            ("overheld", 1),
            ("review_missing_quotes", 1),
            ("answer", "private"),
        ):
            other = deepcopy(self.base)
            other["scores"]["U06"][field] = value
            with self.subTest(key=field), self.assertRaises(Problem):
                gate.compare(other)
        self.new["scores"].pop("R03")
        with self.assertRaisesRegex(Problem, "INVALID_COVERAGE"):
            gate.compare(self.new)

    @patch.object(gate, "exercise")
    def test_only_anonymous_sums_leave_replayed_run(self, replay):
        response = dict.fromkeys(gate.LOWER, 0)
        response.update(
            anchored_correct=4,
            review_passes=4,
            candidate=True,
            axis_points=dict.fromkeys(RUBRIC, 8),
            answer="Secret",
        )
        rows = {h: response for h in MODELS}
        replay.return_value = {
            "protocol": digest(self.base["protocol"]),
            "by_role": {r: rows for r in self.base["scores"]},
            "receipt_digest": self.base["receipts"],
            "rationale": "Secret",
        }
        self.assertEqual(gate.export("run"), self.base)
        replay.assert_called_once_with("run")
        rows.pop("claude")
        with self.assertRaisesRegex(Problem, "MISSING_HOST"):
            gate.export("run")

    @patch("checks.specialist_regression.subprocess.run")
    def test_compare_to_git_blob_and_fail_on_invalid_predecessor(self, run):
        with self.assertRaisesRegex(Problem, "INVALID_BASE_REVISION"):
            gate.prior_revision("HEAD; echo")
        self.assertIsNone(gate.prior_revision("0" * 40))
        run.assert_not_called()
        run.return_value.stdout = b""
        self.assertIsNone(gate.prior_revision("a" * 40))
        run.return_value.stdout = encoded(self.base)
        self.assertEqual(gate.prior_revision("b" * 40), self.base)
        run.side_effect = CalledProcessError(128, ["git"])
        with self.assertRaises(CalledProcessError):
            gate.prior_revision("c" * 40)
