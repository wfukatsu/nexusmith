import json
import os
import unittest
from base64 import b64encode
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time
from unittest.mock import patch
from zipfile import ZipFile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pptx import Presentation

from nexusmith.brief import ROOT, Problem, decode, digest, encoded
from nexusmith.changes import result, source_holds
from nexusmith.evaluation import CASE, assignment
from nexusmith.inspection import check_inputs
from nexusmith.organization import access, approved_knowledge, select_template
from nexusmith.outcomes import summarize
from nexusmith.prototype import explorer
from nexusmith.resources import requirements
from nexusmith.service import Service, request, verify
from nexusmith.workspace import Workspace
from tests.test_operations import command


def template(key, customer="*", industry="*", accent="193765"):
    return {
        "id": key,
        "version": "2",
        "customer": customer,
        "industry": industry,
        "audiences": ["internal"],
        "profile": "technical",
        "accent": accent,
        "required": ["inputs", "sources", "formulas"],
    }


class Rollout(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.case = self.root / "project"
        self.w = Workspace(self.case)
        self.key = Ed25519PrivateKey.generate()
        self.grant = self.root / "token.json"
        self.authority = self.root / "authority.json"
        self.authority.write_bytes(
            encoded(
                {
                    "issuer": "test",
                    "grant": str(self.grant),
                    "public_key": b64encode(self.key.public_key().public_bytes_raw()).decode(),
                }
            )
        )
        self.now = int(time())
        self.note = {
            "scope": "research",
            "state": "approved",
            "expires": self.now + 1200,
            "ref": "guide@2",
            "owner": "author",
            "reviewer": "peer",
            "approver": "officer",
            "sanitized": True,
            "reidentification_reviewed": True,
            "test": "scrubbed",
            "procedure": "Check assumptions against the primary source.",
        }
        self.issue()

    def issue(self, **overrides):
        claims = {
            "subject": "writer",
            "issuer": "test",
            "uid": os.getuid(),
            "issued": self.now - 1,
            "expires": self.now + 900,
            "permissions": ["read", "edit", "approve", "verify"],
            "groups": ["research"],
            "customer_id": "client",
            "project_id": "alpha",
            "purpose": "internal_analysis",
            "revoked": False,
            "knowledge": [self.note],
        }
        claims.update(overrides)
        self.grant.write_bytes(
            encoded({"claims": claims, "signature": b64encode(self.key.sign(encoded(claims))).decode()})
        )
        return claims

    def create(self, *flags):
        r = command(
            "run",
            ROOT / "examples/bakery.json",
            "--customer",
            "client",
            "--project",
            "alpha",
            "--mode",
            "Auto",
            "--out",
            self.case,
            "--authority",
            self.authority,
            *flags,
        )
        self.assertEqual(r["status"], "ok", r)

    def test_signature_replay_scope_and_independence(self):
        self.create()
        s = self.w.read()
        self.assertEqual(len(s["actors"]), 3)
        for permission in ("approve", "verify"):
            with self.assertRaisesRegex(Problem, "SELF_REVIEW_DENIED"):
                access(s, permission)
        self.issue(subject="ＷRITER")
        with self.assertRaisesRegex(Problem, "SELF_REVIEW_DENIED"):
            access(s, "approve")
        self.issue(subject="reviewer", permissions=["read", "verify", "approve"])
        self.assertEqual(access(self.w.read(), "verify")["subject"], "reviewer")
        r = command("review", self.case)
        self.assertEqual(r["status"], "ok", r)
        self.assertEqual(self.w.read()["actors"][-1]["subject"], "reviewer")
        self.issue(permissions=["read"])
        self.assertEqual(command("build", self.case)["status"], "denied")
        op = request(s, "project.status")
        for override in (
            {"revoked": True},
            {"customer_id": "other"},
            {"project_id": "other"},
            {"expires": self.now - 1},
            {"uid": os.getuid() + 1},
        ):
            self.issue(**override)
            with self.assertRaisesRegex(Problem, "GRANT_DENIED"):
                self.w.read(1)
            self.assertEqual(Service(self.w).invoke(op)["status"], "denied")
        self.issue()
        token = decode(self.grant.read_bytes())
        token["claims"]["subject"] = "reviewer"
        self.grant.write_bytes(encoded(token))
        with self.assertRaisesRegex(Problem, "GRANT_DENIED"):
            self.w.read()

    def test_preflight_requires_managed_scoped_read_edit_and_independent_key_read(self):
        from cryptography.fernet import Fernet

        args = ("access-check", "--customer", "client", "--project", "alpha")
        with (
            patch.dict(os.environ, {"NEXUSMITH_AUTHORITY": ""}),
            self.assertRaisesRegex(Problem, "AUTHORITY_REQUIRED"),
        ):
            command(*args)
        with patch.dict(os.environ, {"NEXUSMITH_AUTHORITY": str(self.authority)}):
            self.assertEqual(command(*args), {"grant": "read_edit_verified", "key": "not_checked"})
            key = Fernet(Fernet.generate_key())
            with patch("nexusmith.protection.cipher", return_value=key) as read:
                self.assertEqual(
                    command(*args, "--key"), {"grant": "read_edit_verified", "key": "round_trip_verified"}
                )
                self.assertEqual(read.call_count, 2)
            with (
                patch("nexusmith.protection.cipher", side_effect=[key, Problem("VAULT_KEY_REQUIRED")]),
                self.assertRaisesRegex(Problem, "VAULT_KEY_REQUIRED"),
            ):
                command("access-check", "--key")
            for override in (
                {"project_id": "other"},
                {"permissions": ["read"]},
                {"permissions": ["edit"]},
                {"permissions": ["read", "edit", "edit"]},
                {"groups": [None]},
                {"groups": [""]},
                {"uid": float(os.getuid())},
                {"revoked": True},
                {"issued": False},
            ):
                self.issue(**override)
                with patch("nexusmith.protection.cipher") as read:
                    with self.assertRaisesRegex(Problem, "GRANT_DENIED"):
                        command(*args, "--key")
                    read.assert_not_called()
            self.assertFalse(self.case.exists())

    def test_revocation_while_ingesting_discards_the_private_copy(self):
        self.create()
        source = self.root / "original.txt"
        source.write_text("Fictional source")
        before = set(self.w.inbox.iterdir())

        def revoke(data):
            self.issue(revoked=True)
            return data

        with (
            patch.object(Workspace, "protect", side_effect=revoke),
            self.assertRaisesRegex(Problem, "GRANT_DENIED"),
        ):
            command("ingest", self.case, source)
        self.assertEqual(set(self.w.inbox.iterdir()), before)
        self.assertTrue(source.exists())

    def test_grant_replacement_blocks_history_snapshot_replay_and_plaintext(self):
        from nexusmith.protection import check_output, write_output

        self.create()
        state = self.w.read()
        op = request(state, "resource.receive")
        self.w.transact(op, lambda *_: ({"summary": "private"}, False))
        for read in (self.w.history, lambda: self.w.read(1), lambda: self.w.transact(op, None)):
            with self.subTest(read=read), patch(
                "nexusmith.organization.access", side_effect=[{"subject": "writer"}, {"subject": "other"}]
            ), self.assertRaisesRegex(Problem, "GRANT_CHANGED"):
                read()

        grant = self.issue(permissions=["read", "export"])
        state = self.w.read()
        destination = self.root / "private"
        before = set(self.root.iterdir())

        def change_actor(*args):
            checked = check_output(*args)
            self.issue(subject="other", permissions=["read", "export"])
            return checked

        with patch("nexusmith.protection.check_output", side_effect=change_actor), (
            self.assertRaisesRegex(Problem, "GRANT_CHANGED")
        ):
            write_output(self.w, state, destination, {"report.txt": b"private"}, grant)
        self.assertEqual(before, set(self.root.iterdir()))

    def test_conflicting_knowledge_versions_cannot_retain_approval(self):
        withdrawn = dict(self.note, state="retired")
        for entries in ([self.note, withdrawn], [withdrawn, self.note], [dict(self.note, ref="guide@")]):
            with self.assertRaisesRegex(Problem, "INVALID_KNOWLEDGE"):
                approved_knowledge(self.issue(knowledge=entries))

    def test_knowledge_review_and_approval_require_distinct_identities(self):
        legacy = {k: v for k, v in self.note.items() if k != "reviewer"}
        self.assertFalse(approved_knowledge(self.issue(knowledge=[legacy])))
        for changed in (
            {"approver": "ＡＵＴＨＯＲ"},
            {"reviewer": "Offi.cer"},
            {"reviewer": "Author"},
            {"reviewer": "___"},
        ):
            grant = self.issue(knowledge=[dict(self.note, **changed)])
            self.assertFalse(approved_knowledge(grant))
        self.assertIn("guide@2", approved_knowledge(self.issue(knowledge=[dict(self.note, reviewer="peer")])))

    def test_review_decision_must_match_live_signed_project_grant(self):
        text = self.note["procedure"]
        candidate = self.root / "candidate.json"
        candidate.write_bytes(encoded({
            "procedure": text, "identifiers": ["PrivateCompany"], "combinations": [["private", "marker"]]
        }))
        record = {
            "procedure": text, "procedure_digest": digest(text), "reviewer": "peer", "findings": [],
            "names_checked": True, "numbers_checked": True, "identifiers_checked": True, "combinations_checked": True,
        }
        review = self.root / "review.json"
        review.write_bytes(encoded(record))
        pack = self.root / "approval"
        args = ("knowledge-screen", candidate, "--owner", "author", "--review", review)
        command(*args, "--approval-pack", pack)
        form = pack / "approval.json"
        decision = dict(decode(form.read_bytes()), decision="approve", approver="officer",
                        ref="guide@2", scope="research", expires=self.note["expires"])
        form.write_bytes(encoded(decision))
        note = dict(self.note, approval_digest=digest(decision))
        self.issue(knowledge=[note])
        self.create("--knowledge", "guide@2")
        check = (*args, "--approval", form, "--project", self.case)
        self.assertTrue(command(*check)["approved"])
        self.assertNotIn("PrivateCompany", str(self.w.read()))
        for update in ({"approver": "alternate"}, {"expires": self.now + 1500},
                       {"approval_digest": digest("other")}, {"state": "retired"}):
            self.issue(knowledge=[dict(note, **update)])
            with self.assertRaisesRegex(Problem, "KNOWLEDGE_GRANT_MISMATCH"):
                command(*check)
        self.issue(knowledge=[self.note])
        self.assertIsNone(command("resume", self.case)["result"]["bundle"])
        self.issue(revoked=True)
        with self.assertRaisesRegex(Problem, "GRANT_DENIED"):
            command(*check)

    def test_pinned_issuer_and_cross_project_withdrawal(self):
        self.create("--knowledge", "guide@2")
        original = self.case
        first_grant, first_token = self.grant, self.grant.read_bytes()
        with patch.dict(os.environ, {"NEXUSMITH_AUTHORITY": str(self.authority)}):
            self.assertTrue(self.w.read()["knowledge"])
            authority = decode(self.authority.read_bytes())
            self.authority.write_bytes(encoded(dict(authority, issuer="another")))
            with (
                self.assertLogs("nexusmith.access", level="INFO") as logged,
                self.assertRaisesRegex(Problem, "GRANT_DENIED"),
            ):
                self.w.read()
            self.assertIn("decision=denied", logged.output[-1])
        self.grant = self.root / "second.json"
        self.issue(customer_id="another", project_id="beta")
        self.authority.write_bytes(encoded(dict(authority, grant=str(self.grant))))
        second = self.root / "second"
        r = command(
            "run",
            ROOT / "examples/bakery.json",
            "--mode",
            "Auto",
            "--out",
            second,
            "--customer",
            "another",
            "--project",
            "beta",
            "--authority",
            self.authority,
            "--knowledge",
            "guide@2",
        )
        self.assertEqual(r["status"], "ok", r)
        self.assertNotIn("another", first_token.decode())
        self.issue(customer_id="another", project_id="beta", knowledge=[])
        results = command("knowledge-impact", "guide@2", original, second)
        self.assertEqual(sorted(use["held"] for use in results["uses"].values()), [False, True])
        registry = self.root / "registry.json"
        projects = list(results["uses"])
        registry.write_bytes(encoded({"ref": "guide@2", "projects": projects}))
        args = ("knowledge-impact", "guide@2", original)
        audit = command(*args, second, "--registry", registry)
        self.assertTrue(audit["inventory"]["matched"])
        self.assertEqual(audit["reassess"], projects[1:])
        self.assertFalse(audit["all_active_and_accounted_for"])
        self.assertIn("proposal.pptx", audit["uses"][projects[1]]["files"])
        self.assertNotIn(self.note["procedure"], json.dumps(audit))
        partial = command(*args, "--registry", registry)
        self.assertEqual(partial["inventory"]["unchecked"], projects[1:])
        self.assertFalse(partial["inventory"]["matched"])
        registry.write_bytes(encoded({"ref": "guide@2", "projects": projects[:1]}))
        self.assertTrue(command(*args, "--registry", registry)["all_active_and_accounted_for"])
        self.assertFalse(command(*args)["all_active_and_accounted_for"])
        self.assertEqual(
            command(*args, second, "--registry", registry)["inventory"]["unregistered"], projects[1:]
        )
        with self.assertRaisesRegex(Problem, "DUPLICATE_PROJECT"):
            command(*args, original)
        self.assertNotIn("another", json.dumps(results))
        self.assertEqual(first_token, first_grant.read_bytes())

        self.issue(customer_id="another", project_id="beta",
                   knowledge=[dict(self.note, procedure="Use a different procedure.")])
        third = self.root / "different"
        command("run", ROOT / "examples/bakery.json", "--mode", "Auto", "--out", third,
                "--customer", "another", "--project", "beta", "--authority", self.authority,
                "--knowledge", "guide@2")
        conflicting = [projects[0], Workspace(third).read()["project_uid"]]
        registry.write_bytes(encoded({"ref": "guide@2", "projects": conflicting}))
        audit = command(*args, third, "--registry", registry)
        self.assertTrue(audit["conflicting_versions"])
        self.assertEqual(audit["reassess"], sorted(conflicting))
        self.assertFalse(audit["all_active_and_accounted_for"])
        self.assertNotIn("different procedure", str(audit))

    def test_knowledge_reassessment_on_expiry_replacement_and_retirement(self):
        self.create("--knowledge", "guide@2")
        uid = self.w.read()["project_uid"]
        registry = self.root / "registry.json"
        registry.write_bytes(encoded({"ref": "guide@2", "projects": [uid]}))
        for change in (
            {"expires": self.now - 1},
            {"ref": "guide@3"},
            {"procedure": "Compare revised source material."},
            {"state": "retired"},
        ):
            with self.subTest(change=change):
                self.issue(knowledge=[dict(self.note, **change)])
                audit = command("knowledge-impact", "guide@2", self.case, "--registry", registry)
                self.assertTrue(audit["inventory"]["matched"])
                self.assertEqual(audit["reassess"], [uid])
                self.assertFalse(audit["all_active_and_accounted_for"])
                self.assertIsNone(command("resume", self.case)["result"]["bundle"])

    def test_medium_requirements_and_customer_isolation(self):
        from nexusmith.render import FILES

        targets = list(FILES)

        def profile(customer, color):
            return dict(
                template(customer, customer, accent=color),
                media=targets,
                elements={k: ["evidence"] for k in targets},
                checks={k: ["sources"] for k in targets},
            )

        catalog = [profile("client", "193765"), profile("other", "456789")]
        with self.assertRaisesRegex(Problem, "NO_AUTHORIZED_TEMPLATE"):
            select_template(catalog, "client", None, "internal", media=["model"])
        with self.assertRaisesRegex(Problem, "INVALID_TEMPLATE"):
            select_template([dict(catalog[0], checks={})], "client", None, "internal")
        path = self.root / "catalog.json"
        path.write_bytes(encoded(catalog))
        self.create("--templates", path)
        one = self.w.files(self.w.read()["bundle"])
        self.assertNotIn(b"456789", one["ledger.json"])
        self.assertNotIn(b'"other"', one["ledger.json"])
        self.assertFalse(verify(self.w, self.w.read()))
        self.issue(customer_id="other")
        target = self.root / "other"
        self.assertEqual(
            command(
                "run",
                ROOT / "examples/bakery.json",
                "--mode",
                "Auto",
                "--out",
                target,
                "--customer",
                "other",
                "--project",
                "alpha",
                "--authority",
                self.authority,
                "--templates",
                path,
            )["status"],
            "ok",
        )
        w = Workspace(target)
        two = w.files(w.read()["bundle"])
        self.assertNotIn(b"193765", two["ledger.json"])
        self.assertNotIn(b'"client"', two["ledger.json"])
        self.assertFalse(verify(w, w.read()))

    def test_versioned_templates_isolate_industries_and_preserve_input_checks(self):
        combinations = (("Orchard", "food"), ("Foundry", "steel"))
        catalog = [
            dict(template("renewal", customer, industry, color), version=version)
            for (customer, industry), colors in zip(
                combinations, (("183456", "297851"), ("533846", "804052"))
            )
            for version, color in zip(("1", "2"), colors)
        ]
        path = self.root / "catalog.json"
        path.write_bytes(encoded(catalog))
        for row in catalog:
            customer, industry = row["customer"], row["industry"]
            other = next(c for c, _ in combinations if c != customer)
            version = "renewal@" + row["version"]
            with self.subTest(customer=customer, version=version):
                with self.assertRaisesRegex(Problem, "NO_AUTHORIZED_TEMPLATE"):
                    select_template(catalog, other, industry, "internal", version)
                spec = decode((ROOT / "examples/bakery.json").read_bytes())
                spec["title"] = customer + " planning"
                brief = self.root / "brief.json"
                brief.write_bytes(encoded(spec))
                case = self.root / (customer + row["version"])
                self.issue(customer_id=customer)
                self.assertEqual(
                    command(
                        "run",
                        brief,
                        "--mode",
                        "Auto",
                        "--customer",
                        customer,
                        "--project",
                        "alpha",
                        "--authority",
                        self.authority,
                        "--templates",
                        path,
                        "--template",
                        version,
                        "--industry",
                        industry,
                        "--out",
                        case,
                    )["status"],
                    "ok",
                )
                workspace = Workspace(case)
                state = workspace.read()
                self.assertFalse(verify(workspace, state))
                files = workspace.files(state["bundle"])
                ledger = decode(files["ledger.json"])
                self.assertEqual(ledger["template"]["digest"], digest(row))
                for name in ("proposal.pptx", "proposal.docx", "estimate.xlsx"):
                    with ZipFile(BytesIO(files[name])) as package:
                        xml = b" ".join(package.read(f) for f in package.namelist() if f.endswith(".xml"))
                    if name != "estimate.xlsx":
                        self.assertIn(customer.encode(), xml)
                    self.assertNotIn(other.encode(), xml)
                    self.assertIn(row["accent"].encode(), xml)
                    for foreign in catalog:
                        if foreign != row:
                            self.assertNotIn(foreign["accent"].encode(), xml)
                slides = Presentation(BytesIO(files["proposal.pptx"])).slides
                target = next(
                    s
                    for p in slides
                    for s in p.shapes
                    if s.name.startswith("input.") and s.name.endswith(".basis")
                )
                key = target.name.split(".")[1]
                target.text = ""
                (issue,) = check_inputs("proposal.pptx", slides, state["brief"], result(state))
                self.assertEqual(issue["code"], "MISSING_CALCULATION_INPUT")
                self.assertEqual(issue["ref"], ledger["entries"][key]["ref"])

    def test_actor_change_while_extracting_discards_private_fragments(self):
        self.create()
        (self.w.inbox / "source.txt").write_text("private content")

        def read_fragments(*_):
            self.issue(subject="substitute")
            yield "line-1", "private content"

        with patch("nexusmith.intake.fragments", side_effect=read_fragments), (
            self.assertRaisesRegex(Problem, "GRANT_CHANGED")
        ):
            command("extract", self.case, "source.txt")

    def test_both_hosts_recheck_the_actor_before_dispatch_and_after_return(self):
        from nexusmith.brief import ROSTER
        from nexusmith.parallel import Coordinator
        from tests.test_parallel import RecordingHost

        for name in ("codex", "claude"):
            for timing in ("queued", "in_flight"):
                with self.subTest(host=name, timing=timing):
                    self.issue()
                    self.case = self.root / f"{name}-{timing}"
                    workspace = Workspace(self.case)
                    policy = self.root / "model-policy.json"
                    policy.write_bytes(encoded([{
                        "project": "alpha", "customer": "client", "purpose": "internal_analysis",
                        "audience": "internal", "host": name, "model": "fixture", "endpoint": "default",
                        "roles": list(ROSTER), "scopes": ["internal"],
                    }]))
                    self.create("--model-policy", policy)
                    host = RecordingHost()
                    host.name = name
                    if timing == "queued":
                        host.check = lambda: self.issue(subject="substitute")
                    else:
                        host.hook = lambda *_: self.issue(subject="substitute")
                    with (
                        patch.dict(os.environ, OPENAI_BASE_URL="default", ANTHROPIC_BASE_URL="default"),
                        self.assertRaisesRegex(Problem, "GRANT_CHANGED"),
                    ):
                        Coordinator(workspace, host, jobs=1, max_runs=1).execute()
                    self.assertEqual(len(host.calls), int(timing == "in_flight"))
                    self.assertEqual(workspace.read()["submissions"], {})

    def test_role_revocation_during_resume_denies_the_result(self):
        from nexusmith.service import request

        self.create()
        state = self.w.read()

        def during_read(s, _):
            self.issue(revoked=True)
            return {"title": s["brief"]["title"]}, False

        with self.assertRaisesRegex(Problem, "GRANT_DENIED"):
            self.w.transact(request(state, "project.resume"), during_read)
        with self.assertRaisesRegex(Problem, "GRANT_DENIED"):
            self.w.read()

    def test_only_approved_procedures_survive_between_projects(self):
        from nexusmith.specialists import inputs

        for override in (
            {"state": "pending"},
            {"sanitized": False},
            {"scope": "other"},
            {"reidentification_reviewed": False},
            {"expires": self.now},
            {"approver": "author"},
        ):
            claims = self.issue(knowledge=[{**self.note, **override}])
            self.assertEqual(approved_knowledge(claims), {})
        self.issue(
            knowledge=[
                self.note,
                dict(self.note, ref="other@1", scope="other", procedure="Private customer"),
            ]
        )
        self.create("--knowledge", "guide@2")
        self.assertEqual(command("plan", self.case)["status"], "ok")
        s = self.w.read()
        self.assertNotIn("Private customer", json.dumps(s))
        task = next(key for key, item in s["tasks"].items() if item["role"] == "Q01")
        packet = inputs(s, task, result(s))
        self.assertEqual(packet["reviewed_procedures"], [
            {"ref": "guide@2", "procedure": self.note["procedure"]}
        ])
        self.assertNotIn(b"Private customer", encoded(packet))
        for data in self.w.files(s["bundle"]).values():
            self.assertNotIn(b"Private customer", data)
            if data.startswith(b"PK"):
                with ZipFile(BytesIO(data)) as archive:
                    for name in archive.namelist():
                        self.assertNotIn(b"Private customer", archive.read(name))
        self.assertFalse(source_holds(self.w, s))
        self.issue(knowledge=[])
        with self.assertRaisesRegex(Problem, "INACTIVE_KNOWLEDGE"):
            inputs(s, task, result(s))
        with self.assertRaisesRegex(Problem, "SOURCE_UNVERIFIED"):
            self.w.read(s["content_rev"])
        self.assertEqual(source_holds(self.w, s), ["guide@2"])
        self.assertIn({"code": "SOURCE_UNVERIFIED"}, verify(self.w, s))
        self.assertEqual(command("build", self.case)["status"], "needs_input")

    def test_template_priority_and_reproducibility(self):
        rows = [template("common"), template("retail", industry="retail"), template("private", "client")]
        self.assertEqual(select_template(rows, "other", "retail", "internal")["reason"], "industry")
        self.assertEqual(select_template(rows, "other", "bank", "internal")["reason"], "common")
        for catalog, version in ((rows, "private@2"), (rows + [template("other")], None)):
            with self.assertRaises(Problem):
                select_template(catalog, "other", "bank", "internal", version)
        path = self.root / "templates.json"
        path.write_bytes(encoded(rows))
        self.create("--templates", path, "--industry", "retail")
        path.write_bytes(encoded([]))
        s = self.w.read()
        self.assertFalse(verify(self.w, s))
        ledger = decode(self.w.files(s["bundle"])["ledger.json"])
        self.assertEqual(ledger["template"]["digest"], digest(rows[-1]))
        self.assertEqual(s["brief"]["profile"], "technical")

    def test_explorer_captions_and_safe_payload(self):
        self.create()
        s = self.w.read()
        s["brief"]["title"] = "Preview </script><img src=x>"
        files = explorer(s)
        self.assertNotIn(b"</script><img", files["index.html"])
        self.assertIn(b"00:00:06.000", files["comparison.vtt"])
        self.assertIn(b"21.62 months", files["comparison.vtt"])
        links = decode(files["links.json"])
        self.assertEqual(links["shots"][1]["refs"], [links["components"][k] for k in s["brief"]["metrics"]])
        self.assertIn("AS-003", links["controls"])

    def test_historical_session_coverage_is_not_a_rating(self):
        reports = sorted((ROOT.parent / "reports").glob("*/results.json"))
        result = command("scorecard", *reports)
        self.assertEqual((result["total"], result["sessions"], len(result["untested"])), (83, 236, 68))
        self.assertEqual(result["passed"], [])
        self.assertEqual(len(result["unrated"]), 83)

    def test_scores_regression_and_duplicate_report(self):
        reports = []
        scores = {}
        for i in range(2):
            path = self.root / f"run{i}.json"
            row = {
                "id": str(i),
                "role": "A01",
                "host": "codex",
                "model": "version" + str(i),
                "guide": assignment("A01")[0]["id"],
                "prompt": digest(assignment("A01")[1]),
                "case": digest(CASE),
                "seconds": 2,
                "answer": {
                    "refs": ["F-001"],
                    "finding": "Claim",
                    "missing": "Details",
                    "counterexample": "Exception",
                    "escalation": "Review",
                },
            }
            path.write_bytes(encoded({"trial": row}))
            reports.append(path)
            scores[str(i)] = {
                "reviewer": "human",
                "accuracy": 2,
                "evidence": 2,
                "challenge": 2 - 2 * i,
                "scope": 2,
                "critical": False,
            }
        ratings = self.root / "ratings.json"
        ratings.write_bytes(encoded(scores))
        result = command("scorecard", *reports, "--ratings", ratings)
        self.assertEqual(result["roles"]["A01"]["quality"], "failed")
        self.assertEqual(result["regressions"][0]["criterion"], "challenge")
        self.assertEqual(result["regression_comparisons"], 1)
        scores["1"].update(challenge=2, critical=True)
        ratings.write_bytes(encoded(scores))
        critical = command("scorecard", *reports, "--ratings", ratings)
        self.assertEqual(critical["regressions"][0]["criterion"], "critical_rate")
        self.assertEqual(critical["comparisons"][-1]["critical_omissions"], 1)
        with self.assertRaisesRegex(Problem, "INVALID_TRIAL"):
            command("scorecard", *reports, *reports)

    def test_ai_opinions_never_award_human_credit_and_prioritize_blind_review(self):
        trials = [
            {
                "id": key, "role": "A01", "host": host, "model": "blind-model", "guide": assignment("A01")[0]["id"],
                "prompt": digest(assignment("A01")[1]), "case": digest(CASE), "seconds": 2,
                "answer": {
                    "refs": ["F-001"], "finding": "Review", "missing": "Baseline",
                    "counterexample": "Retry", "escalation": "Validate",
                },
            }
            for key, host in (("a", "codex"), ("b", "claude"), ("c", "claude"))
        ]
        path, ai, human = [self.root / name for name in ("trials.json", "ai.json", "human.json")]
        path.write_bytes(encoded({"benchmark_trials": trials}))
        rows = {
            t["id"]: [
                {
                    "kind": "ai", "reviewer": reviewer, "answer_digest": digest(t),
                    "accuracy": 2, "evidence": 2, "challenge": 2, "scope": 2, "critical": False,
                    "rationale": "Private interpretation",
                }
                for reviewer in ("grader-one", "grader-two")
            ]
            for t in trials
        }
        rows["a"][1]["scope"] = 1
        rows["c"][0]["critical"] = True
        ai.write_bytes(encoded(rows))
        args = ("scorecard", path, "--ai-ratings", ai)
        pack = self.root / "attention"
        result = command(*args, "--attention-only", "--review-pack", pack)
        report = result["ai_review"]
        self.assertEqual((report["covered"], report["double_checked"], report["disagreements"]), (3, 3, 2))
        self.assertEqual((report["split_verdicts"], report["critical"]), (1, 1))
        self.assertEqual(report["priority"], ["c", "a"])
        self.assertEqual(report["pending_by_reason"], {"critical": 1, "verdict": 0, "failed": 0, "scores": 1, "remainder": 1})
        self.assertNotIn("remainder", report)
        self.assertEqual(report["disagreements_by_field"]["scope"], 1)
        for group, key in (("critical", "c"), ("scores", "a")):
            folder = self.root / group
            sorted_report = command(*args, "--attention-group", group, "--review-pack", folder)
            self.assertEqual(sorted_report, result)
            self.assertEqual(list(decode((folder / "ratings.json").read_bytes())), [key])
        with self.assertRaisesRegex(Problem, "NO_ATTENTION_TRIALS"):
            command(*args, "--attention-group", "verdict", "--review-pack", self.root / "empty")
        self.assertEqual((result["rated"], result["pending_reviews"], result["passed"]), (0, 3, []))
        self.assertEqual(set(decode((pack / "ratings.json").read_bytes())), {"a", "c"})
        markup = (pack / "review.html").read_text()
        for hidden in ("blind-model", "grader-one", "Private interpretation", digest(trials[1])):
            self.assertNotIn(hidden, markup)
        human.write_bytes(encoded({"c": rows["c"][0]}))
        with self.assertRaisesRegex(Problem, "INVALID_RATING"):
            command(*args, "--ratings", human)
        human.write_bytes(encoded({"c": dict(rows["c"][0], kind="human", reviewer="analyst")}))
        reviewed = command(*args, "--ratings", human)
        self.assertEqual(reviewed["ai_review"]["priority"], ["a"])
        self.assertEqual(reviewed["failed"], ["A01"])
        for change, error in (
            ({"reviewer": "ＧＲＡＤＥＲ_one"}, "DUPLICATE_AI_REVIEWER"),
            ({"answer_digest": "stale"}, "STALE_AI_RATING"),
            ({"accuracy": True}, "INVALID_AI_RATING"),
            ({"kind": "human"}, "INVALID_AI_RATING"),
        ):
            ai.write_bytes(encoded({"a": [rows["a"][0], dict(rows["a"][1], **change)]}))
            with self.assertRaisesRegex(Problem, error):
                command(*args)

    def test_review_groups_cover_each_ungraded_current_answer_once(self):
        current_guide = assignment("A01")[0]["id"]

        def trial(key, host, guide=current_guide):
            return {
                "id": key, "role": "A01", "host": host, "model": "blind-model", "guide": guide,
                "prompt": digest(assignment("A01")[1]), "case": digest(CASE), "seconds": 2,
                "answer": {
                    "refs": ["F-001"], "finding": "Review", "missing": "Baseline",
                    "counterexample": "Retry", "escalation": "Validate",
                },
            }

        def grade(key, reviewer, **change):
            return {
                "kind": "ai", "reviewer": reviewer, "answer_digest": digest(trials[key]), "accuracy": 2,
                "evidence": 2, "challenge": 2, "scope": 2, "critical": False,
                "rationale": "Private interpretation", **change,
            }

        hosts = ("codex", "claude")
        trials = {key: trial(key, hosts[i % 2]) for i, key in enumerate("abcdefgh")}
        trials["old"] = trial("old", "codex", "A01@0")
        path, ai, human = [self.root / name for name in ("trials.json", "ai.json", "human.json")]
        path.write_bytes(encoded({"benchmark_trials": list(trials.values())}))
        rows = {
            "a": [grade("a", "one", critical=True), grade("a", "two")],
            "b": [grade("b", "one", accuracy=0), grade("b", "two")],
            "c": [grade("c", "one", accuracy=0), grade("c", "two", accuracy=0)],
            "d": [grade("d", "one", scope=1), grade("d", "two")],
            "e": [grade("e", "one"), grade("e", "two")],
            "f": [grade("f", "one")],
            "h": [grade("h", "one", critical=True), grade("h", "two")],
            "old": [grade("old", "one", critical=True), grade("old", "two")],
        }
        ai.write_bytes(encoded(rows))
        human.write_bytes(encoded({"h": dict(rows["h"][1], kind="human", reviewer="analyst")}))
        args = ("scorecard", path, "--ai-ratings", ai, "--ratings", human)
        expected = {"critical": ["a"], "verdict": ["b"], "failed": ["c"], "scores": ["d"],
                    "remainder": ["e", "f", "g"]}
        seen = []
        for group, keys in expected.items():
            folder = self.root / group
            result = command(*args, "--attention-group", group, "--pending-only", "--review-pack", folder)
            self.assertEqual(list(decode((folder / "ratings.json").read_bytes())), keys)
            self.assertEqual(list(decode((folder / "answers.json").read_bytes())["answers"]), keys)
            seen += keys
            for name in ("review.html", "answers.json", "ratings.json"):
                text = (folder / name).read_text()
                for hidden in ("blind-model", "Private interpretation", '"one"', "codex", "claude"):
                    self.assertNotIn(hidden, text)
        report = result["ai_review"]
        self.assertEqual(report["pending_by_reason"], {k: len(v) for k, v in expected.items()})
        self.assertEqual(report["priority"], ["a", "b", "c", "d"])
        self.assertNotIn("remainder", report)
        pending = sorted(k for role in result["roles"].values() for k in role["pending_reviews"])
        self.assertEqual((sorted(seen), result["pending_reviews"]), (pending, len(seen)))
        self.assertEqual(sum(report["pending_by_reason"].values()), result["pending_reviews"])
        self.assertEqual(result, command(*args))
        priority = self.root / "priority"
        command(*args, "--attention-only", "--review-pack", priority)
        self.assertEqual(list(decode((priority / "ratings.json").read_bytes())), ["a", "b", "c", "d"])
        for flags, error in (
            (("--attention-only", "--attention-group", "remainder"), "CONFLICTING_FILTERS"),
            (("--attention-group", "remainder"), "REVIEW_PACK_REQUIRED"),
        ):
            with self.assertRaisesRegex(Problem, error):
                command(*args, *flags, *(("--review-pack", self.root / "no") if "only" in flags[0] else ()))
        with self.assertRaisesRegex(Problem, "AI_RATINGS_REQUIRED"):
            command("scorecard", path, "--attention-group", "remainder", "--review-pack", self.root / "no")
        done = {k: dict(grade(k, "analyst"), kind="human") for k in "efgh"}
        human.write_bytes(encoded(done))
        with self.assertRaisesRegex(Problem, "NO_ATTENTION_TRIALS"):
            command(*args, "--attention-group", "remainder", "--review-pack", self.root / "no")
        self.assertEqual(command(*args)["ai_review"]["pending_by_reason"]["remainder"], 0)
        human.write_bytes(encoded({}))
        for change, error in (
            ({"g": [dict(grade("g", "one"), answer_digest="stale")]}, "STALE_AI_RATING"),
            ({"gone": [grade("g", "one")]}, "UNKNOWN_TRIAL"),
        ):
            ai.write_bytes(encoded(rows | change))
            with self.assertRaisesRegex(Problem, error):
                command(*args, "--attention-group", "remainder", "--review-pack", self.root / "no")
        ai.write_bytes(encoded(rows))
        from nexusmith import evaluation

        def unsaved(doc, rows=evaluation.observations):
            yield from rows(doc)
            if "benchmark_trials" not in doc:
                return
            yield {k: trials["g"][k] for k in ("role", "host", "model", "guide", "case", "seconds")} | {"id": "x"}

        with patch.object(evaluation, "observations", unsaved):
            self.assertEqual(command(*args)["ai_review"]["pending_by_reason"]["remainder"], 4)
            with self.assertRaisesRegex(Problem, "INVALID_TRIAL"):
                command(*args, "--attention-group", "remainder", "--review-pack", self.root / "no")
        self.assertFalse((self.root / "no").exists())
        command(*args, "--attention-group", "remainder", "--review-pack", self.root / "no")
        self.assertEqual(list(decode((self.root / "no" / "ratings.json").read_bytes())), ["e", "f", "g"])

    def test_partial_blind_grading_and_independent_invoices(self):
        trial = {
            "id": "a",
            "role": "A01",
            "host": "codex",
            "model": "model-one",
            "guide": assignment("A01")[0]["id"],
            "prompt": digest(assignment("A01")[1]),
            "case": digest(CASE),
            "seconds": 3,
            "answer": {
                "refs": ["F-001"],
                "finding": "</script><em>untrusted</em>",
                "missing": "Unknown",
                "counterexample": "Exception",
                "escalation": "Review",
            },
        }
        other = dict(trial, id="b", host="claude", model="model-two")
        path, scores, bills = [self.root / name for name in ("runs.json", "scores.json", "bills.json")]
        path.write_bytes(encoded({"trial": trial}))
        grade = {
            "reviewer": "fixture",
            "critical": False,
            "accuracy": 2,
            "evidence": 2,
            "challenge": 2,
            "scope": 2,
        }
        scores.write_bytes(encoded({"a": dict(grade, answer_digest=digest(trial))}))
        args = ("scorecard", path, "--ratings", scores)
        self.assertNotIn("A01", command(*args)["passed"])
        path.write_bytes(encoded({"benchmark_trials": [trial, other]}))
        bills.write_bytes(encoded({"b": {"source": "private billing reference", "yen": 70}}))
        pack = self.root / "blind"
        form = self.root / "missing.json"
        partial = command(*args, "--bills", bills, "--review-pack", pack, "--bill-template", form)
        self.assertEqual(partial["missing_invoices"], 1)
        self.assertEqual(decode(form.read_bytes()), {"a": {"yen": None, "source": None}})
        self.assertEqual(form.stat().st_mode & 0o077, 0)
        with self.assertRaisesRegex(Problem, "INVALID_BILL"):
            command(*args, "--bills", form)
        self.assertEqual((partial["rated"], partial["billed"]), (1, 1))
        self.assertEqual((partial["current_sessions"], partial["pending_reviews"]), (2, 1))
        self.assertIsNone(partial["invoice_total_yen"])
        self.assertNotIn("private billing reference", json.dumps(partial))
        self.assertEqual(partial["roles"]["A01"]["pending_reviews"], ["b"])
        pending = self.root / "pending"
        only = command(*args, "--pending-only", "--review-pack", pending)
        self.assertEqual(only["pending_reviews"], 1)
        self.assertEqual(list(decode((pending / "answers.json").read_bytes())["answers"]), ["b"])
        self.assertEqual(list(decode((pending / "ratings.json").read_bytes())), ["b"])
        self.assertNotIn(digest(trial), (pending / "review.html").read_text())
        with self.assertRaisesRegex(Problem, "REVIEW_PACK_REQUIRED"):
            command(*args, "--pending-only")
        extra = self.root / "second.json"
        extra.write_bytes(encoded({"b": dict(grade, answer_digest=digest(other))}))
        merged = command(*args, "--ratings", extra, "--ratings", scores)
        self.assertEqual(merged["rated"], 2)
        self.assertEqual(merged["passed"], ["A01"])
        extra.write_bytes(encoded({"a": dict(grade, critical=True)}))
        with self.assertRaisesRegex(Problem, "RATING_CONFLICT"):
            command(*args, "--ratings", extra)
        markup = (pack / "review.html").read_text()
        for hidden in ("model-one", "claude", "codex", "private billing reference", "</script><em>"):
            self.assertNotIn(hidden, markup)
        bills.write_bytes(encoded({"a": {"source": "line A", "yen": 0}, "b": {"source": "line B", "yen": 70}}))
        scores.write_bytes(encoded({"a": dict(grade, answer_digest=digest(trial)), "b": grade}))
        complete = command(*args, "--bills", bills)
        self.assertEqual(complete["invoice_total_yen"], 70)
        self.assertEqual(complete["passed"], ["A01"])
        with self.assertRaisesRegex(Problem, "NO_PENDING_TRIALS"):
            command(*args, "--pending-only", "--review-pack", self.root / "empty")
        self.assertFalse((self.root / "empty").exists())
        for prompt in (None, digest("Different prompt")):
            path.write_bytes(encoded({"benchmark_trials": [dict(trial, prompt=prompt), other]}))
            with self.assertRaisesRegex(Problem, "TRIAL_PROMPT_MISMATCH"):
                command("scorecard", path)
        trial["answer"]["finding"] = "Changed after scoring"
        path.write_bytes(encoded({"benchmark_trials": [trial, other]}))
        with self.assertRaisesRegex(Problem, "STALE_RATING"):
            command(*args)
        trial["answer"]["finding"] = " "
        path.write_bytes(encoded({"benchmark_trials": [trial, other]}))
        with self.assertRaisesRegex(Problem, "INVALID_TRIAL"):
            command(*args)

    def test_independent_pilot_page_never_records_a_review(self):
        self.create()
        page = self.root / "review.html"
        reply = command("pilot", self.case, "--review-page", page)
        self.assertIsNone(reply["result"]["human_review"])
        self.assertFalse(reply["result"]["pilot_complete"])
        self.assertIn("active_minutes", page.read_text())
        self.assertIn('id="transfer" disabled', page.read_text())
        self.assertNotIn("localStorage", page.read_text())
        self.assertEqual(page.stat().st_mode & 0o077, 0)
        with self.assertRaises(FileExistsError):
            command("pilot", self.case, "--review-page", page)

    def test_collection_template_is_private_and_cannot_be_reported_as_data(self):
        form = self.root / "measurement.json"
        self.assertFalse(command("outcomes", "--template", form)["eligible_for_business_reporting"])
        self.assertEqual(form.stat().st_mode & 0o077, 0)
        data = decode(form.read_bytes())
        self.assertEqual(len(data["cases"]), 3)
        self.assertIsNone(data["cases"][0]["before"]["research"])
        with self.assertRaisesRegex(Problem, "INVALID_PLAN"):
            command("outcomes", form)
        with self.assertRaises(FileExistsError):
            command("outcomes", "--template", form)

    def test_outcomes_prevents_double_attribution_and_future_observations(self):
        data = decode((ROOT.parent / "tests/fixtures/outcomes.json").read_bytes())
        old, new = data["cohorts"]
        for kind in ("deals", "proposals"):
            saved = old[kind][-1]["id"]
            old[kind][-1]["id"] = new[kind][-1]["id"]
            with self.assertRaisesRegex(Problem, "DUPLICATE_COHORT_ID"):
                summarize(data)
            old[kind][-1]["id"] = saved
        data.update(fictional=False, as_of="2100-01-01")
        future = summarize(data)
        self.assertIn("future_observation", future["limitations"])
        self.assertIsNone(future["verified_targets"]["30"])
        self.assertIsNone(future["deal_count_change"])
        old["end"] = "2026-01-02"
        with self.assertRaisesRegex(Problem, "INVALID_PERIOD"):
            summarize(data)

    def test_simulated_and_measured_costs_do_not_mix(self):
        sample = decode((ROOT.parent / "tests/fixtures/outcomes.json").read_bytes())
        for fictional in (True, False):
            for amount in (0, 100, None):
                with self.subTest(fictional=fictional, amount=amount):
                    rows = [dict(row, yen=amount) for row in sample["cases"]]
                    values = dict(sample, cases=rows, fictional=fictional)
                    result = summarize(values)
                    total = None if amount is None else amount * len(rows)
                    self.assertEqual(result["measured_yen"], None if fictional else total)
                    self.assertEqual(result["simulated_yen"], total if fictional else None)
                    if fictional:
                        self.assertFalse(result["eligible_for_business_reporting"])
                        self.assertFalse(any(result["verified_targets"].values()))
                    rows[0]["comparable"] = False
                    limited = summarize(values)
                    self.assertIsNone(limited["simulated_yen"])
                    self.assertIsNone(limited["measured_yen"])

    def test_fictional_matched_cohort_omits_ids_and_unknowns(self):
        data = decode((ROOT.parent / "tests/fixtures/outcomes.json").read_bytes())
        report = summarize(data)
        self.assertEqual(report["reduction_percent"], 40)
        self.assertEqual(report["targets"], {"30": True, "50": False})
        self.assertEqual(report["verified_targets"], {"30": None, "50": None})
        self.assertEqual(report["current"]["deals"], 2)
        self.assertEqual(report["current"]["duplicate_records"], 1)
        self.assertEqual(report["conversion_change_points"], 33.33)
        duplicate = data["cohorts"][1]["deals"][1]
        duplicate["qualified"] = False
        with self.assertRaisesRegex(Problem, "CONFLICTING_DEAL"):
            summarize(data)
        duplicate["qualified"] = True
        self.assertIsNone(report["measured_yen"])
        self.assertNotIn("fictional-1", json.dumps(report))
        incomplete = dict(data, fictional=False)
        self.assertFalse(summarize(incomplete)["eligible_for_business_reporting"])
        incomplete["cases"] = [dict(row, yen=100) for row in data["cases"]]
        self.assertTrue(summarize(incomplete)["eligible_for_business_reporting"])
        self.assertEqual(summarize(incomplete)["verified_targets"], report["targets"])
        data["cases"][0]["comparable"] = False
        data["as_of"] = "2026-07-05"
        report = summarize(data)
        self.assertIsNone(report["reduction_percent"])
        self.assertIsNone(report["deal_count_change"])
        self.assertIsNone(report["conversion_change_points"])
        self.assertIsNone(report["current"]["rate"])

    def test_real_trial_records_require_human_grading(self):
        result = command("scorecard", ROOT.parent / "reports/implementation-20261225/trials.json")
        self.assertEqual(result["sessions"], 8)
        self.assertEqual(len(result["untested"]), 79)
        self.assertEqual(result["passed"], [])

    def test_separate_fit_reviews_need_matching_versions(self):
        source = {
            "provider": "scalar",
            "ref": "EXT-001@1",
            "resource": "fictional",
            "version": "test",
            "retrieved_at": "2026-12-01T02:00:00+00:00",
            "valid_until": "2100-01-01T00:00:00+00:00",
            "excerpts": {"p2": "Test configuration supports X, excludes Y"},
            "revoked": False,
        }

        def opinion(status, version="test"):
            return {
                "status": status,
                "version": version,
                "reason": "Check the test configuration",
                "ref": "EXT-001@1",
                "locator": "p2",
            }

        data = {
            "non_scalar": "Use the existing database",
            "requirements": [
                {"question": "X", "D05": opinion("met"), "D09": opinion("met")},
                {"question": "Y", "D05": opinion("unmet"), "D09": opinion("unmet")},
                {"question": "Guarantee", "D05": opinion("unverified"), "D09": opinion("met")},
                {"question": "Later version", "D05": opinion("met", "wrong"), "D09": opinion("met")},
            ],
        }
        result = requirements(data, [source])
        self.assertEqual(
            [r["status"] for r in result["requirements"]], ["met", "unmet", "unverified", "unverified"]
        )
        self.assertEqual(requirements(data, [])["requirements"][0]["status"], "unverified")

    def test_team_costs_remain_unknown_and_human_time_is_deduplicated(self):
        result = command("compare", ROOT.parent / "tests/fixtures/comparison.json")
        self.assertIsNone(result["selected"])
        self.assertEqual(result["runs"][0]["human_seconds"], 50)
        self.assertIn("cost unknown", result["runs"][1]["limitations"])

    def test_table_context_sign_and_missing_values(self):
        self.create()
        path = self.w.inbox / "cost.csv"
        path.write_text("Item,Amount (thousand JPY),Note\nA,-120,credit\nB,,pending\n")
        rows = command("extract", self.case, path.name)["fragments"]
        self.assertEqual(rows[1]["cells"][1]["raw"], "-120")
        self.assertIn("thousand", rows[1]["cells"][1]["heading"])
        self.assertTrue(rows[2]["missing_cells"])
        self.assertTrue(rows[2]["requires_confirmation"])

    def test_release_candidate_is_bound_to_sources_and_held(self):
        out = self.root / "bundle"
        r = command("candidate", ROOT.parent, "--out", out)
        self.assertEqual(r["distribution"], "held")
        self.assertTrue(command("candidate", ROOT.parent, "--check", out)["checked"])
        self.assertNotIn(b"tests/fixtures", (out / "inventory.json").read_bytes())
        for name in ("plugin.zip", "sbom.cdx.json", "inventory.json"):
            path = out / name
            data = path.read_bytes()
            path.write_bytes(data + b"changed")
            with self.assertRaisesRegex(Problem, "CANDIDATE_MISMATCH"):
                command("candidate", ROOT.parent, "--check", out)
            path.write_bytes(data)
