"""Check managed CLI audit output and the transaction boundary for local copies."""

import json
import logging
import os
import sqlite3
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest.mock import patch

from nexusmith.brief import Problem, digest
from nexusmith.cli import main
from nexusmith.organization import access
from nexusmith.workspace import Workspace
from tests import test_rollout
from tests.test_operations import command


class ManagedIngest(unittest.TestCase):
    def setUp(self):
        self.env = test_rollout.Rollout()
        self.env.setUp()
        self.addCleanup(self.env.doCleanups)
        pin = patch.dict(os.environ, NEXUSMITH_AUTHORITY=str(self.env.authority))
        pin.start()
        self.addCleanup(pin.stop)
        self.env.create()
        self.env.issue(subject="original-importer")
        self.w = self.env.w
        self.source = self.env.root / "private.txt"
        self.source.write_text("Fictional supplier note")
        self.target = self.w.inbox / self.source.name

    def ingest(self):
        return command("ingest", self.env.case, self.source)

    def test_ingest_is_an_edit_and_prevents_self_review(self):
        before = self.w.read()
        result = self.ingest()
        self.assertEqual(result, {
            "name": self.source.name, "version": digest(self.source.read_bytes()), "protected": False,
        })
        self.assertEqual(self.target.read_bytes(), self.source.read_bytes())
        self.assertEqual(self.target.stat().st_mode & 0o077, 0)
        after = self.w.read()
        self.assertEqual(after["workflow_rev"], before["workflow_rev"] + 1)
        self.assertEqual(after["content_rev"], before["content_rev"])
        self.assertEqual(after["authors"], before["authors"] + ["original-importer"])
        actor = after["actors"][-1]
        self.assertEqual(actor, {
            "action": "source.ingest", "subject": "original-importer", "permission": "edit",
            "operation": self.w.history()[-1]["op"], "decision": "allowed",
        })
        for permission in ("verify", "approve"):
            with self.assertRaisesRegex(Problem, "SELF_REVIEW_DENIED"):
                access(after, permission)
        self.env.issue(subject="another-reviewer")
        self.assertEqual(access(after, "approve")["subject"], "another-reviewer")

    def test_failure_after_link_rolls_back_file_and_actor(self):
        before = self.w.read()
        files = set(self.w.inbox.iterdir())

        def fail(_):
            self.assertTrue(self.target.exists())
            raise sqlite3.OperationalError("fictional store failure")

        with patch.object(Workspace, "pack", side_effect=fail), self.assertRaises(sqlite3.OperationalError):
            self.ingest()
        self.assertEqual(set(self.w.inbox.iterdir()), files)
        self.assertEqual(self.w.read(), before)
        self.ingest()
        accepted = self.w.read()
        self.source.write_text("Different contents")
        with self.assertRaises(FileExistsError):
            self.ingest()
        self.assertEqual(self.w.read(), accepted)
        self.assertEqual(self.target.read_text(), "Fictional supplier note")

    def test_grant_change_at_publication_removes_the_private_copy(self):
        before = self.w.read()
        link = os.link

        def change(*args):
            link(*args)
            self.env.issue(subject="replacement")

        with patch("nexusmith.protection.os.link", side_effect=change), self.assertRaisesRegex(
            Problem, "GRANT_CHANGED"
        ):
            self.ingest()
        self.assertFalse(self.target.exists())
        self.assertEqual(self.w.read(), before)

    def test_cli_audit_survives_denial_and_separates_private_fields_from_events(self):
        initial = self.w.read()
        for action, expected, code, permission, subject in (
            ("ingest", "allowed", 0, "edit", digest("original-importer")),
            ("verify", "denied", 20, "verify", digest("original-importer")),
            ("status", "denied", 20, "read", "unverified"),
        ):
            if action == "status":
                self.env.issue(revoked=True)
            run = subprocess.run(
                [sys.executable, "-m", "nexusmith", action, self.env.case]
                + ([self.source] if action == "ingest" else []),
                capture_output=True, text=True, check=False, timeout=40,
            )
            self.assertEqual(run.returncode, code, run.stdout)
            response = json.loads(run.stdout)
            self.assertEqual(response.get("status", "ok"), "denied" if code else "ok")
            self.assertNotIn("event=nexusmith.access", run.stdout)
            events = [dict(field.split("=", 1) for field in row.split()) for row in run.stderr.splitlines()]
            self.assertTrue(events)
            for event in events:
                self.assertEqual(set(event), {"event", "time", "project", "subject", "permission", "decision"})
                self.assertEqual(event["event"], "nexusmith.access")
                self.assertGreater(float(event["time"]), 0)
                self.assertEqual(event["project"], digest(initial["project_uid"]))
                self.assertEqual(event["subject"], subject)
                self.assertIn(event["permission"], {"read", permission})
                self.assertIn(event["decision"], {"allowed", expected})
            self.assertEqual(events[-1]["permission"], permission)
            self.assertEqual(events[-1]["decision"], expected)
        self.env.issue()
        self.assertEqual(len(self.w.read()["actors"]), len(initial["actors"]) + 1)

    def test_repeated_cli_calls_restore_the_embedding_app_logger(self):
        logger = logging.getLogger("nexusmith.access")
        handlers, level = list(logger.handlers), logger.level
        self.env.issue(revoked=True)
        for _ in range(2):
            with redirect_stderr(StringIO()) as err, redirect_stdout(StringIO()) as out:
                self.assertEqual(main(["status", str(self.env.case)]), 20)
            self.assertEqual(json.loads(out.getvalue())["status"], "denied")
            self.assertEqual(err.getvalue().count("decision=denied"), 1)
            self.assertEqual((logger.handlers, logger.level), (handlers, level))
        with self.assertLogs("nexusmith.access") as events, self.assertRaisesRegex(
            Problem, "AUTHORITY_REQUIRED"
        ):
            access({})
        self.assertIn("decision=denied", events.output[-1])
