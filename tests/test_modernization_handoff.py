"""Offline checks for the explicitly opt-in two-host probe."""

import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import Problem, decode
from tests import modernization_handoff as probe
from tests.test_parallel import RecordingHost, concern


class HandoffTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "summary"
        hosts = patch.object(
            probe, "Host", side_effect=AssertionError("No external sessions in tests")
        )
        self.host = hosts.start()
        self.addCleanup(hosts.stop)

    def test_offline_resume_and_stop_before_handover(self):
        first, second = RecordingHost(), RecordingHost()
        with patch.object(probe, "RecordingHost", side_effect=[first, second]):
            result = probe.exercise(self.out)
        self.host.assert_not_called()
        for packet in first.calls + second.calls:
            comparison = packet["strategy_comparison"]
            refs = {row["ref"] for row in packet["evidence"]}
            self.assertEqual(len(refs), 43)
            self.assertEqual(set(comparison["options"]), {"retain", "stage", "replace"})
            self.assertEqual(
                set(comparison["rules"]), {"cost", "months", "availability"}
            )
            for option in comparison["options"].values():
                self.assertEqual(set(option["refs"]), set(comparison["rules"]))
                self.assertLessEqual(set(option["refs"].values()), refs)
            for rule in comparison["rules"].values():
                for key in ("weight", "scale", "limit"):
                    self.assertIn(rule[key], refs)
        self.assertFalse(result["live"])
        self.assertTrue(result["fictional"])
        self.assertEqual(result["gates"], ["question", "recommendation", "handover"])
        self.assertEqual(result["simulated_approvals"], ["question", "recommendation"])
        self.assertEqual(result["actual_approvals"], 0)
        self.assertEqual(result["preserved_submissions"], 2)
        self.assertEqual(result["unique_tasks"], result["planned"])
        self.assertEqual(result["unique_tasks"], 11)
        self.assertTrue(result["verified"])
        self.assertEqual(result["status"], "handover_pending")
        self.assertFalse(result["published"])
        self.assertEqual(result["issues"], ["APPROVAL_REQUIRED"])
        self.assertEqual(result["next"], "handover")
        runs = result["runs"]
        self.assertEqual(sum(r["host"] == "codex" for r in runs), 2)
        self.assertEqual(sum(r["host"] == "claude" for r in runs), 9)
        self.assertTrue(
            all(r["attempt"] == 1 and r["status"] == "accepted" for r in runs)
        )
        summary = self.out / "summary.json"
        self.assertEqual(list(self.out.iterdir()), [summary])
        self.assertEqual(self.out.stat().st_mode & 0o777, 0o700)
        self.assertEqual(summary.stat().st_mode & 0o777, 0o600)
        self.assertEqual(decode(summary.read_bytes()), result)
        self.assertNotIn("Independent assessment", summary.read_text())
        with self.assertRaises(FileExistsError):
            probe.exercise(self.out)

    def test_objection_stops_before_recommendation(self):
        first, second = RecordingHost(), RecordingHost()

        def object_to_claim(role, note):
            if role == "Q01":
                note["concerns"] = [concern("material_omission", note["basis_refs"][0])]

        second.hook = object_to_claim
        with patch.object(probe, "RecordingHost", side_effect=[first, second]):
            result = probe.exercise(self.out)
        self.assertEqual(result["issues"], ["REBUTTAL_REQUIRED"])
        self.assertEqual(result["blocked_roles"], ["Q01"])
        self.assertEqual(result["status"], "held")
        self.assertEqual(
            result["concerns"],
            [{"role": "Q01", "kind": "material_omission", "severity": "major"}],
        )
        self.assertEqual(result["simulated_approvals"], ["question"])
        self.assertEqual(result["preserved_submissions"], 2)
        self.assertFalse(result["verified"])
        self.assertFalse(result["published"])
        self.assertTrue(
            all(p["stage"] not in ("production", "verification") for p in second.calls)
        )

    def test_both_pins_checked_before_live_host_initialization(self):
        for pin in ("PIN", "BRIEF_PIN"):
            with self.subTest(pin=pin), patch.object(probe, pin, "unreviewed"):
                with self.assertRaisesRegex(Problem, "UNREVIEWED_"):
                    probe.exercise(self.out, live=True)
                self.host.assert_not_called()
                self.assertFalse(self.out.exists())

    def test_cli_withholds_unexpected_diagnostics(self):
        out, err = StringIO(), StringIO()
        with (
            patch.object(
                probe, "exercise", side_effect=RuntimeError("private model details")
            ),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            code = probe.main(["--out", str(self.out)])
        self.assertEqual(code, 2)
        self.assertEqual(
            decode(out.getvalue().encode()),
            {"status": "held", "issues": ["PROBE_FAILED"]},
        )
        self.assertEqual(err.getvalue(), "")
