import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import Problem, decode
from tests.transition_study import EXPECTED, FACTS, exercise, formations, mismatches


def answer():
    return dict(deepcopy(EXPECTED), refs=list(FACTS), caveat="Verify the release.")


class TransitionStudy(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.out = Path(directory.name) / "study"

    def test_monthly_cash_flow_and_independent_gate(self):
        baseline = sum(800_000 + (5_000_000 if m == 10 else 0) for m in range(1, 37))
        self.assertEqual(EXPECTED["keep_cost"], baseline)
        for case, months, fx, cleared in (
            ("original", 7, 150, True),
            ("boundary", 9, 150, True),
            ("delay", 10, 150, True),
            ("correction", 10, 140, False),
            ("restored", 10, 140, True),
        ):
            cost, billed, refresh, exports = 3_200_000, 0, 0, 0
            for month in range(1, 37):
                cost += 2700 * fx
                if month <= months and month % 3 == 1:
                    cost += 3 * 800_000
                    billed += 3
                if month == 10 and month <= months:
                    refresh = 5_000_000
                    cost += refresh
                if month > months:
                    exports += (8000 - 2000) * 8 * fx // 100
                if month == months + 1 and month <= 9:
                    cost -= 1_000_000
            cost += exports
            self.assertEqual(
                EXPECTED[case],
                {
                    "billed_months": billed,
                    "refresh": refresh,
                    "export_yen": exports,
                    "switch_cost": cost,
                    "savings": baseline - cost,
                    "authorized": cleared,
                    "decision": "keep"
                    if cost >= baseline
                    else "switch"
                    if cleared
                    else "hold",
                },
            )
        wrong = answer()
        wrong["correction"]["decision"] = "switch"
        wrong["delay"]["refresh"] = 0
        wrong["refs"].append("F1")
        self.assertEqual(
            mismatches(wrong), ["delay.refresh", "correction.decision", "references"]
        )
        wrong["correction"]["authorized"] = 1
        self.assertEqual(mismatches(wrong), ["schema"])

    @patch("tests.transition_study.Host")
    def test_equal_inputs_and_shared_analyses_with_isolated_syntheses(self, host):
        groups, selection = formations()
        self.assertEqual(selection["added"], ["D08", "F01", "F10"])
        seen = []

        def respond(prompt, schema, cancel):
            self.assertTrue((self.out / "protocol.json").is_file())
            packet = decode(prompt.split("\n")[-1].encode())
            self.assertEqual(packet["facts"], FACTS)
            role = packet["guide"]["id"].split("@")[0]
            expected = (
                groups[("solo", "fixed", "adaptive")[seen.count("O01")]]
                if role == "O01"
                else []
            )
            self.assertEqual([item["caveat"] for item in packet["opinions"]], expected)
            seen.append(role)
            return dict(answer(), caveat=role), {}

        host.return_value.structured.side_effect = respond
        with self.assertRaisesRegex(Problem, "LIVE_OPT_IN_REQUIRED"):
            exercise(self.out)
        host.assert_not_called()
        results = exercise(self.out, live=True)
        self.assertEqual(results["unique_attempts"], 10)
        self.assertEqual(len(seen), 10)
        for label, row in results["groups"].items():
            self.assertTrue(row["matches_key"])
            self.assertEqual(row["attempts"], len(groups[label]) + 1)
            for field in (
                "human_seconds",
                "rework_seconds",
                "major_omissions",
                "invoice_yen",
                "estimated_yen",
            ):
                self.assertIsNone(row[field])
        with self.assertRaises(FileExistsError):
            exercise(self.out, live=True)

    @patch("tests.transition_study.Host")
    def test_missing_added_expert_holds_only_the_dependent_group(self, host):
        def respond(prompt, schema, cancel):
            if '"D08@' in prompt:
                raise OSError()
            return answer(), {}

        host.return_value.structured.side_effect = respond
        results = exercise(self.out, live=True)
        self.assertEqual(results["unique_attempts"], 9)
        self.assertTrue(results["groups"]["fixed"]["matches_key"])
        self.assertFalse(results["groups"]["adaptive"]["matches_key"])
        self.assertIsNone(results["groups"]["adaptive"]["final_defects"])
        self.assertFalse((self.out / "adaptive.json").exists())
