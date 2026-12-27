"""Invented matched outcomes stay labelled, mixed and ineligible for business reporting."""

import json
import unittest
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import Problem, decode
from nexusmith.outcomes import summarize
from tests.fictional_performance import exercise


class FictionalPerformanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.folder = Path(tmp.name) / "performance"
        cls.report = exercise(cls.folder)

    def test_private_files_round_trip_and_folder_must_be_new(self):
        self.assertEqual(self.folder.stat().st_mode & 0o777, 0o700)
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["input.json", "summary.json"])
        for path in self.folder.iterdir():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(decode((self.folder / "summary.json").read_bytes()), self.report)
        self.assertTrue(decode((self.folder / "input.json").read_bytes())["fictional"])
        with self.assertRaises(FileExistsError):
            exercise(self.folder)

    def test_qualified_deal_must_follow_first_presentation_even_after_a_revision(self):
        data = decode((self.folder / "input.json").read_bytes())
        current = data["cohorts"][1]
        deal = current["deals"][-1]
        proposal = next(p for p in current["proposals"] if p["id"] == deal["proposal"])
        first = date.fromisoformat(proposal["date"])
        current["proposals"].insert(0, dict(proposal, date=(first + timedelta(days=7)).isoformat()))
        deal["date"] = (first - timedelta(days=1)).isoformat()
        with self.assertRaisesRegex(Problem, "DEAL_BEFORE_PROPOSAL") as error:
            summarize(data)
        self.assertNotIn(deal["id"], str(error.exception))
        for days, expected in ((0, 2), (89, 2), (90, 1)):
            with self.subTest(days=days):
                deal["date"] = (first + timedelta(days=days)).isoformat()
                result = summarize(data)
                self.assertEqual(result["current"]["deals"], expected)
                self.assertEqual(result["current"]["proposals"], 3)
                self.assertFalse(result["eligible_for_business_reporting"])

    def test_stable_fields_never_claim_performance_or_approval(self):
        report = self.report
        self.assertIs(report["fictional"], True)
        self.assertIsNone(report["actual_performance"])
        self.assertEqual(report["actual_approvals"], 0)
        self.assertEqual((report["before_minutes"], report["after_minutes"]), (900, 540))
        self.assertEqual(report["simulated_labor_minutes_saved"], 360)
        self.assertEqual(report["simulated_yen"], 840)
        summary = report["summary"]
        self.assertIsNone(summary["measured_yen"])
        self.assertEqual(summary["limitations"], ["fictional_inputs_only"])
        self.assertFalse(summary["eligible_for_business_reporting"])
        self.assertEqual(summary["reduction_percent"], 40)
        self.assertEqual(summary["targets"], {"30": True, "50": False})
        self.assertEqual(summary["verified_targets"], {"30": None, "50": None})
        for row in [*report["cases"].values(), *report["scenarios"].values()]:
            self.assertIs(row["fictional"], True)
            self.assertFalse(row.get("eligible_for_business_reporting", False))
        self.assertNotIn("approved", json.dumps(report))

    def assert_no_report(self, faulty_summary, code):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "performance"
            with (
                patch("tests.fictional_performance.summarize", side_effect=faulty_summary),
                self.assertRaises(Problem) as raised,
            ):
                exercise(folder)
            self.assertEqual(raised.exception.code, code)
            self.assertFalse((folder / "summary.json").exists())

    def test_simulated_results_cannot_claim_real_cost_or_verified_targets(self):
        for cost_missing in (False, True):
            for field, value in (
                ("measured_yen", 840),
                ("verified_targets", {"30": True, "50": None}),
                ("fictional", False),
                ("eligible_for_business_reporting", True),
            ):
                def mislabeled(data, field=field, value=value, cost_missing=cost_missing):
                    report = summarize(data)
                    if ("incomplete_cost" in report["limitations"]) == cost_missing:
                        report[field] = value
                    return report

                with self.subTest(cost_missing=cost_missing, field=field):
                    self.assert_no_report(mislabeled, "FICTIONAL_ONLY")

    def test_invalid_controls_must_fail_for_the_expected_reason(self):
        for code in ("CONFLICTING_DEAL", "DUPLICATE_COHORT_ID"):
            for accepted in (False, True):
                def faulty(data, code=code, accepted=accepted):
                    try:
                        return summarize(data)
                    except Problem as error:
                        if error.code != code:
                            raise
                        if accepted:
                            return self.report["summary"]
                        raise Problem("UNEXPECTED_REJECTION") from error

                expected = "MISSING_OUTCOME_REJECTION" if accepted else "WRONG_OUTCOME_REJECTION"
                with self.subTest(code=code, accepted=accepted):
                    self.assert_no_report(faulty, expected)

    def test_three_cases_are_mixed_with_explicit_rework(self):
        cases = self.report["cases"]
        self.assertEqual(list(cases), ["renewal", "bakery", "modernization"])
        self.assertEqual([c["minutes"] for c in cases.values()], [[300, 180], [200, 100], [400, 260]])
        self.assertEqual(self.report["rework_minutes"], [90, 60])
        self.assertEqual(cases["modernization"]["rework_minutes"], [40, 45])
        self.assertEqual(cases["modernization"]["quality"], [77, 74])
        self.assertEqual(cases["modernization"]["major_omissions"], 1)
        summary = self.report["summary"]
        self.assertEqual(summary["quality_means"], [77.0, 78.67])
        self.assertEqual(summary["major_omissions"], 1)
        for name in cases:
            self.assertNotIn(name, json.dumps(summary))

    def test_matched_cohorts_count_each_opportunity_once_after_90_days(self):
        summary = self.report["summary"]
        self.assertTrue(summary["comparable_cohorts"])
        self.assertEqual(self.report["observation_days"], 90)
        self.assertEqual([summary[k]["converted"] for k in ("prior", "current")], [1, 2])
        self.assertEqual([summary[k]["proposals"] for k in ("prior", "current")], [3, 3])
        self.assertEqual(summary["conversion_change_points"], 33.33)
        self.assertEqual(self.report["duplicate_records"], 1)
        self.assertEqual(summary["current"]["deals"], 2)
        scenarios = self.report["scenarios"]
        self.assertEqual(scenarios["conflicting_duplicate"]["rejected"], "CONFLICTING_DEAL")
        self.assertEqual(scenarios["opportunity_in_both_cohorts"]["rejected"], "DUPLICATE_COHORT_ID")

    def test_missing_evidence_and_incomplete_cohorts_withhold_results(self):
        scenarios = self.report["scenarios"]
        cost = scenarios["missing_cost_evidence"]
        self.assertEqual(cost["limitations"], ["fictional_inputs_only", "incomplete_cost"])
        self.assertIsNone(cost["simulated_yen"])
        self.assertEqual(cost["reduction_percent"], 40)
        case = scenarios["missing_matched_case"]
        self.assertIn("insufficient_matched_cases", case["limitations"])
        self.assertEqual(case["matched"], 2)
        self.assertIsNone(case["reduction_percent"])
        self.assertEqual(case["targets"], {"30": None, "50": None})
        for name, reason in (
            ("incomplete_cohort", "incomplete_observation"),
            ("small_cohort", "insufficient_sample"),
        ):
            row = scenarios[name]
            self.assertIn(reason, row["limitations"])
            self.assertEqual(row["current"], {"reason": reason, "rate": None})
            self.assertEqual(row["year_ago"]["converted"], 1)
            self.assertIsNone(row["conversion_change_points"])

    def test_thresholds_are_inclusive_and_never_verified(self):
        scenarios = self.report["scenarios"]
        expected = {
            "threshold_30_met": (30, {"30": True, "50": False}),
            "threshold_30_missed": (29.89, {"30": False, "50": False}),
            "threshold_50_met": (50, {"30": True, "50": True}),
            "threshold_50_missed": (49.89, {"30": True, "50": False}),
        }
        for name, (percent, targets) in expected.items():
            row = scenarios[name]
            self.assertEqual(row["reduction_percent"], percent)
            self.assertEqual(row["targets"], targets)
            self.assertEqual(row["verified_targets"], {"30": None, "50": None})


if __name__ == "__main__":
    unittest.main()
