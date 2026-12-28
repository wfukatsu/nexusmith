import os
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import Problem, decode
from tests.adaptive_study import CASES, KEY, defects, exercise


def answer(case):
    return dict(deepcopy(KEY[case]), refs=list(CASES[case]), caveat="Validate.", specialist_requests=[])


class FormationComparison(unittest.TestCase):
    def test_investment_is_deducted_once_including_recovery_and_loss(self):
        for case, period, months, cash, outlay in (
            ("studio", "before", 24, 40000 - 15000, 600000),
            ("studio", "after", 24, 35000 - 15000, 600000),
            ("archive", "after", 10, 85000 - 25000 - (1500 - 500) * 10, 400000),
        ):
            net = sum([cash] * months, -outlay)
            expected = KEY[case][period]
            self.assertEqual(expected["cash"], net + outlay)
            self.assertEqual(expected["net"], net)
            self.assertEqual(expected["roi"] * outlay, net * 100)
        gross = answer("studio")
        gross["before"]["roi"] = 100
        self.assertEqual(defects("studio", gross), ["before.roi"])
        invented = answer("archive")
        invented["before"]["cash"] = 0
        self.assertEqual(defects("archive", invented), ["before.cash"])
        self.assertEqual(defects("studio", {}), ["schema"])

    @patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
    @patch("tests.adaptive_study.Host")
    def test_blind_opinions_conditional_escalation_and_failure_accounting(self, host):
        with TemporaryDirectory() as root:
            out = Path(root) / "study"
            with self.assertRaisesRegex(Problem, "LIVE_OPT_IN_REQUIRED"):
                exercise(out)
            with patch.dict(os.environ, NEXUSMITH_AUTHORITY="managed"), self.assertRaisesRegex(
                Problem, "AUTHORITY_REQUIRED"
            ):
                exercise(out, live=True)
            host.assert_not_called()
            self.assertFalse(out.exists())

            def reply(prompt, schema, cancel):
                self.assertTrue((out / "protocol.json").is_file())
                packet = decode(prompt.split("\n")[-1].encode())
                self.assertNotIn("key", packet)
                case = next(c for c in CASES if CASES[c] == packet["facts"])
                role = packet["guide"]["id"].split("@")[0]
                if role != "O01":
                    self.assertFalse(packet["opinions"])
                for note in packet["opinions"]:
                    self.assertNotIn("specialist_requests", note)
                result = answer(case)
                if "available_specialists" in packet and case == "archive":
                    result["specialist_requests"].append(
                        {"role": "F10", "ref": "F3", "reason": "Check the conflicting terms."}
                    )
                if role == "F10" and case == "studio":
                    raise Problem("HOST_FAILED")
                return result, {}

            host.return_value.structured.side_effect = reply
            comparison = exercise(out, live=True)
            studio, archive = comparison["studio"], comparison["archive"]
            self.assertEqual(studio["activated"], [])
            self.assertEqual(archive["activated"], ["F10"])
            self.assertEqual(archive["unique_attempts"], 9)
            self.assertEqual(studio["unique_attempts"], 8)
            self.assertFalse(studio["groups"]["expanded"]["matches_key"])
            self.assertTrue(studio["groups"]["adaptive"]["matches_key"])
            self.assertEqual(archive["groups"]["adaptive"]["attempts"], 6)
            self.assertEqual(studio["groups"]["adaptive"]["attempts"], 5)
            for group in archive["groups"].values():
                self.assertTrue(group["matches_key"])
                for field in ("invoice_yen", "human_seconds", "major_omissions", "estimated_yen"):
                    self.assertIsNone(group[field])
            with self.assertRaises(FileExistsError):
                exercise(out, live=True)
