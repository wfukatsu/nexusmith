"""Offline synthetic tests for source holds, replay protection, edits and recovery."""

import json
import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from nexusmith.brief import ROOT, Problem, decode, digest, encoded
from nexusmith.changes import source_holds
from nexusmith.intake import extract
from nexusmith.service import Service, request
from nexusmith.workspace import Workspace
from tests.test_operations import command


class HeldSources(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        os.chmod(self.root, 0o700)

    def create_case(self, name="case", mode="Auto"):
        folder = self.root / name
        res = command(
            "run",
            ROOT / "examples/maintenance.json",
            "--customer",
            "synthetic-client",
            "--project",
            name,
            "--mode",
            mode,
            "--out",
            folder,
        )
        self.assertEqual(res["status"], "ok", res)
        return Workspace(folder)

    def receive(self, ws, receipt, *flags):
        (ws.inbox / "receipt.json").write_bytes(encoded(receipt))
        return command("receive", ws.root, "receipt.json", *flags)

    def external_receipt(self, ws, filename, payload, *, provider="gitlab", version="1", retrieved_at=None, valid_until=None):
        (ws.inbox / filename).write_bytes(payload)
        now = datetime.now(UTC)
        return {
            "project_uid": ws.read()["project_uid"],
            "provider": provider,
            "account": "synthetic-account",
            "resource": "synthetic-resource",
            "file": filename,
            "version": version,
            "retrieved_at": (retrieved_at or (now - timedelta(minutes=10))).isoformat(),
            "valid_until": (valid_until or (now + timedelta(hours=1))).isoformat(),
            "scope": "internal",
            "bindings": {"line-1": "F-012"},
            "digest": digest(payload),
            "revoked": False,
        }

    def attach_slide(self, svc, ws, name="slide.json", value="before"):
        path = ws.inbox / name
        path.write_text(json.dumps({"title": value, "other": "manual"}))
        version = digest(path.read_bytes())
        state = ws.read()
        reply = svc.invoke(
            request(
                state,
                "artifact.attach",
                resource_key={"project_uid": state["project_uid"], "name": name},
                current_version=version,
                proposed_bindings=[{"element": "title", "ref": f"E-003@{state['versions']['E-003']}"}],
            )
        )
        return reply, version

    def preview_edit(self, svc, ws, artifact_ref, version):
        state = ws.read()
        return svc.invoke(
            request(
                state,
                "artifact.preview",
                artifact_ref=artifact_ref,
                expected_version=version,
                bindings=[{"element": "title", "ref": f"E-003@{state['versions']['E-003']}"}],
            )
        )

    def test_revoked_and_expired_external_source_blocks_edits_confirm_and_recovers(self):
        ws = self.create_case("revoked-edits")
        svc = Service(ws, confirm=lambda *_: True)
        quote_payload = json.dumps({"secret_note": "SYNTHETIC_REVOKED_ONLY", "annual_cost": "120000000"}).encode()
        rcpt = self.external_receipt(ws, "quote.json", quote_payload)
        self.assertEqual(self.receive(ws, rcpt)["status"], "ok")

        attached, version = self.attach_slide(svc, ws)
        self.assertEqual(attached["status"], "ok", attached)
        art_ref = attached["result"]["artifact_ref"]
        previewed = self.preview_edit(svc, ws, art_ref, version)
        self.assertEqual(previewed["status"], "ok", previewed)
        edit_ref = previewed["result"]["edit_plan_ref"]

        # Tamper inbox file without bumping content_rev to test same-rev edit approval/apply denial.
        (ws.inbox / "quote.json").write_bytes(b'{"tampered": "yes"}')
        self.assertEqual(source_holds(ws, ws.read()), ["EXT-001@1"])
        for action_reply in (
            svc.invoke(request(ws.read(), "approval.record", challenge_id=edit_ref, response="approve")),
            svc.invoke(
                request(
                    ws.read(),
                    "artifact.apply",
                    operation_id=previewed["result"]["proposed_operation_id"],
                    edit_plan_ref=edit_ref,
                    expected_version=version,
                    intent_digest=previewed["result"]["intent_digest"],
                    approval_refs=["APR-001@1"],
                )
            ),
            svc.invoke(
                request(
                    ws.read(),
                    "artifact.confirm_merge",
                    edit_plan_ref=edit_ref,
                    approval_refs=["APR-001@1"],
                    base_ref=art_ref,
                    merged_version=version,
                    keep=["title"],
                    decisions=[],
                )
            ),
        ):
            self.assertEqual(action_reply["status"], "denied", action_reply)
            self.assertEqual(action_reply["issues"][0]["code"], "SOURCE_UNVERIFIED")

        # Restore file, then formally revoke the external source.
        (ws.inbox / "quote.json").write_bytes(quote_payload)
        rev_rcpt = {k: rcpt[k] for k in ("project_uid", "provider", "account", "resource")}
        rev_rcpt["revoked"] = True
        self.assertTrue(self.receive(ws, rev_rcpt)["result"]["revoked"])
        self.assertEqual(source_holds(ws, ws.read()), ["EXT-001@1"])

        # Attachment of both the revoked source file and an ordinary artifact is denied.
        state = ws.read()
        att_revoked = svc.invoke(
            request(
                state,
                "artifact.attach",
                resource_key={"project_uid": state["project_uid"], "name": "quote.json"},
                current_version=digest(quote_payload),
                proposed_bindings=[{"element": "annual_cost", "ref": "F-012@1"}],
            )
        )
        self.assertEqual(att_revoked["status"], "denied")
        self.assertEqual(att_revoked["issues"][0]["code"], "SOURCE_UNVERIFIED")

        att_other, _ = self.attach_slide(svc, ws, name="other.json")
        self.assertEqual(att_other["status"], "denied")
        self.assertEqual(att_other["issues"][0]["code"], "SOURCE_UNVERIFIED")

        prev_blocked = self.preview_edit(svc, ws, art_ref, version)
        self.assertEqual(prev_blocked["status"], "denied")
        self.assertEqual(prev_blocked["issues"][0]["code"], "SOURCE_UNVERIFIED")

        for gate_name in ("question", "plan"):
            gate_reply = svc.invoke(request(ws.read(), "approval.record", challenge_id=gate_name, response="approve"))
            self.assertIn(gate_reply["status"], ("denied", "needs_input"))
            if gate_name == "question":
                self.assertEqual(gate_reply["issues"][0]["code"], "SOURCE_UNVERIFIED")

        stale_edt_approve = svc.invoke(
            request(ws.read(), "approval.record", challenge_id=edit_ref, response="approve")
        )
        self.assertEqual(stale_edt_approve["status"], "conflict")
        self.assertEqual(stale_edt_approve["issues"][0]["code"], "STALE_REVISION")

        # Legitimate recovery: reauthorize with a fresh receipt, then edit workflow succeeds.
        renewed = dict(rcpt, retrieved_at=datetime.now(UTC).isoformat())
        self.assertTrue(self.receive(ws, renewed, "--reauthorized")["result"]["reauthorized"])
        self.assertFalse(source_holds(ws, ws.read()))

        fresh_prev = self.preview_edit(svc, ws, art_ref, version)
        self.assertEqual(fresh_prev["status"], "ok", fresh_prev)
        fresh_apr = svc.invoke(
            request(ws.read(), "approval.record", challenge_id=fresh_prev["result"]["edit_plan_ref"], response="approve")
        )
        self.assertEqual(fresh_apr["status"], "ok", fresh_apr)
        applied = svc.invoke(
            request(
                ws.read(),
                "artifact.apply",
                operation_id=fresh_prev["result"]["proposed_operation_id"],
                edit_plan_ref=fresh_prev["result"]["edit_plan_ref"],
                expected_version=version,
                intent_digest=fresh_prev["result"]["intent_digest"],
                approval_refs=[fresh_apr["result"]["approval_ref"]],
            )
        )
        self.assertEqual(applied["status"], "ok", applied)
        updated = decode((ws.root / applied["result"]["directory"] / "slide.json").read_bytes())
        self.assertEqual(updated["title"], "600,000,000 JPY")

    def test_changed_external_source_blocks_edits_and_superseded_attach_but_allows_change_recovery(self):
        ws = self.create_case("changed-external")
        svc = Service(ws, confirm=lambda *_: True)
        v1_raw = json.dumps({"annual_cost": "120000000"}).encode()
        v1 = self.external_receipt(ws, "old.json", v1_raw, version="1", retrieved_at=datetime.now(UTC) - timedelta(hours=2))
        self.assertEqual(self.receive(ws, v1)["status"], "ok")

        v2_raw = json.dumps({"annual_cost": "100000000"}).encode()
        v2 = self.external_receipt(ws, "new.json", v2_raw, version="2", retrieved_at=datetime.now(UTC) - timedelta(hours=1))
        rcv2 = self.receive(ws, v2)
        self.assertEqual(rcv2["result"]["pending_targets"], ["F-012"])
        self.assertTrue(source_holds(ws, ws.read()))

        # While pending_targets is held, artifact attachment is denied.
        blocked_attach, _ = self.attach_slide(svc, ws)
        self.assertEqual(blocked_attach["status"], "denied")
        self.assertEqual(blocked_attach["issues"][0]["code"], "SOURCE_UNVERIFIED")

        # Legitimate recovery: preview -> confirm -> apply F-012 clears pending_targets.
        chg = command("preview", ws.root, "F-012", "100000000", "--reason", "Adopt updated quote")["result"]
        apr = svc.invoke(request(ws.read(), "approval.record", challenge_id=chg["change_id"], response="approve"))
        self.assertEqual(apr["status"], "ok", apr)
        self.assertEqual(command("apply", ws.root, chg["change_id"])["status"], "ok")
        self.assertFalse(source_holds(ws, ws.read()))

        # Superseded inbox file old.json must still be denied by artifact.attach even after recovery.
        state = ws.read()
        superseded = svc.invoke(
            request(
                state,
                "artifact.attach",
                resource_key={"project_uid": state["project_uid"], "name": "old.json"},
                current_version=digest(v1_raw),
                proposed_bindings=[{"element": "annual_cost", "ref": f"F-012@{state['versions']['F-012']}"}],
            )
        )
        self.assertEqual(superseded["status"], "denied")
        self.assertEqual(superseded["issues"][0]["code"], "SUPERSEDED_SOURCE")

        # Ordinary attachment works cleanly after recovery.
        ok_attach, _ = self.attach_slide(svc, ws)
        self.assertEqual(ok_attach["status"], "ok", ok_attach)

    def test_pre_registration_history_and_cached_replay_blocked_on_revoked_or_changed_source(self):
        ws = self.create_case("replay-pre-reg")
        svc = Service(ws, confirm=lambda *_: True)
        # Record a rev-1 operation before any external source is registered.
        cached_req = request(ws.read(), "artifact.create", production_spec={}, new_destination="draft", approval_refs=[])
        first_build = svc.invoke(cached_req)
        self.assertEqual(first_build["status"], "ok", first_build)

        raw_v1 = b"Annual maintenance quote: 120000000 JPY"
        rcpt = self.external_receipt(ws, "quote.txt", raw_v1, version="1", retrieved_at=datetime.now(UTC) - timedelta(hours=2))
        self.assertEqual(self.receive(ws, rcpt)["status"], "ok")
        rev_after_reg = ws.read()["content_rev"]

        # Revoke EXT-001@1.
        rev_rcpt = {k: rcpt[k] for k in ("project_uid", "provider", "account", "resource")}
        rev_rcpt["revoked"] = True
        self.assertTrue(self.receive(ws, rev_rcpt)["result"]["revoked"])

        # Pre-registration rev 1, rev 2, CLI history --revision 1, and cached rev-1 replay are all denied.
        for rev in (1, rev_after_reg):
            with self.assertRaisesRegex(Problem, "SOURCE_UNVERIFIED"):
                ws.read(rev)
            with self.assertRaisesRegex(Problem, "SOURCE_UNVERIFIED"):
                command("history", ws.root, "--revision", str(rev))
        replayed = svc.invoke(cached_req)
        self.assertEqual(replayed["status"], "denied")
        self.assertEqual(replayed["issues"][0]["code"], "SOURCE_UNVERIFIED")

        # Legitimate reauthorization on the same version 1 restores access, while rev 2 stays blocked.
        renewed = dict(rcpt, retrieved_at=datetime.now(UTC).isoformat())
        self.assertTrue(self.receive(ws, renewed, "--reauthorized")["result"]["reauthorized"])
        with self.assertRaisesRegex(Problem, "SOURCE_UNVERIFIED"):
            ws.read(rev_after_reg)
        self.assertEqual(ws.read(ws.read()["content_rev"])["content_rev"], ws.read()["content_rev"])

        # Updating EXT-001 to version 2 and resolving F-012 keeps pre-registration rev 1 blocked.
        raw_v2 = b"Annual maintenance quote: 100000000 JPY"
        v2 = self.external_receipt(ws, "quote-v2.txt", raw_v2, version="2", retrieved_at=datetime.now(UTC))
        self.assertEqual(self.receive(ws, v2)["result"]["pending_targets"], ["F-012"])
        chg = command("preview", ws.root, "F-012", "100000000", "--reason", "Apply v2 quote")["result"]
        self.assertEqual(
            svc.invoke(request(ws.read(), "approval.record", challenge_id=chg["change_id"], response="approve"))["status"],
            "ok",
        )
        self.assertEqual(command("apply", ws.root, chg["change_id"])["status"], "ok")
        self.assertFalse(source_holds(ws, ws.read()))

        with self.assertRaisesRegex(Problem, "SOURCE_UNVERIFIED"):
            ws.read(1)
        current_rev = ws.read()["content_rev"]
        self.assertEqual(ws.read(current_rev)["brief"]["nodes"]["F-012"]["value"], "100000000")

    def test_local_source_hold_blocks_extract_history_confirm_edits_and_recovers(self):
        ws = self.create_case("local-source")
        svc = Service(ws, confirm=lambda *_: True)

        # Initial intake of an unregistered file works before and during unrelated local holds.
        (ws.inbox / "initial.txt").write_text("Unregistered initial intake note")
        self.assertTrue(extract(ws, "initial.txt", 0)["fragments"])

        uid = ws.read()["project_uid"]
        key = {"project_uid": uid, "provider": "local", "account_ref": "inbox", "resource_id": "local.json"}
        src = {
            "project_uid": uid,
            "version": "v1",
            "quotes": {"F-012": {"value": "120000000", "unit": "JPY/year", "tax": "excluding", "locator": "row-1"}},
        }
        local_path = ws.inbox / "local.json"
        local_path.write_bytes(encoded(src))
        reg = svc.invoke(
            request(ws.read(), "source.register", source_key=key, source_version="v1", source_policy_ref="POL-001@1")
        )
        self.assertEqual(reg["status"], "ok", reg)
        self.assertTrue(extract(ws, "local.json", 0)["fragments"])

        attached, version = self.attach_slide(svc, ws)
        self.assertEqual(attached["status"], "ok", attached)
        art_ref = attached["result"]["artifact_ref"]
        edt = self.preview_edit(svc, ws, art_ref, version)
        self.assertEqual(edt["status"], "ok", edt)
        chg = command("preview", ws.root, "F-012", "110000000", "--reason", "Draft change")["result"]

        # Tamper local.json on disk without refreshing.
        tampered = dict(src, quotes={"F-012": {"value": "999000000", "unit": "JPY/year", "tax": "excluding", "locator": "row-1"}})
        local_path.write_bytes(encoded(tampered))
        self.assertTrue(source_holds(ws, ws.read()))

        for name in ("local.json", "LOCAL.JSON"):
            with self.assertRaisesRegex(Problem, "SOURCE_UNVERIFIED"):
                extract(ws, name, 0)
        # Unrelated unregistered inbox file still extracts (no overblocking).
        self.assertTrue(extract(ws, "initial.txt", 0)["fragments"])

        with self.assertRaisesRegex(Problem, "SOURCE_UNVERIFIED"):
            ws.read(1)
        for challenge_id in (chg["change_id"], edt["result"]["edit_plan_ref"]):
            reply = svc.invoke(request(ws.read(), "approval.record", challenge_id=challenge_id, response="approve"))
            self.assertEqual(reply["status"], "denied", reply)
            self.assertEqual(reply["issues"][0]["code"], "SOURCE_UNVERIFIED")
        self.assertEqual(self.preview_edit(svc, ws, art_ref, version)["issues"][0]["code"], "SOURCE_UNVERIFIED")

        # Refresh failure marks local source unverified=True; extract and history remain denied.
        local_path.write_text("{not valid json")
        refreshed_bad = svc.invoke(request(ws.read(), "source.refresh", source_ref="SRC-001@1"))
        self.assertEqual(refreshed_bad["result"]["status"], "unverified")
        with self.assertRaisesRegex(Problem, "SOURCE_UNVERIFIED"):
            extract(ws, "local.json", 0)
        with self.assertRaisesRegex(Problem, "SOURCE_UNVERIFIED"):
            ws.read(1)

        # Legitimate recovery: supply valid v2, refresh to SRC-001@2, then preview -> confirm -> apply F-012.
        v2 = {
            "project_uid": uid,
            "version": "v2",
            "quotes": {"F-012": {"value": "100000000", "unit": "JPY/year", "tax": "excluding", "locator": "row-1"}},
        }
        local_path.write_bytes(encoded(v2))
        refreshed_v2 = svc.invoke(request(ws.read(), "source.refresh", source_ref="SRC-001@1"))
        self.assertEqual(refreshed_v2["result"]["status"], "conflict")
        self.assertTrue(refreshed_v2["result"]["held"])
        # Verified v2 local file is readable during recovery.
        self.assertTrue(extract(ws, "local.json", 0)["fragments"])

        # Pre-refresh CHG plan has stale scope and is rejected; fresh candidate preview + confirm + apply succeeds.
        stale_chg = svc.invoke(request(ws.read(), "approval.record", challenge_id=chg["change_id"], response="approve"))
        self.assertEqual(stale_chg["status"], "conflict")
        self.assertEqual(stale_chg["issues"][0]["code"], "STALE_REVISION")

        cand = {
            "provider": "local",
            "account_ref": "inbox",
            "resource_id": "local.json",
            "source_version": "v2",
            "locator": "row-1",
            "value": "100000000",
            "unit": "JPY/year",
        }
        p2 = svc.invoke(request(ws.read(), "change.preview", target_ref="F-012@1", candidate=cand))
        self.assertEqual(p2["status"], "ok", p2)
        apr2 = svc.invoke(request(ws.read(), "approval.record", challenge_id=p2["result"]["change_id"], response="approve"))
        self.assertEqual(apr2["status"], "ok", apr2)
        app2 = svc.invoke(
            request(
                ws.read(),
                "change.apply",
                operation_id=p2["result"]["proposed_operation_id"],
                change_id=p2["result"]["change_id"],
                intent_digest=p2["result"]["intent_digest"],
                approval_refs=[apr2["result"]["approval_ref"]],
            )
        )
        self.assertEqual(app2["status"], "ok", app2)
        self.assertFalse(source_holds(ws, ws.read()))

        # Pre-change rev 1 stays denied after SRC-001@2; current rev 2 and fresh edit succeed.
        with self.assertRaisesRegex(Problem, "SOURCE_UNVERIFIED"):
            ws.read(1)
        self.assertEqual(ws.read(2)["brief"]["nodes"]["F-012"]["value"], "100000000")
        fresh_edt = self.preview_edit(svc, ws, art_ref, version)
        self.assertEqual(fresh_edt["status"], "ok", fresh_edt)

    def test_local_source_scope_change_invalidates_edit_plan_at_same_revision(self):
        ws = self.create_case("same-rev-scope")
        svc = Service(ws, confirm=lambda *_: True)
        attached, version = self.attach_slide(svc, ws)
        art_ref = attached["result"]["artifact_ref"]
        edt = self.preview_edit(svc, ws, art_ref, version)
        self.assertEqual(edt["status"], "ok", edt)

        # Registering a local source keeps content_rev at 1 but changes source scope.
        uid = ws.read()["project_uid"]
        key = {"project_uid": uid, "provider": "local", "account_ref": "inbox", "resource_id": "local.json"}
        src = {
            "project_uid": uid,
            "version": "v1",
            "quotes": {"F-012": {"value": "120000000", "unit": "JPY/year", "tax": "excluding", "locator": "row-1"}},
        }
        (ws.inbox / "local.json").write_bytes(encoded(src))
        self.assertEqual(
            svc.invoke(request(ws.read(), "source.register", source_key=key, source_version="v1", source_policy_ref="POL-001@1"))["status"],
            "ok",
        )
        self.assertEqual(ws.read()["content_rev"], 1)

        stale_apr = svc.invoke(
            request(ws.read(), "approval.record", challenge_id=edt["result"]["edit_plan_ref"], response="approve")
        )
        self.assertEqual(stale_apr["status"], "conflict")
        self.assertEqual(stale_apr["issues"][0]["code"], "STALE_REVISION")

        # Fresh preview -> confirm -> apply succeeds cleanly.
        fresh = self.preview_edit(svc, ws, art_ref, version)
        apr = svc.invoke(request(ws.read(), "approval.record", challenge_id=fresh["result"]["edit_plan_ref"], response="approve"))
        self.assertEqual(apr["status"], "ok", apr)
        applied = svc.invoke(
            request(
                ws.read(),
                "artifact.apply",
                operation_id=fresh["result"]["proposed_operation_id"],
                edit_plan_ref=fresh["result"]["edit_plan_ref"],
                expected_version=version,
                intent_digest=fresh["result"]["intent_digest"],
                approval_refs=[apr["result"]["approval_ref"]],
            )
        )
        self.assertEqual(applied["status"], "ok", applied)

    def test_local_source_race_during_extract_denies_fragments(self):
        ws = self.create_case("local-race")
        svc = Service(ws)
        uid = ws.read()["project_uid"]
        key = {"project_uid": uid, "provider": "local", "account_ref": "inbox", "resource_id": "local.json"}
        src = {
            "project_uid": uid,
            "version": "v1",
            "quotes": {"F-012": {"value": "120000000", "unit": "JPY/year", "tax": "excluding", "locator": "row-1"}},
        }
        local_path = ws.inbox / "local.json"
        local_path.write_bytes(encoded(src))
        self.assertEqual(
            svc.invoke(request(ws.read(), "source.register", source_key=key, source_version="v1", source_policy_ref="POL-001@1"))["status"],
            "ok",
        )

        def tamper_mid_parse(*_):
            local_path.write_text("{corrupt")
            yield "line-1", "stale"

        with (
            patch("nexusmith.intake.fragments", side_effect=tamper_mid_parse),
            self.assertRaisesRegex(Problem, "SOURCE_UNVERIFIED"),
        ):
            extract(ws, "local.json", 0)

    def test_expired_external_source_blocks_change_confirm_until_refreshed(self):
        ws = self.create_case("expired-confirm")
        svc = Service(ws, confirm=lambda *_: True)
        raw = b"Annual maintenance quote: 120000000 JPY"
        rcpt = self.external_receipt(
            ws,
            "quote.txt",
            raw,
            version="1",
            retrieved_at=datetime.now(UTC) - timedelta(hours=2),
            valid_until=datetime.now(UTC) + timedelta(hours=1),
        )
        self.assertEqual(self.receive(ws, rcpt)["status"], "ok")
        chg = command("preview", ws.root, "F-012", "110000000", "--reason", "Draft")["result"]

        def expire(state, _):
            item = next(iter(state["imports"].values()))
            item["valid_until"] = (datetime.now(UTC) - timedelta(seconds=10)).isoformat()
            return {}, True

        ws.transact(request(ws.read(), "resource.receive"), expire)
        blocked = svc.invoke(request(ws.read(), "approval.record", challenge_id=chg["change_id"], response="approve"))
        self.assertEqual(blocked["status"], "denied")
        self.assertEqual(blocked["issues"][0]["code"], "SOURCE_UNVERIFIED")
        with self.assertRaisesRegex(Problem, "SOURCE_UNVERIFIED"):
            ws.read(1)

        # Refresh same version with a fresh observation after expiry to recover.
        refreshed = dict(
            rcpt,
            retrieved_at=datetime.now(UTC).isoformat(),
            valid_until=(datetime.now(UTC) + timedelta(hours=2)).isoformat(),
        )
        self.assertTrue(self.receive(ws, refreshed)["result"]["refreshed"])
        self.assertFalse(source_holds(ws, ws.read()))
        fresh_chg = command("preview", ws.root, "F-012", "110000000", "--reason", "After refresh")["result"]
        self.assertEqual(
            svc.invoke(request(ws.read(), "approval.record", challenge_id=fresh_chg["change_id"], response="approve"))["status"],
            "ok",
        )


if __name__ == "__main__":
    unittest.main()
