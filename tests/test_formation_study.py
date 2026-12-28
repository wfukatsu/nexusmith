import unittest
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import Problem
from tests.formation_study import CASES, EXPECTED, estimate, exercise, mismatches


def answer(case):
    return dict(deepcopy(EXPECTED[case]), refs=list(CASES[case]), caveat="Verify the amended terms.")


class FormationStudy(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name) / "private"

    def test_only_removed_paid_shifts_reduce_cash_cost(self):
        key = EXPECTED["warehouse"]
        baseline = 3 * 12_000_000
        self.assertEqual(key["current"], baseline)
        for phase, fraction in (("before", 25), ("after", 50)):
            removed = 2400 * fraction // 100
            cost = 1_200_000 + 3 * (12_000_000 - removed * 3000 + 1_500_000)
            self.assertEqual(key[phase], {
                "units": removed, "alternative": cost, "saving": baseline - cost,
                "pick": "keep" if baseline < cost else "switch",
            })
        wrong = answer("warehouse")
        wrong["before"]["pick"] = "switch"
        self.assertEqual(mismatches("warehouse", wrong), ["before.pick"])

    def test_failed_attempts_exclude_successful_retries_and_unknown_is_not_zero(self):
        key = EXPECTED["notifications"]
        failures = 1200 + (10_000 - 9000) * 2
        actual = 60_000 + 9000 * 70 + failures * 14
        self.assertEqual(key["before"], {"units": failures, "alternative": None, "saving": None, "pick": "hold"})
        self.assertEqual(key["after"], {
            "units": failures, "alternative": actual, "saving": 745_000 - actual, "pick": "switch",
        })
        self.assertLess(actual, key["current"])
        self.assertGreater(actual + 1200 * 14, key["current"])
        wrong = answer("notifications")
        wrong["before"]["saving"] = 0
        wrong["after"]["units"] += 1200
        wrong["refs"][-1] = "F6"
        self.assertEqual(mismatches("notifications", wrong), ["before.saving", "after.units", "references"])
        wrong["after"]["units"] = True
        self.assertEqual(mismatches("notifications", wrong), ["schema"])

    def test_estimates_use_disjoint_counts_and_reject_incomplete_usage(self):
        usage = {"input_tokens": 100, "output_tokens": 2, "cached_input_tokens": 5}
        factor = Decimal("161.82") / 1_000_000
        self.assertEqual(estimate("codex", usage), 842 * factor)
        self.assertIsNone(estimate("codex", dict(usage, cached_input_tokens=101)))
        self.assertIsNone(estimate("codex", dict(usage, output_tokens=True)))
        self.assertIsNone(estimate("claude", usage))
        usage = {
            "input_tokens": 10, "output_tokens": 2,
            "cache_read_input_tokens": 10, "cache_creation_input_tokens": 2,
        }
        self.assertEqual(estimate("claude", usage), 46 * factor)

    @patch("tests.formation_study.Host")
    def test_no_implicit_live_calls_or_reusing_an_output(self, host):
        with self.assertRaisesRegex(Problem, "LIVE_OPT_IN_REQUIRED"):
            exercise(self.out)
        self.assertFalse(self.out.exists())
        self.out.mkdir()
        with self.assertRaises(FileExistsError):
            exercise(self.out, live=True)
        host.assert_not_called()

    @patch("tests.formation_study.Host")
    def test_only_synthesis_receives_expert_answers_and_no_human_grades_are_inferred(self, host):
        def respond(prompt, schema, cancel):
            self.assertTrue((self.out / "protocol.json").is_file())
            self.assertNotIn("36300000", prompt.split("Independent observations:")[0])
            self.assertEqual("Independent observations:" in prompt, "Assignment: synthesis" in prompt)
            case = "warehouse" if "warehouse" in prompt else "notifications"
            result = answer(case)
            if "Assignment: solo" in prompt:
                result["caveat"] = "This is the isolated solo opinion."
            self.assertNotIn("isolated solo opinion", prompt)
            return result, {}

        host.return_value.structured.side_effect = respond
        study = exercise(self.out, live=True)
        self.assertEqual(host.return_value.structured.call_count, 8)
        for case in study.values():
            for name, record in case.items():
                self.assertTrue(record["matches_key"])
                self.assertEqual(record["attempts"], 1 if name == "solo" else 3)
                for key in ("estimated_yen", "invoice_yen", "major_omissions", "human_seconds", "rework_seconds"):
                    self.assertIsNone(record[key])

    @patch("tests.formation_study.Host")
    def test_missing_expert_prevents_synthesis_and_does_not_count_as_success(self, host):
        host.return_value.structured.side_effect = [
            value for case in CASES for value in [(answer(case), {}), OSError(), (answer(case), {})]
        ]
        study = exercise(self.out, live=True)
        for key, case in study.items():
            self.assertTrue(case["solo"]["matches_key"])
            self.assertEqual(case["team"]["attempts"], 2)
            self.assertFalse(case["team"]["matches_key"])
            self.assertIsNone(case["team"]["final_defects"])
            self.assertIsNone(case["team"]["estimated_yen"])
            self.assertFalse((self.out / f"{key}-synthesis.json").exists())
