"""Manually registered fictional messages never require a live connector."""

import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from nexusmith.brief import Problem, digest, encoded
from nexusmith.changes import source_holds
from tests.fictional_controls import create, submit
from tests.test_operations import command


def now():
    return datetime.now(UTC).isoformat()


class ManualRecheck(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.workspace = create(
            Path(directory.name) / "case", "sample", "renewal", "--defer-build"
        )

    def register(self, provider):
        data = b"Fictional private quote"
        file = provider + ".txt"
        (self.workspace.inbox / file).write_bytes(data)
        receipt = {
            "project_uid": self.workspace.read()["project_uid"],
            "provider": provider,
            "account": "sample",
            "resource": "message",
            "file": file,
            "version": "1",
            "retrieved_at": (datetime.now(UTC) - timedelta(days=1)).isoformat(),
            "valid_until": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
            "scope": "internal",
            "bindings": {"line-1": "F-012"},
            "digest": digest(data),
            "revoked": False,
        }
        return receipt, submit(self.workspace, receipt)["ref"]

    def finish(self, plan, rows):
        (self.workspace.inbox / "batch.json").write_bytes(
            encoded({"id": plan["id"], "observations": rows})
        )
        return command("source-check", self.workspace.root, "--finish", "batch.json")[
            "result"
        ]

    def test_manual_only_denial_requires_a_new_grant(self):
        mail, ref = self.register("mail")
        plan = command("source-check", self.workspace.root, "--begin")["result"]
        self.assertEqual(plan["targets"], [])
        (target,) = plan["manual_targets"]
        self.assertEqual(
            target,
            {
                key: mail[key]
                for key in ("project_uid", "provider", "account", "resource")
            },
        )
        self.assertNotIn("Fictional private quote", str(plan))
        self.assertEqual(source_holds(self.workspace, self.workspace.read()), [ref])
        with self.assertRaisesRegex(Problem, "SOURCE_CHECK_PENDING"):
            submit(self.workspace, mail)
        with self.assertRaisesRegex(Problem, "INCOMPLETE_SOURCE_CHECK"):
            self.finish(plan, [])
        revoked = self.finish(plan, [dict(target, status=403, observed_at=now())])
        self.assertEqual(revoked["events"][0]["event"], "revoked")
        self.assertEqual(revoked["held"], [ref])
        success = dict(target, status=200, version="1", observed_at=now())
        self.assertTrue(submit(self.workspace, success, "--observe")["held"])
        with self.assertRaisesRegex(Problem, "REAUTHORIZATION_REQUIRED"):
            submit(self.workspace, dict(mail, retrieved_at=now()))
        restored = submit(
            self.workspace, dict(mail, retrieved_at=now()), "--reauthorized"
        )
        self.assertEqual(restored["ref"], ref)
        self.assertFalse(restored["held"])
        self.assertEqual(source_holds(self.workspace, self.workspace.read()), [])

    def test_manual_lookup_rejects_bad_scope_and_preserves_a_failure(self):
        slack, ref = self.register("slack")
        target = {
            k: slack[k] for k in ("project_uid", "provider", "account", "resource")
        }
        failed = dict(target, status=404, observed_at=now())
        for change, code in (
            ({"project_uid": "other"}, "SCOPE_DENIED"),
            ({"account": "other"}, "INVALID_REFERENCE"),
            ({"body": "forbidden"}, "INVALID_OBSERVATION"),
            ({"observed_at": slack["retrieved_at"]}, "STALE_NOTICE"),
        ):
            with self.assertRaisesRegex(Problem, code):
                submit(self.workspace, dict(failed, **change), "--observe")
        failure = submit(self.workspace, failed, "--observe")
        self.assertEqual(failure["event"], "unavailable")
        self.assertTrue(failure["held"])
        plan = command("source-check", self.workspace.root, "--begin")["result"]
        self.assertEqual(plan["manual_targets"], [target])
        checked = self.finish(
            plan, [dict(target, status=200, version="1", observed_at=now())]
        )
        self.assertEqual(checked, {"checked": 1, "events": [], "held": [ref]})
        self.assertTrue(
            submit(self.workspace, dict(slack, retrieved_at=now()))["resumed"]
        )

    def test_individual_recheck_while_held_requires_a_later_receipt(self):
        for provider in ("drive", "box", "github", "gitlab", "mail", "slack"):
            with self.subTest(provider=provider):
                receipt, ref = self.register(provider)
                target = {
                    k: receipt[k] for k in ("project_uid", "provider", "account", "resource")
                }
                for status in (403, 404):
                    failed = dict(target, status=status, observed_at=now())
                    self.assertTrue(submit(self.workspace, failed, "--observe")["held"])
                    before = now()
                    check = dict(target, status=200, version="1", observed_at=now())
                    self.assertTrue(submit(self.workspace, check, "--observe")["held"])
                    flags = ("--reauthorized",) if status == 403 else ()
                    for stamp in (before, check["observed_at"]):
                        with self.assertRaisesRegex(Problem, "FRESH_RECEIPT_REQUIRED"):
                            submit(self.workspace, dict(receipt, retrieved_at=stamp), *flags)
                    self.assertEqual(source_holds(self.workspace, self.workspace.read()), [ref])
                    fresh = dict(receipt, retrieved_at=now())
                    result = submit(self.workspace, fresh, *flags)
                    self.assertEqual(result["ref"], ref)
                    self.assertFalse(result["held"])
                    self.assertTrue(submit(self.workspace, fresh)["reused"])
        self.assertEqual(len(self.workspace.read()["imports"]), 6)
        self.assertEqual(source_holds(self.workspace, self.workspace.read()), [])
