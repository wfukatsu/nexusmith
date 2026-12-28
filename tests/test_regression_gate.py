"""Exercise every role on both hosts without sending data or creating real grades."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from nexusmith.brief import Problem, decode, digest, encoded
from nexusmith.evaluation import RUBRIC
from tests.fictional_quality import campaign
from tests.test_operations import command


class RegressionGate(unittest.TestCase):
    entire = ("--regression-all-roles", "1")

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

    def mark_simulated_reviews(self):
        for grade in self.grades.values():
            grade["review_method"] = "individual"

    def test_all_roles_gate_requires_explicit_individual_reviews_and_a_baseline(self):
        folder = self.root / "packet"
        with self.assertRaisesRegex(Problem, "REGRESSION_BASELINE_REQUIRED"):
            command("scorecard", self.previous, *self.entire, "--review-pack", folder)
        self.assertFalse(folder.exists())
        command("scorecard", self.previous, "--review-pack", folder)
        form = decode((folder / "ratings.json").read_bytes())
        self.assertTrue(all(row["review_method"] == "" for row in form.values()))
        self.assertIn('review_method:"individual"', (folder / "review.html").read_text())
        self.assertEqual(len(self.check(*self.entire)["gaps"]), 166)
        self.mark_simulated_reviews()
        self.grades[self.old[1]["id"]]["review_method"] = "bulk"
        self.grades[self.new[1]["id"]].pop("review_method")
        result = self.check(*self.entire)
        self.assertCountEqual(
            [reason for gap in result["gaps"] for reason in gap["reasons"]],
            ["individual_review_required_baseline", "individual_review_required_candidate"],
        )
        self.assertTrue(self.check()["passed"])

    def test_role_absent_on_both_sides_and_hosts_is_still_required(self):
        self.mark_simulated_reviews()
        role = self.old[0]["role"]
        for rows in (self.old, self.new):
            rows[:] = [row for row in rows if row["role"] != role]
        self.grades = {row["id"]: self.grades[row["id"]] for row in self.old + self.new}
        self.previous.write_bytes(encoded({"benchmark_trials": self.old}))
        self.assertTrue(self.check()["passed"])
        result = self.check(*self.entire)
        self.assertFalse(result["passed"])
        self.assertEqual((result["compared"], result["required_groups"]), (164, 166))
        self.assertEqual(
            result["gaps"],
            [{"role": role, "host": h, "reasons": ["missing_host"]} for h in ("claude", "codex")],
        )

    def test_repetition_and_model_must_match_the_declared_design(self):
        self.mark_simulated_reviews()
        for rows in (self.old, self.new):
            extra = dict(rows[0], id="extra-" + rows[0]["id"])
            rows.append(extra)
            self.grades[extra["id"]] = dict(self.grades[rows[0]["id"]], answer_digest=digest(extra))
        self.previous.write_bytes(encoded({"benchmark_trials": self.old}))
        gaps = self.check(*self.entire)["gaps"]
        self.assertCountEqual(
            [reason for gap in gaps for reason in gap["reasons"]],
            ["repeat_count_baseline", "repeat_count_candidate"],
        )
        self.new.pop()
        extra = dict(self.new[-1], id=extra["id"])
        self.new.append(extra)
        for row in (self.old[-1], self.new[-1]):
            row["model"] = "another-model"
            self.grades[row["id"]]["answer_digest"] = digest(row)
        self.previous.write_bytes(encoded({"benchmark_trials": self.old}))
        self.assertTrue(self.check()["passed"])
        self.assertEqual([g["reasons"] for g in self.check(*self.entire)["gaps"]], [["multiple_models"]] * 2)

    def test_a_second_repetition_requires_fresh_ids_and_matching_grades_on_both_sides(self):
        self.mark_simulated_reviews()
        for rows in (self.old, self.new):
            for first in rows.copy():
                repeat = dict(first, id="repeat-" + first["id"])
                rows.append(repeat)
                self.grades[repeat["id"]] = dict(self.grades[first["id"]], answer_digest=digest(repeat))
        self.previous.write_bytes(encoded({"benchmark_trials": self.old}))
        self.assertFalse(self.check(*self.entire)["passed"])
        result = self.check("--regression-all-roles", "2")
        self.assertTrue(result["passed"])
        self.assertEqual(result["compared"], 166)
        self.grades[self.new[-1]["id"]]["evidence"] = 1
        result = self.check("--regression-all-roles", "2")
        self.assertFalse(result["passed"])
        self.assertEqual(result["declines"][0]["current"], 1.5)

    def test_all_five_regressions_are_localized_in_every_role_host_pair(self):
        self.mark_simulated_reviews()
        result = self.check(*self.entire)
        self.assertTrue(result["passed"])
        self.assertEqual(result["compared"], result["required_groups"])
        self.assertEqual(result["repeats_per_side"], 1)
        for row in self.new:
            self.grades[row["id"]].update(dict.fromkeys(RUBRIC, 1), critical=True)
        result = self.check(*self.entire)
        self.assertFalse(result["passed"])
        self.assertEqual(len(result["failed"]), 166)
        self.assertCountEqual(
            [(r["role"], r["host"], r["criterion"]) for r in result["declines"]],
            [(r["role"], r["host"], k) for r in self.new for k in (*RUBRIC, "critical")],
        )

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
