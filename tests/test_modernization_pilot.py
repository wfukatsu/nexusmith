"""Golden-case integration, retained control boundaries and private output integrity."""

import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from nexusmith.brief import Problem
from nexusmith.strategy import load
from tests.modernization_pilot import (
    BINDINGS,
    CONFLICTS,
    TRUTH,
    exercise,
    require_bindings,
)


class ModernizationPilotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.folder = Path(tmp.name) / "pilot"
        cls.report = exercise(cls.folder)

    def test_truth_set_domains_and_guided_handoff(self):
        report = self.report
        self.assertEqual(report["conflicts"], CONFLICTS)
        self.assertEqual(
            report["checks"],
            {
                "source_extracts": [44, 44],
                "known_conflicts": [4, 4],
                "schedule_and_cost_cases": [4, 4],
                "domain_envelopes": [5, 5],
            },
        )
        self.assertEqual(load(self.folder / "answer-key.json")["cases"], TRUTH)
        for name, expected in TRUTH.items():
            self.assertEqual(report["scenarios"][name]["observed"], expected)
            if name != "baseline":
                self.assertTrue(report["scenarios"][name]["recommendation_review"])
        for name, handoff in report["guided"].items():
            self.assertEqual(
                handoff["gates"], ["question", "recommendation", "handover"]
            )
            self.assertTrue(handoff["simulated_approvals_only"])
            self.assertEqual(handoff["scope_disagreement"], "recalculated and reviewed")
            self.assertGreater(handoff["unique_tasks"], 2)
            files = sorted(p.name for p in (self.folder / f"{name}-review").iterdir())
            self.assertEqual(files, handoff["verified_files"])
            self.assertTrue(
                {
                    "proposal.docx",
                    "proposal.pptx",
                    "estimate.xlsx",
                    "flow.drawio",
                    "ledger.json",
                }
                <= set(files)
            )
        executive = (self.folder / "executive-review.md").read_text()
        self.assertTrue(all(topic in executive for topic in BINDINGS))
        self.assertFalse(any(self.folder.rglob("history.sqlite")))

    def test_unmeasured_results_are_not_acceptance_and_no_overwrite(self):
        self.assertIn("counsel-review", self.report["holds"])
        self.assertEqual(self.report["status"], "held")
        self.assertFalse(self.report["delivery"])
        self.assertFalse(self.report["human_approval"])
        for group in self.report["live_comparison"].values():
            self.assertEqual(group["status"], "not_measured")
            self.assertTrue(
                all(
                    group[k] is None
                    for k in (
                        "provider_cost",
                        "human_minutes",
                        "rework_minutes",
                        "major_omissions",
                    )
                )
            )
        with self.assertRaises(FileExistsError):
            exercise(self.folder)
        self.assertEqual(load(self.folder / "result.json"), self.report)

    def test_cross_case_substitution_and_false_clearance_are_blocked(self):
        folder = self.folder / "domains"
        bindings = load(folder / "bindings.json")
        for field, value in (
            ("project", "another-account"),
            ("purpose", "sales"),
            ("input", "altered"),
            ("status", "ok"),
            ("summary", "Cleared"),
            ("step", "M99"),
        ):
            amended = deepcopy(bindings)
            amended["counsel-review"][field] = value
            with self.assertRaisesRegex(Problem, "PILOT_SCOPE_DENIED"):
                require_bindings(folder, amended)
        self.assertIn("counsel-review", require_bindings(folder, bindings))
