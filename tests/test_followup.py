"""Fictional data only. No live connector or model is required."""

import os
import unittest
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cryptography.fernet import Fernet
from pptx import Presentation
from pptx.util import Inches

from nexusmith.bridge import check_return, render_local, transfer
from nexusmith.brief import (
    ROOT,
    ROSTER,
    Problem,
    compute,
    decode,
    digest,
    encoded,
    load_roster,
)
from nexusmith.changes import source_holds
from nexusmith.inspection import inspect
from nexusmith.playbooks import GUIDES, playbook
from nexusmith.protection import model_access
from nexusmith.resources import PROVIDERS
from nexusmith.service import Service, request
from nexusmith.specialists import Host, assess
from nexusmith.workspace import Workspace
from tests.test_operations import command


class Followup(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.case = self.root / "case"
        self.w = Workspace(self.case)
        self.spec = decode((ROOT / "examples/maintenance.json").read_bytes())

    def start(self, *flags):
        path = self.root / "brief.json"
        path.write_bytes(encoded(self.spec))
        response = command(
            "run",
            path,
            "--customer",
            "sample",
            "--project",
            "pilot",
            "--mode",
            "Auto",
            "--out",
            self.case,
            *flags,
        )
        self.assertEqual(response["status"], "ok", response)
        return self.w.read()

    def receipt(self, provider, data, file="source.txt"):
        (self.w.inbox / file).write_bytes(data)
        return {
            "project_uid": self.w.read()["project_uid"],
            "provider": provider,
            "account": "test",
            "resource": "fixture",
            "scope": "internal",
            "version": "1",
            "retrieved_at": "2026-01-01T00:00:00+00:00",
            "valid_until": "2100-01-01T00:00:00+00:00",
            "bindings": {"line-1": "F-012"},
            "file": file,
            "digest": digest(data),
            "revoked": False,
        }

    def submit(self, receipt, *args):
        (self.w.inbox / "receipt.json").write_bytes(encoded(receipt))
        return command("receive", self.case, "receipt.json", *args)["result"]

    def finish_check(self, plan, observations):
        (self.w.inbox / "metadata.json").write_bytes(encoded({
            "id": plan["id"], "observations": observations,
        }))
        return command("source-check", self.case, "--finish", "metadata.json")["result"]

    def test_source_check_holds_until_a_complete_fresh_batch_after_restart(self):
        self.start()
        for provider in ("drive", "box", "github", "gitlab", "slack", "mail"):
            self.submit(self.receipt(provider, b"Approved text", provider + ".txt"))
        first = command("source-check", self.case, "--begin")["result"]
        self.assertEqual({r["provider"] for r in first["targets"]}, {"drive", "box", "github", "gitlab"})
        self.assertEqual({r["provider"] for r in first["manual_targets"]}, {"mail", "slack"})
        self.assertNotIn("Approved text", str(first))
        with self.assertRaisesRegex(Problem, "SOURCE_UNVERIFIED"):
            command("extract", self.case, "box.txt")
        plan = command("source-check", self.case, "--begin")["result"]
        rows = [dict(row, observed_at=datetime.now(UTC).isoformat(), status=200, version="1")
                for row in plan["targets"] + plan["manual_targets"]]
        for batch, records, code in (
            (first, rows, "INCOMPLETE_SOURCE_CHECK"),
            (plan, rows[:-1], "INCOMPLETE_SOURCE_CHECK"),
            (plan, rows[:4], "INCOMPLETE_SOURCE_CHECK"),
            (plan, [rows[0]] * 6, "SCOPE_DENIED"),
            (plan, [*rows[:-1], dict(rows[-1], project_uid="different")], "SCOPE_DENIED"),
            (plan, [*rows[:-1], dict(rows[-1], token="secret")], "INVALID_OBSERVATION"),
            (plan, [*rows[:-1], dict(rows[-1], observed_at="2020-01-01T00:00:00Z")], "STALE_NOTICE"),
        ):
            with self.assertRaisesRegex(Problem, code):
                self.finish_check(batch, records)
            self.assertEqual(len(source_holds(self.w, self.w.read())), 6)
        self.assertEqual(self.finish_check(plan, rows), {"checked": 6, "events": [], "held": []})
        with self.assertRaisesRegex(Problem, "INCOMPLETE_SOURCE_CHECK"):
            self.finish_check(plan, rows)
        self.assertEqual(len(self.w.read()["imports"]), 6)

    def test_new_version_must_postdate_last_successful_check(self):
        self.start()
        receipt = self.receipt("box", b"An approved quote")
        self.submit(receipt)
        plan = command("source-check", self.case, "--begin")["result"]
        seen = datetime.now(UTC).isoformat()
        self.finish_check(plan, [dict(plan["targets"][0], observed_at=seen, status=200, version="1")])
        self.assertTrue(self.submit(receipt)["reused"])
        with self.assertRaisesRegex(Problem, "STALE_SOURCE"):
            self.submit(dict(receipt, version="2", retrieved_at=seen))
        self.assertEqual(len(self.w.read()["imports"]), 1)

    def test_poll_success_never_lifts_a_prior_denial_or_version_hold(self):
        self.start()
        for provider in ("drive", "box", "github"):
            self.submit(self.receipt(provider, b"Restricted", provider + ".txt"))
        plan = command("source-check", self.case, "--begin")["result"]
        changed, denied, unavailable = plan["targets"]
        now = datetime.now(UTC).isoformat()
        result = self.finish_check(plan, [
            dict(changed, observed_at=now, status=200, version="2"),
            dict(denied, observed_at=now, status=403),
            dict(unavailable, observed_at=now, status=0),
        ])
        self.assertEqual([r["event"] for r in result["events"]], ["changed", "revoked", "unavailable"])
        self.assertTrue(all("REC-001" in r["affected"] for r in result["events"]))
        follow = command("source-check", self.case, "--begin")["result"]
        held = self.finish_check(follow, [
            dict(row, observed_at=datetime.now(UTC).isoformat(), status=200, version="1")
            for row in follow["targets"]
        ])
        self.assertEqual(held["held"], result["held"])
        self.assertEqual(len(held["held"]), 3)
        self.assertEqual(command("build", self.case)["status"], "needs_input")

    def test_interrupted_host_downloads_need_new_observation(self):
        self.start()
        for provider in set(PROVIDERS) - {"nexus-architect", "scalar"}:
            with self.subTest(provider=provider):
                receipt = self.receipt(provider, b"Approved fictional quote")
                first = self.submit(receipt)
                self.assertIn("proposal.pptx#REC-001", first["locations"]["REC-001"])
                self.assertTrue(self.submit(receipt, "--interrupted")["held"])
                self.assertTrue(source_holds(self.w, self.w.read()))
                with self.assertRaisesRegex(Problem, "FRESH_RECEIPT_REQUIRED"):
                    self.submit(receipt)
                with self.assertRaisesRegex(Problem, "FRESH_RECEIPT_REQUIRED"):
                    self.submit(dict(receipt, retrieved_at="2026-01-02T00:00:00+00:00"))
                receipt["retrieved_at"] = datetime.now(UTC).isoformat()
                self.assertEqual(self.submit(receipt)["ref"], first["ref"])
                self.assertTrue(self.submit(receipt)["reused"])
                self.assertFalse(source_holds(self.w, self.w.read()))
        self.assertEqual(len(self.w.read()["imports"]), 6)
        self.submit(dict(receipt, revoked=True))
        with self.assertRaisesRegex(Problem, "REAUTHORIZATION_REQUIRED"):
            self.submit(receipt)

    def test_retired_file_version_and_replay_stay_held_after_reauthorization(self):
        self.start()
        first = self.receipt("box", b"First line\nRetired note", "old.txt")
        self.submit(first)
        version = self.w.read()["content_rev"]
        second = self.receipt("box", b"First line\nUpdated note", "new.txt")
        second.update(version="2", retrieved_at="2026-02-01T00:00:00+00:00")
        self.submit(second)
        with self.assertRaisesRegex(Problem, "SUPERSEDED_SOURCE"):
            command("extract", self.case, "old.txt")
        with self.assertRaisesRegex(Problem, "SOURCE_UNVERIFIED"):
            self.w.read(version)
        with self.assertRaisesRegex(Problem, "STALE_SOURCE"):
            self.submit(dict(first, retrieved_at="2026-03-01T00:00:00+00:00"))
        self.assertTrue(command("extract", self.case, "new.txt")["fragments"])
        state = self.w.read()
        req = request(state, "resource.receive")
        self.w.transact(req, lambda *_: ({"result": "cached private output"}, False))
        notice = {k: first[k] for k in ("project_uid", "provider", "account", "resource")}
        self.submit(dict(notice, event="revoked", observed_at="2026-03-01T00:00:00+00:00"), "--notice")
        latest = dict(second, retrieved_at="2026-04-01T00:00:00+00:00")
        with self.assertRaisesRegex(Problem, "REAUTHORIZATION_REQUIRED"):
            self.submit(dict(latest, version="3"))
        with self.assertRaisesRegex(Problem, "FRESH_RECEIPT_REQUIRED"):
            self.submit(second, "--reauthorized")
        with self.assertRaisesRegex(Problem, "SOURCE_UNVERIFIED"):
            self.w.transact(req, None)
        self.assertTrue(self.submit(latest, "--reauthorized")["reauthorized"])
        self.assertTrue(command("extract", self.case, "new.txt")["fragments"])
        with self.assertRaisesRegex(Problem, "SOURCE_UNVERIFIED"):
            self.w.transact(req, None)
        self.assertFalse(self.w.read()["confirmations"])
        self.assertIsNone(self.w.read()["package"])

    def test_expired_same_version_requires_new_observation_and_preserves_review(self):
        self.start()
        first = self.receipt("box", b"Original")
        self.submit(first)
        replacement = self.receipt("box", b"Correction")
        replacement.update(version="2", retrieved_at="2026-01-02T00:00:00+00:00")
        prior = self.submit(replacement)

        def expire(state, _):
            item = next(iter(state["imports"].values()))
            item["valid_until"] = "2026-01-04T00:00:00+00:00"
            return {}, True

        self.w.transact(request(self.w.read(), "resource.receive"), expire)
        with self.assertRaisesRegex(Problem, "FRESH_RECEIPT_REQUIRED"):
            self.submit(dict(replacement, retrieved_at="2026-01-03T00:00:00+00:00"))
        fresh = dict(replacement, retrieved_at="2026-01-05T00:00:00+00:00")
        for changed in ({"scope": "customer"}, {"bindings": {"line-1": "CR-001"}}):
            with self.assertRaisesRegex(Problem, "FRESH_RECEIPT_REQUIRED"):
                self.submit(dict(fresh, **changed))
        restored = self.submit(fresh)
        self.assertTrue(restored["refreshed"])
        self.assertTrue(restored["held"])
        self.assertEqual(restored["ref"], prior["ref"])
        self.assertTrue(self.submit(fresh)["reused"])
        self.assertEqual(len(self.w.read()["imports"]), 1)
        self.assertEqual(next(iter(self.w.read()["imports"].values()))["pending_targets"], ["F-012"])

    def test_revocation_withholds_decision_details_and_change_previews(self):
        self.start()
        receipt = self.receipt("drive", b"Private input")
        self.submit(receipt)

        def mark(state, _):
            state["decisions"] = [{"ref": "DEC-001@1", "decision": "Sensitive marker"}]
            state["last_change"] = {"reason": "Sensitive marker"}
            state["objections"] = [{"id": "OBJ-001", "reason": "Sensitive marker", "resolved": False}]
            return {}, True

        self.w.transact(request(self.w.read(), "resource.receive"), mark)
        self.submit(dict(receipt, revoked=True))
        for operation in ("resume", "status"):
            result = command(operation, self.case)["result"]
            self.assertEqual(result["held_sources"], ["EXT-001@1"])
            self.assertNotIn(b"Sensitive marker", encoded(result))
            self.assertIsNone(result["bundle"])
            self.assertEqual(result["verdict"], "unknown")
        preview = command("preview", self.case, "F-012", "150000000", "--reason", "Check")
        self.assertEqual(preview["issues"][0]["code"], "SOURCE_UNVERIFIED")
        self.assertIsNone(preview["result"])
        self.assertFalse(self.w.read()["changes"])

    def test_extraction_rechecks_revocation_after_parsing_and_scopes_the_hold(self):
        self.start()
        first = self.receipt("drive", b"Restricted", "first.txt")
        second = self.receipt("box", b"Authorized", "second.txt")
        self.submit(first)
        self.submit(second)

        def race(*_):
            self.submit(dict(first, revoked=True))
            yield "line-1", "Restricted"

        with (
            patch("nexusmith.intake.fragments", side_effect=race),
            self.assertRaisesRegex(Problem, "SOURCE_UNVERIFIED"),
        ):
            command("extract", self.case, "first.txt")
        self.assertTrue(command("extract", self.case, "second.txt")["fragments"])
        with self.assertRaisesRegex(Problem, "SOURCE_UNVERIFIED"):
            command("extract", self.case, "FIRST.txt")

    def test_no_partial_export_or_forge_on_late_revocation(self):
        from nexusmith.protection import check_output

        self.start()
        receipt = self.receipt("github", b"Approved source")
        self.submit(receipt)
        self.assertEqual(command("build", self.case)["status"], "ok")
        target = self.root / "output"
        before = set(self.root.iterdir())
        checks = []

        def withdraw(workspace, state, permission):
            checks.append(permission)
            if len(checks) == 2:
                self.submit(dict(receipt, revoked=True))
            check_output(workspace, state, permission)

        with (
            patch("nexusmith.protection.check_output", side_effect=withdraw),
            self.assertRaisesRegex(Problem, "RECHECK_REQUIRED"),
        ):
            command("export", self.case, "--out", target)
        self.assertEqual(checks, ["export", "export"])
        self.assertEqual(set(self.root.iterdir()), before)
        with self.assertRaisesRegex(Problem, "RECHECK_REQUIRED"):
            command("forge", self.case, "--out", target)
        self.assertFalse(target.exists())

    def test_output_respects_existing_files_and_private_modes(self):
        self.start()
        target = self.root / "out"
        command("export", self.case, "--out", target)
        for item in [target, *target.iterdir()]:
            self.assertEqual(item.stat().st_mode & 0o077, 0)
        original = (target / "analysis.md").read_bytes()
        with self.assertRaisesRegex(Problem, "DIRECTORY_NOT_EMPTY"):
            command("export", self.case, "--out", target)
        self.assertEqual(original, (target / "analysis.md").read_bytes())

    def test_vault_refusal_during_ingest_does_not_leave_an_empty_file(self):
        key = Fernet(Fernet.generate_key())
        with patch("nexusmith.protection.cipher", return_value=key):
            self.start("--sealed", "--defer-build")
            with (
                patch.object(Workspace, "protect", side_effect=Problem("VAULT_KEY_REQUIRED")),
                self.assertRaisesRegex(Problem, "VAULT_KEY_REQUIRED"),
            ):
                command("ingest", self.case, self.root / "brief.json")
            self.assertFalse((self.w.inbox / "brief.json").exists())
            self.assertTrue(command("ingest", self.case, self.root / "brief.json")["protected"])

    def test_legacy_import_history_blocks_an_old_filename(self):
        self.start()
        first = self.receipt("gitlab", b"Version one", "v1.txt")
        self.submit(first)
        second = self.receipt("gitlab", b"Version two", "v2.txt")
        self.submit(dict(second, version="2", retrieved_at="2026-02-01T00:00:00+00:00"))

        def legacy(state, _):
            for item in state["imports"].values():
                item.pop("prior_copies")
            return {}, True

        self.w.transact(request(self.w.read(), "resource.receive"), legacy)
        with self.assertRaisesRegex(Problem, "SUPERSEDED_SOURCE"):
            command("extract", self.case, "v1.txt")

    def test_observations_compare_versions_and_reject_extra_data(self):
        self.start()
        for provider in ("drive", "box", "gitlab", "github"):
            ticket = self.receipt(provider, b"Initial quote", provider + ".txt")
            ref = self.submit(ticket)["ref"]
            scope = {k: ticket[k] for k in ("project_uid", "provider", "account", "resource")}
            row = dict(scope, status=200, version="1", observed_at="2026-01-02T00:00:00Z")
            before = self.w.history()
            self.assertEqual(self.submit(row, "--observe"), {"ref": ref, "reused": True, "held": False})
            self.assertEqual(self.w.history(), before)
            for change, code in (
                ({"project_uid": "other"}, "SCOPE_DENIED"),
                ({"account": "other"}, "INVALID_REFERENCE"),
                ({"secret": "forbidden"}, "INVALID_OBSERVATION"),
                ({"status": 403}, "INVALID_OBSERVATION"),
                ({"observed_at": "bad"}, "INVALID_NOTICE"),
                ({"observed_at": ticket["retrieved_at"]}, "STALE_NOTICE"),
            ):
                with self.assertRaisesRegex(Problem, code):
                    self.submit(dict(row, **change), "--observe")
            newer = dict(row, version="2")
            self.assertTrue(self.submit(newer, "--observe")["held"])
            self.assertTrue(self.submit(newer, "--observe")["reused"])
            self.assertTrue(self.submit(dict(row, observed_at="2026-01-03T00:00:00Z"), "--observe")["held"])
            with self.assertRaisesRegex(Problem, "STALE_SOURCE"):
                self.submit(dict(ticket, retrieved_at="2026-01-04T00:00:00Z"))

    def test_failed_metadata_requests_hold_without_opening_the_source(self):
        self.start()
        for status in (0, 401, 403, 404, 429, 503):
            ticket = self.receipt("drive", b"Quote", f"source-{status}.txt")
            ticket["resource"] = f"file-{status}"
            self.submit(ticket)
            (self.w.inbox / ticket["file"]).unlink()
            scope = {k: ticket[k] for k in ("project_uid", "provider", "account", "resource")}
            failed = dict(scope, status=status, observed_at="2026-01-02T00:00:00Z")
            result = self.submit(failed, "--observe")
            self.assertEqual(result["event"], "revoked" if status in (401, 403) else "unavailable")
            self.assertTrue(result["held"])
            self.assertTrue(self.submit(failed, "--observe")["reused"])
            ok = dict(failed, status=200, version="1", observed_at="2026-01-03T00:00:00Z")
            self.assertTrue(self.submit(ok, "--observe")["held"])
            if status in (401, 403):
                with self.assertRaisesRegex(Problem, "REAUTHORIZATION_REQUIRED"):
                    self.submit(dict(ticket, retrieved_at="2026-01-04T00:00:00Z"))

    def test_connector_notices_hold_without_reopening_revoked_content(self):
        self.start()
        for provider in ("drive", "box", "mail", "slack", "github", "gitlab"):
            receipt = self.receipt(provider, b"Initial quote", provider + ".txt")
            self.submit(receipt)
            identity = {k: receipt[k] for k in ("project_uid", "provider", "account", "resource")}
            notice = dict(identity, event="changed", version="2", observed_at="2026-01-02T00:00:00+00:00")
            with self.assertRaisesRegex(Problem, "SCOPE_DENIED"):
                self.submit(dict(notice, project_uid="wrong"), "--notice")
            with self.assertRaisesRegex(Problem, "INVALID_REFERENCE"):
                self.submit(dict(notice, account="wrong"), "--notice")
            with self.assertRaisesRegex(Problem, "INVALID_NOTICE"):
                self.submit(dict(notice, content="not allowed"), "--notice")
            change = self.submit(notice, "--notice")
            self.assertIn("REC-001", change["affected"])
            self.assertTrue(self.submit(notice, "--notice")["reused"])
            with self.assertRaisesRegex(Problem, "FRESH_RECEIPT_REQUIRED"):
                self.submit(receipt)
            unavailable = dict(identity, event="unavailable", observed_at="2026-01-03T00:00:00+00:00")
            self.submit(unavailable, "--notice")
            receipt["retrieved_at"] = "2026-01-04T00:00:00+00:00"
            with self.assertRaisesRegex(Problem, "STALE_SOURCE"):
                self.submit(receipt)
            receipt["version"] = "2"
            self.assertFalse(self.submit(receipt)["held"])
            with self.assertRaisesRegex(Problem, "STALE_NOTICE"):
                self.submit(notice, "--notice")
            (self.w.inbox / receipt["file"]).unlink()
            revoked = dict(identity, event="revoked", observed_at="2026-01-05T00:00:00+00:00")
            self.assertTrue(self.submit(revoked, "--notice")["held"])
            self.assertTrue(self.submit(revoked, "--notice")["reused"])
        self.assertEqual(len(source_holds(self.w, self.w.read())), 6)
        self.assertEqual(command("build", self.case)["status"], "needs_input")

    def test_later_events_during_revocation_require_a_new_grant_and_current_version(self):
        self.start()
        receipt = self.receipt("drive", b"Fictional offer")
        self.submit(receipt)
        identity = {k: receipt[k] for k in ("project_uid", "provider", "account", "resource")}
        for day, event in ((2, "revoked"), (4, "revoked"), (6, "changed"), (8, "unavailable")):
            observed = f"2026-01-{day:02}T00:00:00+00:00"
            notice = dict(identity, event=event, observed_at=observed)
            if event == "changed":
                notice["version"] = "2"
            self.assertTrue(self.submit(notice, "--notice")["held"])
            self.assertTrue(self.submit(notice, "--notice")["reused"])
            stale = dict(receipt, retrieved_at=f"2026-01-{day-1:02}T12:00:00+00:00")
            with self.assertRaisesRegex(Problem, "FRESH_RECEIPT_REQUIRED"):
                self.submit(stale, "--reauthorized")
            self.assertTrue(next(iter(self.w.read()["imports"].values()))["revoked"])
        fresh = dict(receipt, retrieved_at="2026-01-09T00:00:00+00:00")
        with self.assertRaisesRegex(Problem, "STALE_SOURCE"):
            self.submit(fresh, "--reauthorized")
        fresh["version"] = "2"
        with self.assertRaisesRegex(Problem, "REAUTHORIZATION_REQUIRED"):
            self.submit(fresh)
        self.assertFalse(self.submit(fresh, "--reauthorized")["held"])
        self.assertFalse(source_holds(self.w, self.w.read()))

    def test_architecture_holds_and_trace(self):
        self.start()
        finding = {"id": "UX-001", "title": "Slow retrieval", "location": "Checkout", "verification": "unverified"}

        def content():
            return encoded({"schema_version": 1, "findings": [finding]})

        receipt = self.receipt("nexus-architect", content(), "audit.json")
        receipt["bindings"] = {"UX-001": "F-012"}
        self.assertTrue(self.submit(receipt)["held"])
        self.assertEqual(command("build", self.case)["status"], "needs_input")
        finding["verification"] = "verified"
        receipt.update(version="2", retrieved_at="2026-02-01T00:00:00+00:00", digest=digest(content()))
        (self.w.inbox / "audit.json").write_bytes(content())
        change = self.submit(receipt)
        self.assertNotIn("UX-001", change["unconfirmed"])
        self.assertIn("REC-001", change["affected"])
        self.assertTrue(self.submit(receipt)["reused"])
        self.assertEqual(command("build", self.case)["status"], "ok")
        ledger = decode(self.w.files(self.w.read()["bundle"])["ledger.json"])
        self.assertEqual(ledger["citations"][0]["bindings"]["UX-001"], "F-012")
        self.assertEqual(ledger["citations"][0]["version"], "2")
        self.assertEqual(ledger["entries"]["REC-001"]["basis_refs"], ["CR-001@1"])
        data = encoded({"schema_version": 1, "findings": [finding], "withdrawn": ["UX-001"]})
        (self.w.inbox / "audit.json").write_bytes(data)
        receipt.update(version="3", retrieved_at="2026-03-01T00:00:00+00:00", digest=digest(data))
        self.assertTrue(self.submit(receipt)["held"])

    def test_external_correction_requires_review_of_changed_binding(self):
        self.start()
        first = self.receipt("drive", b"Annual quote: 120000000 JPY")
        self.submit(first)
        raw = b"Annual quote: 121000000 JPY"
        (self.w.inbox / "source.txt").write_bytes(raw)
        changed = dict(first, version="2", digest=digest(raw), retrieved_at="2026-02-01T00:00:00+00:00")
        response = self.submit(changed)
        self.assertEqual(response["pending_targets"], ["F-012"])
        self.assertTrue(self.submit(changed)["held"])
        self.assertIn("REC-001", response["affected"])
        self.assertEqual(command("build", self.case)["status"], "needs_input")
        self.submit(changed, "--interrupted")
        changed["retrieved_at"] = datetime.now(UTC).isoformat()
        self.assertTrue(self.submit(changed)["held"])
        proposed = command("preview", self.case, "F-012", "121000000", "--reason", "Verified quote")[
            "result"
        ]
        self.assertEqual(
            proposed["source_reviews"], [{"ref": response["ref"], "version": "2", "targets": ["F-012"]}]
        )
        self.assertTrue(source_holds(self.w, self.w.read()))
        key = proposed["change_id"]
        approval = Service(self.w, confirm=lambda *_: True).invoke(
            request(self.w.read(), "approval.record", challenge_id=key, response="approve")
        )
        self.assertEqual(approval["status"], "ok")
        self.assertEqual(command("apply", self.case, key)["status"], "ok")
        self.assertFalse(source_holds(self.w, self.w.read()))
        self.assertEqual(self.w.read()["brief"]["nodes"]["F-012"]["value"], "121000000")

    def test_forge_fixture_preserves_links_and_rejects_stale_values_and_bad_footers(self):
        fixture = ROOT.parent / "reports/integration-20261225/fixture.md"
        self.spec = decode(fixture.read_text().split("```json\n")[1].split("```")[0].encode())
        state = self.start("--profile", "technical")
        deck, links = transfer(state)
        figures = [slide["figures"][0] for slide in deck["slides"]]
        self.assertEqual(len(figures), 10)
        self.assertTrue(all(len(f["rows"]) >= 2 and len(f["headers"]) >= 3 for f in figures))
        self.assertEqual(figures[3]["headers"][1:3], ["Benefit", "Risk"])
        self.assertEqual([r[1] for r in figures[4]["rows"][:2]], ["510,000 JPY", "550,000 JPY"])
        self.assertEqual([len(t["rows"]) for t in figures[5:9]], [2, 2, 2, 2])
        self.assertEqual(len(links["bindings"]), 24)
        book = Presentation(BytesIO(render_local(deck)))

        def save():
            stream = BytesIO()
            book.save(stream)
            return stream.getvalue()

        slide = book.slides[6]
        table = slide.shapes[-1]
        footer = slide.shapes.add_textbox(Inches(12), Inches(7.1), Inches(0.5), Inches(0.25))
        footer.text = "7"
        original = save()
        checked = check_return(deck, original, links)
        self.assertFalse(checked["warnings"])
        self.assertEqual(len(checked["locations"]), 24)
        footer.text = "8"
        with self.assertRaisesRegex(Problem, "UNBOUND_CLAIM"):
            check_return(deck, save())
        footer.text = "7"
        footer.top = Inches(3)
        with self.assertRaisesRegex(Problem, "UNBOUND_CLAIM"):
            check_return(deck, save())
        footer.top = Inches(7.1)
        table.width = Inches(3)
        table.left = Inches(2)
        with self.assertRaisesRegex(Problem, "OUT_OF_BOUNDS"):
            check_return(deck, save())
        table.left = Inches(0.55)
        table.table.cell(1, 3).text = ""
        with self.assertRaisesRegex(Problem, "VALUE_MISMATCH"):
            check_return(deck, save())
        state["brief"]["nodes"]["F-003"].update(value="515000", source="Revised quote, line 3")
        state["versions"]["F-003"] += 1
        state["versions"]["CR-001"] += 1
        state["content_rev"] += 1
        revised, bindings = transfer(state)
        with self.assertRaisesRegex(Problem, "VALUE_MISMATCH"):
            check_return(revised, original)
        verified = check_return(revised, render_local(revised), bindings)
        updated = [row for row in verified["locations"] if row["ref"] == "F-003@2"]
        self.assertEqual(len(updated), 8)
        self.assertTrue(
            all(row["unit"] == "JPY" and row["source"] == "Revised quote, line 3" for row in updated)
        )

    def test_page_continuation_amount_and_note(self):
        self.start()
        (self.w.inbox / "table.pdf").write_bytes(b"synthetic-page-layout")
        lines = b"Item  Amount (thousand JPY)  Note\nA  1210  Net\n\fB  (1201)*  Rebate\n"
        with patch("nexusmith.reading.tool", side_effect=[b"Pages: 2", lines]):
            rows = command("extract", self.case, "table.pdf", "--offset", 2)["fragments"]
        cell = rows[0]["cells"][1]
        self.assertEqual(
            (cell["heading"], cell["unit"], cell["sign"], cell["scale"], cell["notes"]),
            ("Amount (thousand JPY)", "JPY", -1, 1000, ["Rebate"]),
        )
        self.assertTrue(rows[0]["continued_from_prior_page"])
        self.assertEqual(cell["header_locator"], "page-1/line-1")
        self.assertEqual(cell["locator"], "page-2/line-1/column-2")
        self.assertFalse(cell["calculation_allowed"])

    def test_catalog_and_legal_referral(self):
        with self.assertRaises(Problem):
            load_roster(b'{"O01":{},' + encoded(ROSTER)[1:])
        with self.assertRaisesRegex(Problem, "INVALID_ROSTER"):
            load_roster(encoded({k: v for k, v in ROSTER.items() if k != "Q01"}))
        with self.assertRaisesRegex(Problem, "UNDEFINED_ROLE"):
            load_roster(encoded(dict(ROSTER, O01=dict(ROSTER["O01"], check="Refer to B99."))))
        with patch.dict(GUIDES, {}, clear=True), self.assertRaisesRegex(Problem, "MISSING_PLAYBOOK"):
            playbook("D05")
        packet = {
            "run_id": "run", "input_digest": "hash", "role": {"role": "B07"}, "evidence": [{"ref": "F-001@1"}]
        }
        answer = {
            "run_id": "run",
            "input_digest": "hash",
            "finding": "Check the inspection requirement.",
            "concerns": [],
            "basis_refs": ["F-001@1"],
            "assumptions": [],
            "counterevidence": ["Inspection may be mandatory."],
            "open_questions": ["Which jurisdiction applies?"],
        }
        with self.assertRaises(Problem):
            assess(packet, answer)
        answer["counsel"] = {
            "clause": "7",
            "version": "v2",
            "ref": "F-001@1",
            "recipient": "in-house counsel",
            "question": "Does an inspection precede payment?",
        }
        self.assertEqual(assess(packet, answer)["counsel"]["clause"], "7")
        answer["counsel"]["ref"] = "F-002@1"
        with self.assertRaisesRegex(Problem, "COUNSEL_REFERRAL_REQUIRED"):
            assess(packet, answer)

    def test_editable_roadmap_and_return(self):
        self.spec["roadmap"] = [
            {"id": "M01", "name": "Pilot", "period": "Q1", "after": [], "basis": "F-012"},
            {"id": "M02", "name": "Cutover", "period": "Q2", "after": ["M01"], "basis": "CR-001"},
        ]
        state = self.start()
        files = self.w.files(state["bundle"])
        self.assertFalse(inspect(files, self.spec, compute(self.spec), 1))
        ledger = decode(files["ledger.json"])
        self.assertIn("proposal.pptx#milestone.M02", ledger["entries"]["CR-001"]["used_in"])
        deck, links = transfer(state)
        raw = render_local(deck)
        checked = check_return(deck, raw, links)
        self.assertEqual(len(checked["locations"]), len(links["bindings"]))
        self.assertFalse(checked["warnings"])
        self.assertEqual(checked["delivery"], "held")
        self.assertEqual(
            command("forge", self.case, "--out", self.root / "out", "--local")["delivery"], "held"
        )
        state["versions"]["F-012"] += 1
        with self.assertRaisesRegex(Problem, "VALUE_MISMATCH"):
            check_return(transfer(state)[0], raw)
        edited = Presentation(BytesIO(raw))
        edited.slides[0].shapes[-1].left = -1
        stream = BytesIO()
        edited.save(stream)
        with self.assertRaisesRegex(Problem, "OUT_OF_BOUNDS"):
            check_return(deck, stream.getvalue())
        self.spec["roadmap"][0]["after"] = ["M02"]
        with self.assertRaisesRegex(Problem, "INVALID_ROADMAP"):
            compute(self.spec)

    def test_sealed_identity_history_and_replay_keep_identifiers_private(self):
        with patch("nexusmith.protection.cipher", return_value=Fernet(Fernet.generate_key())):
            state = self.start("--sealed", "--defer-build")
            req = request(state, "resource.receive", operation_id="private-operation-001")
            response = self.w.transact(req, lambda *_: ({"ok": True}, True))
            self.assertEqual(self.w.transact(req, None), response)
            with self.assertRaisesRegex(Problem, "OPERATION_CONFLICT"):
                self.w.transact(dict(req, payload="changed"), None)
            with self.assertRaisesRegex(Problem, "SCOPE_DENIED"):
                self.w.transact(dict(req, customer_id="other"), None)
            item = command("history", self.case)["history"][-1]
            self.assertEqual((item["op"], item["intent"]), (req["operation_id"], digest(req)))
            raw = self.w.db.read_bytes()
            for marker in (state["project_uid"], item["op"], item["intent"], digest("sample"),
                           digest("pilot"), digest(state["purpose"])):
                self.assertNotIn(marker.encode(), raw)
        with (
            patch("nexusmith.protection.cipher", side_effect=Problem("VAULT_KEY_REQUIRED")),
            self.assertRaisesRegex(Problem, "VAULT_KEY_REQUIRED"),
        ):
            self.w.history()

    def test_legacy_sealed_case_remains_readable_and_writable_without_migration(self):
        with patch("nexusmith.protection.cipher", return_value=Fernet(Fernet.generate_key())):
            state = self.start("--sealed", "--defer-build")
            with self.w.connect() as db:
                db.execute("PRAGMA user_version=2")
                db.execute("UPDATE identity SET uid=?, customer=?, project=?, purpose=?",
                           (state["project_uid"], digest("sample"), digest("pilot"), digest(state["purpose"])))
                for row in db.execute("SELECT seq,intent FROM log").fetchall():
                    op, intent = self.w.unpack(row["intent"])
                    db.execute("UPDATE log SET op=?,intent=? WHERE seq=?", (op, intent, row["seq"]))
            req = request(state, "resource.receive")
            response = self.w.transact(req, lambda *_: ({"legacy": True}, True))
            self.assertEqual(self.w.transact(req, None), response)
            self.assertEqual(self.w.history()[-1]["op"], req["operation_id"])
            self.assertTrue(self.w.sealed)
            self.assertFalse(self.w.private_metadata)

    def test_retention_checks_keep_paths_private_and_detect_leftovers(self):
        self.case.mkdir(mode=0o700)
        with self.assertRaisesRegex(Problem, "EMPTY_RETENTION_BASELINE"):
            command("retention-audit", self.case, "--deadline", "2025-01-01T00:00:00Z")
        copy = self.case / "private-marker"
        copy.mkdir()
        with self.assertRaisesRegex(Problem, "INVALID_RETENTION_DEADLINE"):
            command("retention-audit", self.case, "--deadline", "2025-01-01")
        initial = command("retention-audit", self.case, "--deadline", "2025-01-01T00:00:00Z")
        self.assertTrue(initial["overdue"])
        self.assertNotIn("private-marker", str(initial))
        self.assertNotIn(str(self.case), str(initial))
        record = self.root / "baseline.json"
        record.write_bytes(encoded(initial))
        with self.assertRaisesRegex(Problem, "INVALID_RETENTION_BASELINE"):
            command("retention-audit", self.root, "--baseline", record)
        copy.rmdir()
        link = self.case / ".cache"
        link.symlink_to(copy)
        args = ("retention-audit", self.case, "--baseline", record)
        self.assertFalse(command(*args)["empty"])
        link.unlink()
        check = command(*args)
        self.assertTrue(check["empty"])
        self.assertFalse(check["physical_erasure_verified"])
        self.case.chmod(0o755)
        with self.assertRaisesRegex(Problem, "PRIVATE_DIRECTORY_REQUIRED"):
            command(*args)

    def test_retention_requires_consistent_inventory_before_recheck(self):
        self.case.mkdir(mode=0o700)
        copy = self.case / "private"
        copy.write_text("Synthetic record")
        record = self.root / "baseline.json"
        first = command("retention-audit", self.case, "--deadline", "2025-01-01T00:00:00Z")
        copy.unlink()
        args = ("retention-audit", self.case, "--baseline", record)
        for change in (
            {"empty": True}, {"physical_erasure_verified": True}, {"entries": True},
            {"observed_at": "2099-01-01T00:00:00Z"}, {"observed_at": "2024-10-03"},
            {"observed_at": None}, {"overdue": False}, {"overdue": 1},
        ):
            with self.subTest(change=change), self.assertRaisesRegex(Problem, "INVALID_RETENTION_BASELINE"):
                record.write_bytes(encoded(dict(first, **change)))
                command(*args)
        # An inventory can predate a deadline that has passed by the time of recheck.
        record.write_bytes(encoded(dict(first, observed_at="2024-12-31T12:00:00+09:00", overdue=False)))
        check = command(*args)
        self.assertTrue(check["empty"])
        self.assertFalse(check["physical_erasure_verified"])

    def test_key_withdrawal_blocks_reads_in_the_same_host(self):
        from shutil import copytree
        from subprocess import CompletedProcess, TimeoutExpired

        reference = "op://API Key/nexusmith-test/credential"
        key = Fernet.generate_key()
        with (
            patch.dict(os.environ, NEXUSMITH_KEY_REF=reference),
            patch(
                "nexusmith.protection.subprocess.run", return_value=CompletedProcess([], 0, stdout=key)
            ) as fetch,
        ):
            self.start("--sealed")
            source = self.root / "original.txt"
            source.write_text("private fictional source")
            command("ingest", self.case, source)
            self.assertIsNotNone(self.w.read()["bundle"])
            backup = copytree(self.case, self.root / "backup")
            destination = self.root / "plaintext"
            fetch.side_effect = TimeoutExpired("op", 25)
            for case in (self.case, backup):
                for action in ("history", "resume", "verify", "build", "package", "export"):
                    flags = ("--out", destination) if action == "export" else ()
                    with self.subTest(action=action, backup=case == backup), (
                        self.assertRaisesRegex(Problem, "VAULT_KEY_REQUIRED")
                    ):
                        command(action, case, *flags)
                    self.assertFalse(destination.exists())
            fetch.side_effect = None
            self.assertEqual(command("verify", backup)["status"], "ok")

    def test_live_policy_only_narrows_permission(self):
        policy = self.root / "policy.json"
        rule = {
            "project": "pilot",
            "customer": "sample",
            "purpose": "internal_analysis",
            "audience": "internal",
            "host": "codex",
            "model": "demo",
            "endpoint": "default",
            "roles": ["B04"],
            "scopes": ["internal"],
        }
        policy.write_bytes(encoded([rule]))
        state = self.start("--model-policy", policy)
        with patch.dict("os.environ", {"OPENAI_BASE_URL": "default"}):
            model_access(state, Host("codex", "demo"), "B04")
            policy.write_bytes(encoded([dict(rule, model="other")]))
            for name in ("demo", "other"):
                with self.assertRaisesRegex(Problem, "MODEL_SCOPE_DENIED"):
                    model_access(self.w.read(), Host("codex", name), "B04")
            policy.unlink()
            with self.assertRaisesRegex(Problem, "MODEL_SCOPE_DENIED"):
                model_access(self.w.read(), Host("codex", "demo"), "B04")

    def test_screen_identifiers_and_combinations(self):
        path = self.root / "candidate.json"

        def check(text):
            path.write_bytes(
                encoded(
                    {"procedure": text, "identifiers": ["Example Inc"], "combinations": [["north", "hotel"]]}
                )
            )
            return command("knowledge-screen", path)

        self.assertEqual(check("EXAMPLE-inc 21")["flags"], ["known_identifier", "number_or_address"])
        self.assertEqual(check("Ｅｘａｍｐｌｅ　ＩＮＣ")["flags"], ["known_identifier"])
        self.assertEqual(check("Hotel in the north")["flags"], ["identifying_combination"])
        for text in ("See ｈｔｔｐｓ ： ／／ host", "Plan Ⅳ", "Item ⑴", "ＷＷＷ．example.org"):
            self.assertEqual(check(text)["flags"], ["number_or_address"])
        with self.assertRaisesRegex(Problem, "INVALID_SCREENING_INPUT"):
            check("Example\u200bInc")
        for group in (["---", "hotel"], ["HOTEL", "H.o.t.e.l"]):
            path.write_bytes(encoded({"procedure": "A check", "identifiers": ["Name"], "combinations": [group]}))
            with self.assertRaisesRegex(Problem, "INVALID_SCREENING_INPUT"):
                command("knowledge-screen", path)
        self.assertEqual(check("Contact owner\uff20site")["flags"], ["number_or_address"])
        pack = self.root / "review"
        command("knowledge-screen", path, "--review-pack", pack)
        self.assertFalse(pack.exists())
        result = check("Reconcile the proposal with the invoice.")
        self.assertEqual(result["next"], "independent_review")
        self.assertFalse(result["approved"])
        command("knowledge-screen", path, "--review-pack", pack)
        raw = (pack / "review.json").read_bytes()
        self.assertNotIn(b"Example Inc", raw)
        self.assertNotIn(b"north", raw)
        row = decode(raw)
        self.assertEqual(row["procedure_digest"], result["procedure_digest"])
        self.assertIsNone(row["reviewer"])
        self.assertIsNone(row["combinations_checked"])
        form = pack / "review.json"
        args = ("knowledge-screen", path, "--review", form, "--owner", "writer")
        with self.assertRaisesRegex(Problem, "INCOMPLETE_KNOWLEDGE_REVIEW"):
            command(*args)
        row.update(
            reviewer="Writer",
            names_checked=True,
            numbers_checked=True,
            identifiers_checked=True,
            combinations_checked=True,
            findings=[],
        )
        form.write_bytes(encoded(row))
        with self.assertRaisesRegex(Problem, "SELF_REVIEW_DENIED"):
            command(*args)
        row.update(reviewer="other", findings=["Private finding"])
        form.write_bytes(encoded(row))
        held = command(*args)
        self.assertEqual(held["next"], "redact")
        self.assertNotIn("Private finding", str(held))
        decisions = self.root / "decisions"
        with self.assertRaisesRegex(Problem, "KNOWLEDGE_REVIEW_REQUIRED"):
            command(*args, "--approval-pack", decisions)
        self.assertFalse(decisions.exists())
        row.update(findings=[])
        form.write_bytes(encoded(row))
        screened = command(*args)
        self.assertFalse(screened["approved"])
        self.assertEqual(screened["next"], "approval_required")
        command(*args, "--approval-pack", decisions)
        form2 = decisions / "approval.json"
        template = decode(form2.read_bytes())
        self.assertIsNone(template["decision"])
        for private in ("Example Inc", "north", "writer", "other"):
            self.assertNotIn(private, str(template))
        review = (*args, "--approval", form2)
        with self.assertRaisesRegex(Problem, "INCOMPLETE_KNOWLEDGE_APPROVAL"):
            command(*review)
        allowed = dict(template, decision="approve", approver="independent", ref="rule@1",
                       scope="sales", expires=4102444800)
        for overrides, code in (
            ({"approver": "ＯＴＨＥＲ"}, "SELF_APPROVAL_DENIED"),
            ({"approver": "Wri.ter"}, "SELF_APPROVAL_DENIED"),
            ({"expires": 0}, "INVALID_KNOWLEDGE_SCOPE"),
            ({"ref": "rule"}, "INVALID_KNOWLEDGE_SCOPE"),
            ({"review_digest": "old"}, "STALE_KNOWLEDGE_APPROVAL"),
        ):
            form2.write_bytes(encoded(dict(allowed, **overrides)))
            with self.assertRaisesRegex(Problem, code):
                command(*review)
        form2.write_bytes(encoded(dict(template, decision="reject", approver="independent")))
        self.assertEqual(command(*review)["next"], "rejected")
        form2.write_bytes(encoded(allowed))
        self.assertFalse(command(*review)["approved"])
        self.assertEqual(command(*review)["next"], "signed_grant_required")
        with self.assertRaisesRegex(Problem, "STALE_KNOWLEDGE_APPROVAL"):
            command(*review, "--owner", "new author")
        check("Changed procedure")
        with self.assertRaisesRegex(Problem, "STALE_KNOWLEDGE_REVIEW"):
            command(*args)

    def test_both_hosts_cover_every_role_without_implicit_human_scores(self):
        path = ROOT.parent / "reports/acceptance-20261225/trials.json"
        result = command("scorecard", path)
        self.assertEqual(result["sessions"], 176)
        self.assertEqual(result["untested"], [])
        # Derive coverage from the original prompt fingerprints, independently of
        # the scorecard's guide-version filter. Old answers remain valid history.
        from nexusmith.evaluation import assignment

        rows = decode(path.read_bytes())["benchmark_trials"]
        prompts = {role: digest(assignment(role)[1]) for role in ROSTER}
        current = [r for r in rows if r["prompt"] == prompts[r["role"]]]
        self.assertCountEqual(
            [r["role"] for r in current],
            ["C05", "D09", "S01", "S05", "U01", "U04", "D09"] * 2,
        )
        self.assertEqual(result["current_sessions"], len(current))
        revised = ROSTER.keys() - {r["role"] for r in current}
        self.assertEqual(
            result["missing_host_coverage"],
            {role: ["claude", "codex"] for role in revised},
        )
        self.assertEqual(result["passed"], [])
        self.assertEqual(len(result["unrated"]), 83)
        for role in ROSTER:
            self.assertEqual({r["host"] for r in rows if r["role"] == role}, {"codex", "claude"})

    def test_revoked_policy_blocks_dispatch_after_reservation(self):
        from nexusmith.parallel import Coordinator
        from tests.test_parallel import RecordingHost

        policy = self.root / "policy.json"
        rule = {
            "project": "pilot",
            "customer": "sample",
            "purpose": "internal_analysis",
            "audience": "internal",
            "host": "test",
            "model": "fixture",
            "endpoint": "default",
            "roles": list(ROSTER),
            "scopes": ["internal"],
        }
        policy.write_bytes(encoded([rule]))
        self.start("--model-policy", policy, "--defer-build")
        host = RecordingHost()
        original = self.w.transact

        def revoke(req, operation):
            saved = original(req, operation)
            if req["action"] == "task.run":
                policy.write_bytes(encoded([]))
            return saved

        with (
            patch.dict("os.environ", {"ANTHROPIC_BASE_URL": "default"}),
            patch.object(self.w, "transact", revoke),
        ):
            outcome = Coordinator(self.w, host, jobs=1).execute()
            self.assertNotEqual(outcome["status"], "ok")
            self.assertFalse(host.calls)
            retried = Coordinator(self.w, host, jobs=1, retry_failed=True).execute()
            self.assertNotEqual(retried["status"], "ok")
            self.assertFalse(host.calls)

    def test_sealed_marker_stays_out_of_denials_logs_and_other_cases(self):
        from nexusmith.parallel import Coordinator
        from tests.test_parallel import RecordingHost

        marker = "DEMO-CUSTOMER-ONLY-9125"
        self.spec["title"] = marker
        with patch("nexusmith.protection.cipher", return_value=Fernet(Fernet.generate_key())):
            self.start("--sealed", "--defer-build")
            host = RecordingHost()
            with self.assertNoLogs("nexusmith", level="INFO"):
                response = Coordinator(self.w, host, jobs=1).execute()
            self.assertFalse(host.calls)
            self.assertNotIn(marker.encode(), encoded(response["issues"]))
            for path in self.case.rglob("*"):
                if path.is_file():
                    self.assertNotIn(marker.encode(), path.read_bytes())
        separate = self.root / "independent"
        command("demo", "--out", separate)
        self.assertNotIn(marker.encode(), encoded(Workspace(separate).read()))
        for path in separate.rglob("*"):
            if path.is_file():
                self.assertNotIn(marker.encode(), path.read_bytes())

    def test_evaluation_resumes_and_masks_hosts(self):
        out = self.root / "campaign"

        def run(model="fictional"):
            return command(
                "benchmark-suite",
                "--host",
                "codex",
                "--model",
                model,
                "--roles",
                "A01",
                "Q01",
                "--max-runs",
                "1",
                "--out",
                out,
                *(["--resume"] if out.exists() else []),
            )

        answer = {
            "finding": "Insufficient data",
            "refs": ["F-001"],
            "counterexample": "Manual queue",
            "missing": "Timings",
            "escalation": "Confirm with owner",
        }
        with (
            patch.object(Host, "check"),
            patch.object(Host, "structured", return_value=(answer, {})) as fake,
        ):
            self.assertEqual(run()["remaining"], 1)
            with self.assertRaisesRegex(Problem, "PLAN_MISMATCH"):
                run("different")
            self.assertEqual(run()["remaining"], 0)
            self.assertEqual(run()["launched"], 0)
            self.assertEqual(fake.call_count, 2)
        pack = self.root / "pack"
        result = command("scorecard", *sorted(out.glob("*/trial-*.json")), "--review-pack", pack)
        self.assertEqual(result["missing_host_coverage"]["A01"], ["claude"])
        self.assertFalse(result["passed"])
        self.assertNotIn(b"codex", (pack / "answers.json").read_bytes())
        self.assertEqual(len(decode((pack / "ratings.json").read_bytes())), 2)

    def test_scan_and_runtime_matrix_must_match_candidate(self):
        root = ROOT.parent
        folder = self.root / "candidate"
        sha = command("candidate", root, "--out", folder)["sha256"]
        bom = decode((folder / "sbom.cdx.json").read_bytes())
        self.assertTrue(all(c["purl"].startswith("pkg:pypi/") for c in bom["components"]))
        hosts = ["codex@1/test/python3.11", "claude@2/test/python3.11"]
        scan = {
            "sha256": sha,
            "database_version": "test",
            "report": "fixture",
            "scan_complete": True,
            "licenses_ok": False,
            "origin_verified": False,
            "content_clean": False,
            "findings": [],
        }
        rows = [
            {"host": h, "old_case": "old", "action": a, "sha256": sha, "proof": "fixture", "passed": True}
            for h in hosts
            for a in ("install", "upgrade", "recover", "rollback")
        ]
        path = self.root / "evidence.json"
        path.write_bytes(encoded({"hosts": hosts, "old_cases": ["old"], "sha256": sha, "scan": scan, "runs": rows}))
        checked = self.root / "checked"
        verified = command("candidate", root, "--out", checked, "--evidence", path)
        self.assertNotIn("incomplete compatibility matrix", verified["blockers"])
        self.assertEqual(verified["distribution"], "held")
        self.assertTrue(command("candidate", root, "--check", checked, "--evidence", path)["checked"])
        rows[0]["sha256"] = "mismatch"
        path.write_bytes(encoded({"hosts": hosts, "old_cases": ["old"], "sha256": sha, "scan": scan, "runs": rows}))
        with self.assertRaisesRegex(Problem, "CANDIDATE_MISMATCH"):
            command("candidate", root, "--check", checked, "--evidence", path)
