"""No network calls or actual specialist ratings are used in these controls."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import Problem, decode, digest
from tests.cross_domain_cases import CASES
from tests.cross_domain_study import exercise, token_count, usage
from tests.test_cross_domain import correct


class UsageTests(unittest.TestCase):
    def test_account_for_cache_once_and_preserve_unknown_usage(self):
        codex = {
            "host": "codex",
            "tokens": {
                "input_tokens": 90,
                "cached_input_tokens": 60,
                "output_tokens": 10,
            },
        }
        claude = {
            "host": "claude",
            "tokens": {
                "input_tokens": 2,
                "output_tokens": 11,
                "cache_read_input_tokens": 40,
                "cache_creation_input_tokens": 7,
            },
        }
        self.assertEqual(token_count(codex), 100)
        self.assertEqual(token_count(claude), 60)
        for invalid in (None, False, -1, 91):
            self.assertIsNone(
                token_count(
                    dict(
                        codex, tokens=dict(codex["tokens"], cached_input_tokens=invalid)
                    )
                )
            )
        self.assertIsNone(token_count(dict(codex, host="claude")))
        failed = dict(
            codex,
            role="D04",
            attempt=1,
            duration_ms=12,
            error="INVALID_SPECIALIST_RESULT",
        )
        second = dict(codex, role="D04", attempt=2, duration_ms=18)
        other = dict(claude, role="A01", attempt=1, duration_ms=21)
        report = usage([failed, second, other])
        self.assertEqual(
            report,
            {
                "attempts": 3,
                "retries": 1,
                "failed_attempts": 1,
                "missing_usage": 0,
                "worker_ms": 51,
                "tokens": 260,
                "invoice_yen": None,
            },
        )
        self.assertIsNone(usage([dict(failed, tokens=None), second])["tokens"])
        for rows in ([second], [failed, failed]):
            with self.assertRaisesRegex(Problem, "INVALID_ATTEMPT"):
                usage(rows)


@patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
@patch("tests.cross_domain_study.Host")
class LiveProtocol(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name) / "private"

    def test_no_calls_by_default_or_when_managed_and_no_overwrite(self, host):
        with self.assertRaisesRegex(Problem, "LIVE_OPT_IN_REQUIRED"):
            exercise(self.out)
        with (
            patch.dict(os.environ, NEXUSMITH_AUTHORITY="managed"),
            self.assertRaisesRegex(Problem, "AUTHORITY_REQUIRED"),
        ):
            exercise(self.out, live=True)
        self.assertFalse(self.out.exists())
        self.out.mkdir()
        with self.assertRaises(FileExistsError):
            exercise(self.out, live=True)
        host.assert_not_called()

    def test_conditional_roles_missed_errors_and_failed_attempts(self, host):
        failed_once = False

        def reply(prompt, schema, cancel):
            nonlocal failed_once
            self.assertTrue((self.out / "protocol.json").is_file())
            packet = decode(prompt.splitlines()[-1].encode())
            self.assertNotIn("key", packet)
            case = next(c for c, facts in CASES.items() if facts == packet["facts"])
            role = packet["guide"]["id"].split("@")[0]
            answer = correct(case)
            if role == "O01":
                if opinions := packet.get("opinions"):
                    self.assertTrue(
                        all("specialist_requests" not in o for o in opinions)
                    )
                    if case == "kiosk":
                        answer["after"]["net"] = 0
                elif case == "refunds":
                    answer["before"]["decision"] = "adopt"
            else:
                self.assertNotIn("opinions", packet)
                if "focus_refs" in packet:
                    self.assertNotIn("available_specialists", packet)
                    self.assertEqual(packet["focus_refs"], ["F3"])
                    self.assertNotIn("Test the exception", prompt)
                if case == "cutover" and role == "F09":
                    raise Problem("HOST_FAILED")
                if case == "kiosk" and role == "U03" and not failed_once:
                    failed_once = True
                    raise Problem("HOST_TIMEOUT")
                if options := packet.get("available_specialists"):
                    answer["specialist_requests"] = [
                        {"role": r, "ref": "F3", "reason": "Test the exception."}
                        for r in options
                    ]
            return answer, {
                "input_tokens": 100,
                "output_tokens": 20,
                "cache_creation_input_tokens": 30,
                "cache_read_input_tokens": 50,
            }

        host.return_value.structured.side_effect = reply
        summary = exercise(self.out, live=True, retry=True)
        self.assertEqual(
            summary["protocol"],
            digest(decode((self.out / "protocol.json").read_bytes())),
        )
        self.assertEqual(summary["human_reviews"], 0)
        self.assertEqual(summary["actual_approvals"], 0)
        findings = summary["review_fields"]
        self.assertEqual(len(findings), 4)
        self.assertTrue(
            all(
                f["all_advisers_matched_field"] == (f["case"] == "kiosk")
                for f in findings
            )
        )
        results = summary["results"]
        for case, expected in (
            ("refunds", "D04"),
            ("kiosk", "U02"),
            ("cutover", "F09"),
        ):
            self.assertEqual(results[case]["adaptive"]["activated"], [expected])
            self.assertEqual(results[case]["adaptive"]["assigned_estimate"], 8)
            self.assertFalse(results[case]["standard"]["activated"])
        missed = results["refunds"]["adaptive"]["vs_solo"]
        self.assertEqual(missed["corrected"], ["before.decision"])
        self.assertIn("D04", missed["also_correct_in_advice"]["before.decision"])
        self.assertEqual(
            results["kiosk"]["standard"]["vs_solo"]["introduced"], ["after.net"]
        )
        for group in ("adaptive", "full"):
            cutover = results["cutover"][group]
            self.assertIsNone(cutover["matched"])
            self.assertIsNone(cutover["vs_solo"])
            self.assertFalse((self.out / f"cutover-{group}" / "O01-1.json").exists())
            totals = summary["totals"][group]
            self.assertEqual(totals["incomplete"], 1)
            self.assertIsNone(totals["tokens"])
            self.assertIsNone(totals["tokens_per_match"])
        self.assertEqual(summary["totals"]["solo"]["matches"], 2)
        self.assertEqual(sum(g["retries"] for g in summary["totals"].values()), 3)
        self.assertEqual(
            sum(g["failed_attempts"] for g in summary["totals"].values()), 5
        )
        self.assertEqual(
            sum(g["attempts"] for g in summary["totals"].values()),
            host.return_value.structured.call_count,
        )

    def test_clarifications_are_separate_frozen_retests(self, host):
        for case in ("refunds", "kiosk"):
            folder = self.out.parent / case
            host.return_value.structured.return_value = (
                correct(case),
                {
                    "input_tokens": 12,
                    "output_tokens": 7,
                    "cache_creation_input_tokens": 0,
                    "cache_read_input_tokens": 0,
                },
            )
            report = exercise(folder, live=True, clarify=case)
            self.assertFalse(report["review_fields"])
            self.assertEqual(list(report["results"]), [case])
            self.assertTrue(
                all(g["matches"] == g["cases"] == 1 for g in report["totals"].values())
            )
            protocol = decode((folder / "protocol.json").read_bytes())
            self.assertEqual(list(protocol["key"]), [case])
            revised = protocol["cases"][case]
            self.assertEqual(
                [k for k in revised if revised[k] != CASES[case][k]], ["F3"]
            )
            for call in host.return_value.structured.call_args_list:
                self.assertEqual(
                    decode(call.args[0].splitlines()[-1].encode())["facts"], revised
                )
            host.reset_mock()
