"""The fictional quality drill must be reproducible without actual providers or grades."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import Problem, decode
from nexusmith.evaluation import invoices
from tests.fictional_quality import exercise
from tests.test_operations import command


class FictionalQuality(unittest.TestCase):
    def test_all_roles_and_costs_without_live_claims(self):
        with TemporaryDirectory() as tmp, patch("nexusmith.evaluation.Host") as host:
            root = Path(tmp) / "quality"
            data = exercise(root)
            host.assert_not_called()
            self.assertTrue(data["fictional"])
            self.assertEqual(data["status"], "held")
            self.assertEqual(data["actual"], {
                "model_calls": 0, "human_reviews": 0, "billed_yen": None, "quality": "unmeasured",
            })
            self.assertTrue(data["holds"])
            controls = data["simulation"]
            self.assertEqual(controls["roles"], 83)
            self.assertEqual(controls["hosts"], ["claude", "codex"])
            self.assertEqual(controls["answers"], 166)
            self.assertEqual(controls["double_scored_controls"], 166)
            self.assertEqual(controls["critical_disagreements"], 1)
            self.assertEqual(controls["passed_from_ai_only"], 0)
            self.assertEqual(controls["role_controls"], {"passed": 81, "failed": 1, "unrated": 1})
            self.assertEqual(controls["seeded_regressions_detected"], 1)
            self.assertEqual(controls["historical_comparisons"], 1)
            self.assertEqual(controls["attempts"], controls["answers"] + 1)
            self.assertEqual(controls["interrupted"], 1)
            self.assertIsNone(controls["total_before_yen"])
            self.assertEqual(controls["missing_invoices_before"], 1)
            self.assertEqual(controls["missing_invoices_after"], 0)
            self.assertEqual(controls["total_after_yen"], 83 * (10 + 20) + 5)
            self.assertEqual(controls["rejections"], [
                "BILL_CONFLICT", "DUPLICATE_INVOICE_LINE", "RATING_CONFLICT", "STALE_RATING",
            ])

    def test_only_a_private_non_importable_summary_survives(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "quality"
            first = exercise(root)
            self.assertEqual(exercise(Path(tmp) / "repeat"), first)
            summary = root / "summary.json"
            self.assertEqual(list(root.iterdir()), [summary])
            self.assertEqual(root.stat().st_mode & 0o077, 0)
            self.assertEqual(summary.stat().st_mode & 0o077, 0)
            self.assertEqual(decode(summary.read_bytes()), first)
            with self.assertRaisesRegex(Problem, "INVALID_BILL"):
                invoices([summary])
            with self.assertRaisesRegex(Problem, "INVALID_RATING"):
                command("scorecard", "--ratings", summary)
            with self.assertRaisesRegex(Problem, "INVALID_TRIAL"):
                command("scorecard", summary)
            with self.assertRaises(FileExistsError):
                exercise(root)
            self.assertEqual(decode(summary.read_bytes()), first)
