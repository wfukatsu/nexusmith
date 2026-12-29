"""Offline owner and reader scenarios with no credentials or provider traffic."""

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from nexusmith.brief import Problem, encoded
from tests.provider_rehearsal import OWNER, READER, MockShare, exercise


class ProviderRehearsal(unittest.TestCase):
    def test_owner_controls_reader_and_private_file(self):
        for provider, denied in (("github", 404), ("box", 403)):
            with self.subTest(provider=provider):
                share = MockShare(provider, "case")
                self.assertEqual(share.status(OWNER), 200)
                self.assertEqual(share.status(READER), denied)
                with self.assertRaisesRegex(Problem, "NOT_CONFIRMED"):
                    share.confirm_revocation(OWNER)
                with self.assertRaisesRegex(Problem, "OWNER_REQUIRED"):
                    share.set_reader(READER, True)
                share.set_reader(OWNER, True)
                initial = share.observe(share.target)
                self.assertEqual(initial["status"], 200)
                with self.assertRaisesRegex(Problem, "OWNER_REQUIRED"):
                    share.publish(READER, 1)
                with self.assertRaisesRegex(Problem, "NOT_CONFIRMED"):
                    share.confirm_revocation(OWNER)
                for key in share.target:
                    with self.assertRaisesRegex(Problem, "SCOPE_DENIED"):
                        share.observe({**share.target, key: "elsewhere"})
                share.set_reader(OWNER, False)
                share.publish(OWNER, 121_000_000)
                hidden = share.observe(share.target)
                self.assertEqual(hidden["status"], denied)
                self.assertEqual(
                    set(hidden), set(share.target) | {"observed_at", "status"}
                )
                self.assertEqual(share.status(OWNER), 200)
                with self.assertRaisesRegex(Problem, "NOT_CONFIRMED"):
                    share.confirm_revocation(READER)
                self.assertEqual(share.confirm_revocation(OWNER)["event"], "revoked")
                share.set_reader(OWNER, True)
                latest = share.observe(share.target)
                self.assertNotEqual(initial["version"], latest["version"])
                self.assertEqual(latest["status"], 200)

    def test_real_workspace_recovery_with_simulated_hosts(self):
        with patch.dict(
            os.environ, NEXUSMITH_AUTHORITY="unused", NEXUSMITH_KEY_REF="unused"
        ):
            report = exercise()
            self.assertEqual(os.environ["NEXUSMITH_AUTHORITY"], "unused")
            self.assertEqual(os.environ["NEXUSMITH_KEY_REF"], "unused")
        self.assertTrue(report["fictional"])
        self.assertFalse(report["live_provider_verified"])
        self.assertEqual(report["human_approvals"], 0)
        self.assertEqual(set(report["providers"]), {"github", "box"})
        for provider, event in (("github", "unavailable"), ("box", "revoked")):
            row = report["providers"][provider]
            self.assertTrue(row["interruption_resumed"])
            self.assertEqual(len(row["cycles"]), 2)
            for changed, cycle in zip((False, True), row["cycles"], strict=True):
                self.assertEqual(cycle["changed_while_revoked"], changed)
                self.assertEqual(cycle["correction_reviewed"], changed)
                self.assertEqual(cycle["lookup_event"], event)
                self.assertEqual(cycle["source_count_after_retry"], 1)
                self.assertEqual(cycle["exported_files"], 7)
        for marker in (
            OWNER,
            READER,
            "private-quote",
            "project_uid",
            "121000000",
            "fixture-",
        ):
            self.assertNotIn(marker.encode(), encoded(report))

    def test_failed_rehearsal_cleans_up_and_does_not_claim_success(self):
        def stop(root, provider):
            (root / "fictional.txt").write_text("Fictional only")
            raise Problem("INCOMPLETE_REHEARSAL")

        with (
            patch("tests.provider_rehearsal.rehearse", side_effect=stop) as run,
            self.assertRaisesRegex(Problem, "INCOMPLETE_REHEARSAL"),
        ):
            exercise()
        self.assertFalse(Path(run.call_args.args[0]).exists())
