import json
from itertools import permutations
import tempfile
import unittest
from pathlib import Path

from nexusmith.artifacts import Artifact, Confirmation
from nexusmith.project import Condition, Project
from tests.test_project import ADMIN, EDITOR, HUMAN, SESSIONS, SOURCE, CHANGE, example


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "proposal.json"
        self.original = {"cost": "600 million JPY", "notes": "original", "logo": "company"}
        self.bindings = {"cost": "E-003@1", "notes": "REC-001@1"}
        self.p = Project(example(), [Condition("permission", "read", "F-012")], actors=SESSIONS)

    def write(self, **edits):
        self.path.write_text(json.dumps(dict(self.original, **edits)), encoding="utf-8")

    def test_at43_create_and_import_without_touching_unknown_elements(self):
        doc = Artifact.create(self.path, self.original, self.bindings)
        self.assertEqual(doc.revision, 1)
        self.assertEqual(dict(doc.base.bindings), self.bindings)
        self.assertEqual(dict(doc.base.elements), self.original)
        before = self.path.read_bytes()
        with self.assertRaises(FileExistsError):
            Artifact.create(self.path, self.original, self.bindings)
        imported = Artifact.attach(self.path, {"cost": "E-003@1"})
        self.assertEqual(imported.unbound, ("logo", "notes"))
        with self.assertRaises(ValueError):
            imported.preview({"logo": ("new", "F-013@1")})
        self.assertEqual(self.path.read_bytes(), before)

    def test_at44_manual_merge_requires_readback_and_exact_preservation(self):
        doc = Artifact.create(self.path, self.original, self.bindings)
        self.write(notes="human")
        plan = doc.preview({"cost": ("500 million JPY", "E-003@2"), "notes": ("new", "REC-001@2")})
        self.assertEqual(plan.conflicts, ("notes",))
        for edits in ({"notes": "human"}, {"cost": "500 million JPY", "notes": "overwritten"},
                      {"cost": "500 million JPY", "notes": "human", "logo": "damaged"}):
            self.write(**edits)
            before = self.path.read_bytes()
            with self.assertRaises(ValueError):
                doc.confirm_merge(plan, keep=("notes",))
            self.assertEqual(doc.revision, 1)
            self.assertEqual(self.path.read_bytes(), before)
        self.write(cost="500 million JPY", notes="human")
        doc.confirm_merge(plan, keep=("notes",))
        self.assertEqual(doc.revision, 2)
        self.assertEqual(dict(doc.base.bindings), {"cost": "E-003@2", "notes": "REC-001@1"})
        self.assertEqual(dict(doc.base.elements)["notes"], "human")
        with self.assertRaises(ValueError):
            doc.confirm_merge(plan, keep=("notes",))

    def panel(self):
        doc = Artifact.create(self.path, self.original, self.bindings)
        self.write(notes="human")
        self.p.detect(SOURCE, "F-012@1", "SRC-0042@2", "change_detected", value=100000000)
        plan = self.p.preview(EDITOR, [CHANGE])
        return plan, Confirmation(self.p, plan, doc, {"notes": ("revisit", "REC-001@2")})

    def test_at44_only_explicit_conflict_choices_change_the_baseline(self):
        doc = Artifact.create(self.path, self.original, self.bindings)
        self.write(notes="human", cost="draft")
        plan = doc.preview({"cost": ("500 million JPY", "E-003@2"), "notes": ("original", "REC-001@2")})
        self.assertEqual(plan.conflicts, ("cost",))
        self.write(notes="human", cost="500 million JPY")
        with self.assertRaises(ValueError):
            doc.confirm_merge(plan, keep=())
        doc.confirm_merge(plan, keep=(), accept=("cost",))
        self.assertEqual(dict(doc.base.elements)["notes"], "human")
        self.assertEqual(dict(doc.base.bindings)["notes"], "REC-001@1")

    def test_at53_return_closes_display_without_consent(self):
        plan, panel = self.panel()
        panel.respond(HUMAN, panel.show("codex"), "return")
        with self.assertRaises(PermissionError):
            panel.show("claude-code")
        with self.assertRaises(PermissionError):
            self.p.apply(EDITOR, plan)

    def test_at53_host_parity_and_ledger_only_consent(self):
        plan, panel = self.panel()
        before = self.path.read_bytes()
        view = panel.show("codex")
        self.assertEqual(view.text, panel.show("claude-code").text)
        for item in ("120,000,000", "100,000,000", "600,000,000", "500,000,000", "Fail → Pass",
                     "SRC-0042@2", "REC-001", "ART-001", "ART-002", "notes", "ledger only", "external delivery"):
            self.assertIn(item, view.text)
        for action in ("details", "hold"):
            panel.respond(HUMAN, view, action)
            with self.assertRaises(PermissionError):
                self.p.apply(EDITOR, plan)
        with self.assertRaises(PermissionError):
            panel.respond(HUMAN, view, "approve")
        panel.respond(HUMAN, panel.show("claude-code"), "approve")
        self.p.apply(EDITOR, plan)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.p.current("E-003").value, 500000000)

    def test_at53_changed_file_or_source_invalidates_prior_display(self):
        plan, panel = self.panel()
        view = panel.show("codex")
        self.write(notes="edited again")
        with self.assertRaises(PermissionError):
            panel.respond(HUMAN, view, "approve")
        new = panel.show("codex")
        self.p.detect(SOURCE, "F-012@1", "SRC-0042@3", "change_detected", value=99000000)
        with self.assertRaises(PermissionError):
            panel.respond(HUMAN, new, "approve")
        with self.assertRaises(PermissionError):
            self.p.apply(EDITOR, plan)

    def test_at50_revocation_and_new_quote_while_awaiting_response(self):
        plan, panel = self.panel()
        view = panel.show("claude-code")
        self.write(notes="retained")
        before = self.path.read_bytes()
        self.p.invalidate(ADMIN, "permission", "read", "lost access")
        self.p.detect(SOURCE, "F-012@1", "SRC-0042@3", "unavailable")
        with self.assertRaises(PermissionError):
            panel.respond(HUMAN, view, "approve")
        with self.assertRaises(PermissionError):
            self.p.apply(EDITOR, plan)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.p.current("F-012").ref, "F-012@1")
        self.assertFalse(any(event.action == "change approval" for event in self.p.events))

    def test_at50_reorder_edit_revocation_and_change_after_consent(self):
        for n, order in enumerate(permutations(("edit", "revoke", "change"))):
            with self.subTest(order=order):
                self.path = self.path.with_name(f"proposal-{n}.json")
                self.p = Project(example(), [Condition("permission", "read", "F-012")], actors=SESSIONS)
                plan, panel = self.panel()
                panel.respond(HUMAN, panel.show("codex"), "approve")
                for action in order:
                    if action == "edit":
                        self.write(notes="retained")
                    elif action == "revoke":
                        self.p.invalidate(ADMIN, "permission", "read", "lost access")
                    else:
                        self.p.detect(SOURCE, "F-012@1", "SRC-0042@3", "pending_confirmation")
                before = self.path.read_bytes()
                with self.assertRaises(PermissionError):
                    self.p.apply(EDITOR, plan)
                self.assertEqual(before, self.path.read_bytes())
                self.assertEqual(self.p.current("F-012").ref, "F-012@1")
                self.assertEqual(sum(e.action == "change approval" for e in self.p.events), 1)
                self.assertFalse(any(e.action == "applied" for e in self.p.events))
