"""Local-only assurance, signed assignment and audience separation exercises."""

import os
import unittest
from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile

from nexusmith.assurance import attestation, current, target
from nexusmith.brief import Problem, decode, encoded
from nexusmith.handover import scan
from nexusmith.render import FILES
from nexusmith.service import Service, request, review
from tests import test_parallel, test_rollout
from tests.test_operations import command


class ManagedReview(unittest.TestCase):
    def setUp(self):
        self.env = test_rollout.Rollout()
        self.env.setUp()
        self.addCleanup(self.env.doCleanups)
        self.w = self.env.w
        self.case = self.env.case
        pin = patch.dict(os.environ, {
            "NEXUSMITH_AUTHORITY": str(self.env.authority),
            "ANTHROPIC_BASE_URL": "default", "OPENAI_BASE_URL": "default",
        })
        pin.start()
        self.addCleanup(pin.stop)
        self.env.create()
        self.env.issue(subject="reviewer")

    def human(self, **overrides):
        proof = dict(
            target(self.w.read()), level="L4", reviewer="reviewer", kind="human",
            qualification="Appointed procurement reviewer", participated=False,
            qualified=True, response="Compared all originals with the contract and terms.", decision="approve",
        )
        proof.update(overrides)
        self.env.issue(subject="reviewer", assurance=proof)
        return proof

    def check(self):
        return command("assurance", self.case, "--level", "L4", "--check")["result"]

    def test_human_response_and_reassignment_require_new_review_and_reject_old_receipt(self):
        challenge = command("assurance", self.case, "--level", "L4")
        self.assertFalse(challenge["sent"])
        proof = self.human()
        self.assertEqual(challenge["challenge"]["target"], proof["target"])
        s = self.w.read()
        req = request(s, "review.run", target_refs=list(s["bundle"]["refs"].values()),
                      min_independence="L4", checks=["all"])
        api = Service(self.w)
        first = api.invoke(req)
        self.assertEqual(first["result"]["level"], "L4")
        self.assertEqual(first["result"]["attestation"]["response"], proof["response"])
        self.assertEqual(first["result"]["unverified"], [])
        self.assertEqual(first, api.invoke(req))
        self.assertTrue(current(self.w.read()))
        self.env.issue(subject="successor", assurance=proof)
        self.assertFalse(current(self.w.read()))
        self.assertEqual(api.invoke(req)["status"], "denied")
        downgraded = command("review", self.case)["result"]
        self.assertEqual(downgraded["required"], "L4")
        self.assertIn({"code": "INDEPENDENCE_UNVERIFIED"}, downgraded["issues"])
        self.env.issue(subject="successor", assurance=dict(proof, reviewer="successor"))
        self.assertFalse(self.check()["issues"])

    def test_unqualified_self_reported_modified_and_rejected_reviews(self):
        for bad in (
            {"kind": "model"}, {"participated": True}, {"qualified": False}, {"qualification": ""},
            {"revision": 0}, {"target": "old"}, {"evidence": []}, {"scope": ["formulas"]},
            {"artifacts": []}, {"response": ""}, {"reviewer": "writer"},
        ):
            with self.subTest(bad=bad):
                self.human(**bad)
                self.assertIsNone(attestation(self.w.read(), "L4"))
        proof = self.human(decision="reject")
        rejected = self.check()
        self.assertIn({"code": "REVIEW_REJECTED"}, rejected["issues"])
        self.assertEqual(rejected["attestation"]["response"], proof["response"])
        self.env.issue(subject="writer", assurance=dict(proof, reviewer="writer"))
        self.assertIsNone(attestation(self.w.read(), "L4"))
        proof = self.human()
        self.assertFalse(self.check()["issues"])
        with patch.dict(os.environ, {"NEXUSMITH_AUTHORITY": ""}):
            self.assertIsNone(attestation(self.w.read(), "L4"))
        file = self.case / self.w.read()["bundle"]["directory"] / "qa.md"
        file.write_bytes(b"changed after signed review")
        self.assertTrue(command("status", self.case)["result"]["review"]["issues"])
        self.assertTrue(self.check()["issues"])

    def test_project_floor_follows_stronger_active_grant(self):
        self.assertEqual(command("review", self.case)["result"]["level"], "L2")
        self.env.issue(subject="reviewer", minimum_review="L4")
        self.assertFalse(current(self.w.read()))
        self.assertTrue(command("review", self.case)["result"]["issues"])
        self.env.issue(subject="reviewer")
        self.assertEqual(command("review", self.case)["result"]["required"], "L4")

    def test_reviewed_procedure_reassignment_holds_existing_uses(self):
        self.env.case = self.env.root / "reuse"
        self.env.issue()
        self.env.create("--knowledge", "guide@2")
        original = command("knowledge-impact", "guide@2", self.env.case)
        self.assertFalse(original["reassess"])
        for key in ("owner", "reviewer", "approver", "test"):
            with self.subTest(field=key):
                self.env.issue(knowledge=[dict(self.env.note, **{key: "new-assignment"})])
                changed = command("knowledge-impact", "guide@2", self.env.case)
                self.assertEqual(changed["reassess"], list(original["uses"]))
                self.assertNotIn("new-assignment", str(changed))
                self.assertIsNone(command("status", self.env.case)["result"]["bundle"])

    def test_signed_runtime_separation_and_policy_withdrawal(self):
        s = self.w.read()
        actor = {"host": "codex", "model": "model-a", "run_id": "author-run"}
        s["executions"] = {"creator": dict(actor, role="C02", status="accepted")}
        s["submissions"] = {"creator": {"role": "C02", "run_ref": "fixture", "severity": "none"}}
        policy = self.env.root / "policy.json"
        s["model_policy_path"] = str(policy)
        s["model_policy"] = [
            {"customer": "client", "project": "alpha", "purpose": "internal_analysis",
             "audience": "internal", "roles": ["Q04"], "host": host,
             "model": model, "scopes": ["internal"], "endpoint": "default"}
            for host, model in (("codex", "model-a"), ("codex", "model-b"), ("claude", "model-a"))
        ]
        policy.write_bytes(encoded(s["model_policy"]))
        verifier = dict(actor, run_id="review-run", endpoint="default")

        def issue(**changes):
            proof = dict(
                target(s), level="L3", kind="model", reviewer="reviewer", decision="approve",
                response="Independent review completed.", creators={"creator": actor},
                verifier=dict(verifier, **changes),
            )
            self.env.issue(subject="reviewer", assurance=proof)
            return attestation(s, "L3")

        for invalid in ({}, {"model": ""}, {"model": "unknown"}, {"host": "unverified"},
                        {"model": "model-b", "run_id": "author-run"}, {"endpoint": "elsewhere"}):
            with self.subTest(invalid=invalid):
                self.assertIsNone(issue(**invalid))
        placeholders = (
            "unknown", "DEFAULT", "None", "auto", "latest", "N/A", "n.a.", "NULL", "unverified",
            "not confirmed", "Not_Confirmed", "NOT-VERIFIED", "not/available", "T.B.D.", "pending",
            "-", "...", "_:/-", "?", "—", "author-run ", " author-run", "author run",
        )
        for key in ("run_id", "model"):
            for value in placeholders:
                change = {key: value}
                with self.subTest(verifier_field=key, value=value):
                    self.assertIsNone(issue(**({"model": "model-b"} | change)))
                with self.subTest(creator_field=key, value=value), patch.dict(actor, change), patch.dict(
                    s["executions"]["creator"], change
                ):
                    self.assertIsNone(issue(model="model-b"))
        for run_id in ("5dcb2552-e61d-4e4d-92f0-80b48924af01", "provider:team/run_3.2", "run+AB/12==", "run-unknown-2"):
            with self.subTest(verified_run=run_id):
                self.assertEqual(issue(model="model-b", run_id=run_id)["runtime"]["run_id"], run_id)
            with self.subTest(creator_run=run_id), patch.dict(actor, run_id=run_id), patch.dict(
                s["executions"]["creator"], run_id=run_id
            ):
                self.assertIsNotNone(issue(model="model-b"))
        self.assertIsNotNone(issue(host="claude"))
        self.assertIsNotNone(issue(model="model-b"))
        r = {"target_refs": list(s["bundle"]["refs"].values()), "checks": ["all"], "min_independence": "L3"}
        record, _ = review(self.w, s, r)
        self.assertEqual(record["level"], "L3")
        self.assertFalse(record["issues"])
        self.assertTrue(current(s))
        policy.write_bytes(encoded([]))
        self.assertFalse(current(s))
        policy.write_bytes(encoded(s["model_policy"]))
        s["executions"]["creator"]["status"] = "failed"
        self.assertIsNone(issue(host="claude"))


def inject(original, path, data, replace=None):
    result = BytesIO()
    with ZipFile(BytesIO(original)) as src, ZipFile(result, "w") as dest:
        for part in src.namelist():
            body = src.read(part)
            if part == path and replace:
                body = body.replace(replace, data, 1)
            dest.writestr(part, body)
        if not replace:
            dest.writestr(path, data)
    return result.getvalue()


class Handover(unittest.TestCase):
    def setUp(self):
        self.case = test_parallel.ParallelTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.case.spec["scope"] = "customer"
        self.case.init()
        self.w = self.case.ws
        self.case.call("workflow.start", audience="customer", deadline="later",
                       required_outputs=list(FILES), budget={"limit": 0})
        result = self.case.run_team()
        self.assertEqual(result["result"]["next"], "handover", result)

    def checklist(self, *args):
        return command("handover-check", self.w.root, *args)

    def prepare(self):
        self.assertIn({"code": "RECIPIENT_REQUIRED"}, self.checklist()["issues"])
        info = self.checklist("--recipient", "customer-owner")
        self.assertFalse(info["issues"], info)
        self.assertEqual(info["files"]["qa.md"]["audience"], "internal")
        self.assertEqual(info["files"]["analysis.md"]["audience"], "internal")
        self.assertEqual(info["files"]["ledger.json"]["audience"], "management")
        self.approval = request(self.w.read(), "approval.record", challenge_id="handover", response="approve")
        approved = self.case.api.invoke(self.approval)
        self.assertEqual(approved, self.case.api.invoke(self.approval))
        proof = approved["result"]["approval_ref"]
        s = self.w.read()
        op = request(s, "package.prepare", audience="customer", required_files=list(s["bundle"]["hashes"]),
                     artifact_refs=list(s["bundle"]["refs"].values()), review_refs=[s["review"]["ref"]],
                     approval_refs=[proof])
        receipt = self.case.api.invoke(op)
        self.assertEqual(receipt["result"]["status"], "ready", receipt)
        self.assertEqual(self.case.api.invoke(op), receipt)
        return op, self.w.root / receipt["result"]["directory"]

    def test_private_checklist_exact_attachments_and_recipient_change(self):
        op, directory = self.prepare()
        expected = {"proposal.pptx", "proposal.docx", "flow.drawio", "estimate.xlsx"}
        self.assertEqual({p.name for p in directory.iterdir()}, expected)
        out = self.case.root / "check"
        info = self.checklist("--out", out)
        self.assertTrue(info["ready"])
        self.assertEqual(set(decode((out / "checklist.json").read_bytes())["attachments"]), expected)
        draft = (out / "delivery-draft.txt").read_text()
        self.assertNotIn("ledger.json", draft)
        self.assertIn("customer-owner", draft)
        exports = self.case.root / "export"
        self.assertEqual(set(command("export", self.w.root, "--out", exports, "--package")["files"]), expected)
        self.checklist("--recipient", "new-recipient")
        self.assertNotIn("handover", self.w.read()["confirmations"])
        self.assertEqual(self.case.api.invoke(self.approval)["status"], "denied")
        self.assertEqual(self.case.api.invoke(op)["status"], "denied")
        self.assertFalse(self.checklist()["ready"])
        with self.assertRaisesRegex(Problem, "PACKAGE_NOT_READY"):
            self.checklist("--out", self.case.root / "unapproved")

    def test_extra_attachment_or_modified_copy_blocks_current_and_cached_handover(self):
        op, directory = self.prepare()
        extra = directory / "extra.txt"
        extra.write_bytes(b"fictional internal-only note")
        self.assertFalse(self.checklist()["ready"])
        self.assertEqual(self.case.api.invoke(op)["status"], "denied")
        extra.unlink()
        (directory / "estimate.xlsx").write_bytes(b"changed")
        self.assertEqual(command("status", self.w.root)["result"]["package"]["status"], "held")
        with self.assertRaisesRegex(Problem, "PACKAGE_NOT_READY"):
            command("export", self.w.root, "--out", self.case.root / "denied", "--package")

    def test_disclosure_channels_are_located_without_echoing_content(self):
        directory = self.w.root / self.w.read()["bundle"]["directory"]
        samples = [
            ("proposal.pptx", "ppt/notesSlides/notesSlide1.xml", b"<notes>PRIVATE</notes>", None, "SPEAKER_NOTES"),
            ("estimate.xlsx", "xl/workbook.xml", b'<sheet state="veryHidden" comment="PRIVATE" ', b"<sheet ", "HIDDEN_SHEET"),
            ("proposal.docx", "word/comments.xml", b"<comments>PRIVATE</comments>", None, "COMMENT"),
            ("proposal.docx", "word/extra.xml", b"<doc><ins>PRIVATE</ins></doc>", None, "TRACKED_REVISION"),
            ("proposal.pptx", "ppt/embeddings/data.bin", b"PRIVATE", None, "EMBEDDED_DATA"),
            ("estimate.xlsx", "xl/_rels/link.rels", b'<Relationships><Relationship TargetMode="External" Target="https://PRIVATE.invalid"/></Relationships>', None, "EXTERNAL_REFERENCE"),
        ]
        self.checklist("--recipient", "candidate")
        for name, member, body, replace, expected in samples:
            with self.subTest(expected=expected):
                file = directory / name
                original = file.read_bytes()
                file.write_bytes(inject(original, member, body, replace))
                try:
                    info = self.checklist()
                    self.assertFalse(info["ready"])
                    findings = [issue for issue in info["issues"] if issue["code"] == expected]
                    self.assertTrue(findings, info["issues"])
                    self.assertEqual(findings[0]["file"], name)
                    self.assertTrue(findings[0]["path"])
                    self.assertNotIn("PRIVATE", str(findings))
                finally:
                    file.write_bytes(original)
        for name in ("unknown.bin", "comparison.mp4", "proposal.docx"):
            self.assertEqual(scan(name, b"invalid")[0]["code"], "UNINSPECTABLE_FORMAT")
