"""Exercise every role on both hosts without sending data or creating real grades."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from nexusmith.brief import Problem, decode, digest, encoded
from nexusmith.evaluation import RUBRIC
from tests.fictional_quality import campaign
from tests.test_operations import command


class RegressionGate(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        campaign(self.root)
        self.previous = self.root / "trial-controls.json"
        self.old = decode(self.previous.read_bytes())["benchmark_trials"]
        self.new = [
            dict(row, id="candidate-" + row["id"]) for row in reversed(self.old)
        ]
        self.grades = {
            row["id"]: dict.fromkeys(RUBRIC, 2)
            | {
                "critical": False,
                "reviewer": "simulation",
                "answer_digest": digest(row),
            }
            for row in self.old + self.new
        }

    def check(self, *extra):
        current = self.root / "current.json"
        current.write_bytes(encoded({"benchmark_trials": self.new}))
        ratings = self.root / "ratings.json"
        ratings.write_bytes(encoded(self.grades))
        result = command(
            "scorecard",
            current,
            *extra,
            "--regression-baseline",
            self.previous,
            "--ratings",
            ratings,
        )
        check = result["regression_check"]
        self.assertEqual(result["status"], "ok" if check["passed"] else "needs_input")
        return check

    def test_all_roles_and_axes_even_with_same_guide_and_reversed_order(self):
        check = self.check()
        self.assertEqual(check["compared"], 166)
        self.assertTrue(check["passed"])
        for row, field in zip(self.new, RUBRIC + ("critical",), strict=False):
            self.grades[row["id"]][field] = True if field == "critical" else 1
        check = self.check()
        self.assertFalse(check["passed"])
        self.assertCountEqual(
            [c["criterion"] for c in check["declines"]], [*RUBRIC, "critical"]
        )
        self.assertEqual(len(check["failed"]), 1)

    def test_unbound_grades_missing_models_and_interruption_do_not_pass(self):
        del self.grades[self.new[0]["id"]]["answer_digest"]
        del self.grades[self.new[1]["id"]]
        del self.grades[self.new[2]["id"]]
        self.new[2]["model"] = "other-model"
        del self.grades[self.new.pop(4)["id"]]
        result = self.check(self.root / "attempt-simulation-interrupted.json")
        self.assertFalse(result["passed"])
        reasons = [reason for gap in result["gaps"] for reason in gap["reasons"]]
        self.assertIn("missing_candidate", reasons)
        self.assertIn("missing_baseline", reasons)
        self.assertGreaterEqual(reasons.count("incomplete_candidate"), 3)

    def test_two_identical_one_host_cohorts_cannot_clear_the_gate(self):
        for rows in (self.old, self.new):
            rows[:] = [row for row in rows if row["host"] == "claude"]
        self.previous.write_bytes(encoded({"benchmark_trials": self.old}))
        self.grades = {row["id"]: self.grades[row["id"]] for row in self.old + self.new}
        result = self.check()
        self.assertFalse(result["passed"])
        self.assertEqual(len(result["gaps"]), 83)
        self.assertTrue(all(g["reasons"] == ["missing_host"] for g in result["gaps"]))
        with self.assertRaisesRegex(Problem, "OVERLAPPING_CAMPAIGNS"):
            self.check(self.previous)

    def test_stale_grade_cannot_certify_a_changed_answer(self):
        self.new[0]["answer"] = dict(self.new[0]["answer"], missing="Other evidence.")
        with self.assertRaisesRegex(Problem, "STALE_RATING"):
            self.check()

    def test_an_old_guide_is_allowed_only_on_the_baseline_side(self):
        prior = self.old[0]
        prior.update(
            guide=prior["role"] + "@prior", prompt=digest("Earlier instruction")
        )
        self.grades[prior["id"]]["answer_digest"] = digest(prior)
        self.previous.write_bytes(encoded({"benchmark_trials": self.old}))
        self.assertTrue(self.check()["passed"])
        target = self.new[-1]
        target.update(guide=prior["guide"], prompt=prior["prompt"])
        self.grades[target["id"]]["answer_digest"] = digest(target)
        result = self.check()
        self.assertFalse(result["passed"])
        self.assertEqual(result["gaps"][0]["reasons"], ["outdated_candidate"])
