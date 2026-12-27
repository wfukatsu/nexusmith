"""A synthetic registry and detached procedure never confer real reuse approval."""

import os
import unittest
from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile

from nexusmith.brief import ROOT, Problem, decode, digest, encoded
from nexusmith.changes import result
from nexusmith.specialists import Host, inputs
from tests import test_rollout
from tests.fictional_controls import create
from tests.test_operations import command


class KnowledgeIsolation(unittest.TestCase):
    @patch.dict(os.environ, NEXUSMITH_AUTHORITY="", NEXUSMITH_KEY_REF="")
    def test_reviewed_procedure_across_customers_and_all_registered_uses(self):
        issuer = test_rollout.Rollout()
        issuer.setUp()
        self.addCleanup(issuer.doCleanups)
        customer, source = "fictional-cobalt", "SYN-QUOTE-87431"
        markers = (customer.encode(), source.encode())

        def clean(data):
            for marker in markers:
                self.assertNotIn(marker, data)

        # Challenge the boundary with private identifiers in both the source and issuer metadata.
        note = dict(issuer.note, owner=customer, test=source)
        candidate = issuer.root / "candidate.json"
        candidate.write_bytes(encoded({
            "procedure": note["procedure"], "identifiers": [customer, source], "combinations": [],
        }))
        pack = issuer.root / "review"
        command("knowledge-screen", candidate, "--review-pack", pack)
        review = pack / "review.json"
        clean(review.read_bytes())
        review.write_bytes(encoded(dict(
            decode(review.read_bytes()), reviewer=note["reviewer"], findings=[],
            names_checked=True, numbers_checked=True, identifiers_checked=True, combinations_checked=True,
        )))
        args = ("knowledge-screen", candidate, "--owner", customer, "--review", review)
        command(*args, "--approval-pack", pack / "decision")
        form = pack / "decision/approval.json"
        decision = dict(decode(form.read_bytes()), decision="approve", **{
            k: note[k] for k in ("approver", "ref", "scope", "expires")
        })
        form.write_bytes(encoded(decision))
        clean(form.read_bytes())
        note["approval_digest"] = digest(decision)

        brief = decode((ROOT / "examples/maintenance.json").read_bytes())
        brief["nodes"]["F-012"]["source"] = f"{customer} {source}"
        original = issuer.root / "source.json"
        original.write_bytes(encoded(brief))
        issuer.issue(customer_id=customer, knowledge=[note])
        command("run", original, "--customer", customer, "--project", "alpha", "--mode", "Auto",
                "--out", issuer.case, "--authority", issuer.authority, "--knowledge", note["ref"])
        origin = issuer.w.read()
        for marker in markers:
            self.assertIn(marker, issuer.w.files(origin["bundle"])["ledger.json"])

        issuer.grant = issuer.root / "second-grant.json"
        issuer.authority.write_bytes(encoded(dict(decode(issuer.authority.read_bytes()), grant=str(issuer.grant))))
        scope = {"customer_id": "fictional-amber", "project_id": "beta"}
        issuer.issue(**scope, knowledge=[note])
        other = create(issuer.root / "other", "fictional-amber", "beta", "--authority", issuer.authority,
                       "--knowledge", note["ref"])
        self.assertTrue(command(*args, "--approval", form, "--project", other.root)["approved"])
        self.assertEqual(command("plan", other.root)["status"], "ok")
        state = other.read()
        clean(encoded(state))
        files = other.files(state["bundle"])
        self.assertEqual(len(files), 7)
        for data in files.values():
            clean(data)
            if data.startswith(b"PK"):
                with ZipFile(BytesIO(data)) as archive:
                    for part in archive.namelist():
                        clean(archive.read(part))
        self.assertTrue(state["tasks"])
        for key in state["tasks"]:
            packet = inputs(state, key, result(state), files)
            packet.update(run_id="synthetic", input_digest=digest(packet))
            for host in ("codex", "claude"):
                with patch.object(Host, "structured") as capture:
                    Host(host).run(packet, None)
                    prompt, schema = capture.call_args.args[:2]
                    self.assertIn(note["procedure"], prompt)
                    clean(encoded([prompt, schema]))

        ids = [origin["project_uid"], state["project_uid"]]
        registry = issuer.root / "registry.json"
        registry.write_bytes(encoded({"ref": note["ref"], "projects": ids}))
        impact = ("knowledge-impact", note["ref"], issuer.case, other.root, "--registry", registry)
        self.assertTrue(command(*impact)["all_active_and_accounted_for"])
        for change in ({"ref": "guide@3"}, {"state": "revoked"}, {"state": "retired"}, {"expires": issuer.now - 1}):
            with self.subTest(change=change):
                issuer.issue(**scope, knowledge=[dict(note, **change)])
                audit = command(*impact)
                clean(encoded(audit))
                self.assertTrue(audit["inventory"]["matched"])
                self.assertEqual(audit["reassess"], [ids[1]])
                self.assertFalse(audit["uses"][ids[0]]["held"])
                self.assertIsNone(command("resume", other.root)["result"]["bundle"])
                with self.assertRaisesRegex(Problem, "INACTIVE_KNOWLEDGE"):
                    inputs(state, next(iter(state["tasks"])), result(state), files)
                self.assertEqual(command("build", other.root)["status"], "needs_input")
