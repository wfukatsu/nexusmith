import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import Problem, decode
from tests.transfer_study import CASES, EXPECTED, MODELS, ROLES, defects, exercise


def answer(case):
    return dict(EXPECTED[case], check="Request receipts.", refs=list(CASES[case]))


class TransferStudy(unittest.TestCase):
    def test_unknown_charges_are_distinct_from_explicit_fees(self):
        self.assertEqual(EXPECTED["meters"]["invoice"], 65 * 40 + 15 * 52)
        self.assertEqual(EXPECTED["press"]["approver"], "no")
        self.assertEqual(
            defects("press", dict(answer("press"), approver="unknown")), ["approver"]
        )
        for case in CASES:
            self.assertFalse(defects(case, answer(case)))
        for field in ("extra", "invoice", "affected"):
            self.assertEqual(
                defects("press", dict(answer("press"), **{field: 0})), [field]
            )
        self.assertEqual(
            defects("meters", dict(answer("meters"), affected=4)), ["affected"]
        )
        self.assertEqual(
            defects("meters", dict(answer("meters"), invoice=True)), ["schema"]
        )
        self.assertEqual(
            defects("press", dict(answer("press"), refs=["S1"] * 4)), ["references"]
        )

    @patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
    @patch("tests.transfer_study.Host")
    def test_protocol_is_frozen_before_launch_and_errors_remain_in_denominator(
        self, host
    ):
        with TemporaryDirectory() as directory:
            dest = Path(directory) / "study"
            with self.assertRaisesRegex(Problem, "LIVE_OPT_IN_REQUIRED"):
                exercise(dest)
            with (
                patch.dict(os.environ, NEXUSMITH_AUTHORITY="managed"),
                self.assertRaisesRegex(Problem, "AUTHORITY_REQUIRED"),
            ):
                exercise(dest, live=True)
            host.assert_not_called()
            self.assertFalse(dest.exists())

            def respond(prompt, schema, cancel):
                self.assertTrue((dest / "protocol.json").is_file())
                packet = decode(prompt.split("\n")[-1].encode())
                self.assertEqual(set(packet), {"guide", "facts"})
                case = next(c for c in CASES if CASES[c] == packet["facts"])
                if packet["guide"]["id"].startswith("I01@") and case == "press":
                    raise Problem("HOST_FAILED")
                return answer(case), {}

            host.return_value.structured.side_effect = respond
            summary = exercise(dest, live=True)
            self.assertEqual(summary["matches"], {"press": 10, "meters": 11})
            self.assertEqual(summary["errors"], 1)
            self.assertIsNone(summary["estimated_yen"])
            self.assertIsNone(summary["invoice_yen"])
            plan = decode((dest / "protocol.json").read_bytes())
            for role in ROLES:
                self.assertEqual(
                    {h for _, r, h in plan["schedule"] if r == role}, set(MODELS)
                )
            with self.assertRaises(FileExistsError):
                exercise(dest, live=True)
