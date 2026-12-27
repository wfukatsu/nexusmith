"""Safety boundaries for the local control rehearsal."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith import protection
from nexusmith.brief import Problem, decode
from tests.fictional_controls import exercise


class FictionalControls(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "controls"

    def test_disconnected_rehearsal_only_retains_anonymous_counts(self):
        blocked = AssertionError("No outside access permitted")
        original_cipher = protection.cipher
        with (
            patch.dict(
                os.environ, NEXUSMITH_AUTHORITY="/unused", NEXUSMITH_KEY_REF="unused"
            ),
            patch("nexusmith.protection.keyring", side_effect=blocked),
            patch("nexusmith.specialists.Host.structured", side_effect=blocked),
            patch("socket.socket.connect", side_effect=blocked),
        ):
            report = exercise(self.root)
            self.assertEqual(os.environ["NEXUSMITH_AUTHORITY"], "/unused")
            self.assertEqual(os.environ["NEXUSMITH_KEY_REF"], "unused")
            self.assertIs(protection.cipher, original_cipher)
        self.assertTrue(report["fictional"])
        self.assertEqual(report["scope"], "isolated_local_simulation")
        self.assertEqual(
            report["source_access"],
            {
                "providers": ["drive", "box", "github", "gitlab"],
                "external_requests": 0,
                "interrupted_resumed": 4,
                "cross_project_denied": 4,
                "revoked": 4,
                "explicitly_reauthorized": 4,
                "duplicate_imports": 0,
            },
        )
        backup = report["encrypted_backup"]
        self.assertEqual(backup["operations_denied"], 12)
        self.assertTrue(backup["source_restored"])
        self.assertEqual(backup["artifacts_restored"], 7)
        self.assertEqual(backup["remaining_entries"], 0)
        self.assertFalse(backup["physical_erasure_verified"])
        self.assertEqual(report["actor_access"]["invalid_grants_denied"], 4)
        self.assertTrue(report["actor_access"]["reassigned_verify"])
        self.assertFalse(report["actor_access"]["live_identity"])
        self.assertEqual(report["knowledge"]["withdrawal_cases"], 4)
        self.assertEqual(report["knowledge"]["unrelated_projects_held"], 0)
        self.assertFalse(report["knowledge"]["official_approval"])
        self.assertIn("authoritative_inventory", report["external_holds"])
        result = self.root / "summary.json"
        self.assertEqual(list(self.root.iterdir()), [result])
        self.assertEqual(self.root.stat().st_mode & 0o077, 0)
        self.assertEqual(result.stat().st_mode & 0o077, 0)
        self.assertEqual(decode(result.read_bytes()), report)
        for marker in (
            str(self.root),
            "synthetic-private-annex",
            "fictional-one",
            "guide@2",
            "grant.json",
            "public_key",
            "signature",
            "subject",
            "project_uid",
            "op://",
        ):
            self.assertNotIn(marker, result.read_text())

    def test_failed_control_has_no_success_report_or_fixture_copies(self):
        def stop(scratch):
            (scratch / "source").write_text("Synthetic confidential material")
            raise Problem("EXPECTED_DENIAL_MISSING")

        with (
            patch("tests.fictional_controls.source_access", side_effect=stop),
            self.assertRaisesRegex(Problem, "EXPECTED_DENIAL_MISSING"),
        ):
            exercise(self.root)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_existing_destination_is_untouched(self):
        self.root.mkdir()
        previous = self.root / "summary.json"
        previous.write_bytes(b"Previous run")
        with self.assertRaises(FileExistsError):
            exercise(self.root)
        self.assertEqual(previous.read_bytes(), b"Previous run")
