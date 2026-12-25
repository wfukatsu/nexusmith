import unittest
from dataclasses import replace

from nexusmith.ledger import Record
from nexusmith.project import Actor, Condition, Project

EDITOR = Actor("editor", "edit")
HUMAN = Actor("owner", "approve", proof="host:owner")
REVIEWER = Actor("inspector", "review", proof="host:inspection")
ADMIN = Actor("admin", "policy", proof="host:admin")
SECOND = Actor("second", "approve", "proof2")
WRITER = Actor("writer", "review", "proof")
NO_PROOF = Actor("owner", "approve")
SOURCE = Actor("reader", "source", "host:source")
NEW_REVIEWER = Actor("independent", "review", "host:independent")
SESSIONS = (EDITOR, HUMAN, REVIEWER, ADMIN, SECOND, WRITER, NO_PROOF, SOURCE, NEW_REVIEWER)
CHANGE = {"op": "replace", "target_ref": "F-012@1",
          "fields": {"value": "100000000"}, "reason": "revised quote"}


def example():
    return [
        Record("F-012@1", value=120000000, source="SRC-0042@1"),
        Record("F-013@1", value=550000000, source="SRC-0042@1"),
        Record("AS-001@1", value=5),
        Record("CALC-001@1", ("F-012@1", "AS-001@1"), op="multiply"),
        Record("E-003@1", ("CALC-001@1",)),
        Record("CR-001@1", ("E-003@1", "F-013@1"), op="le"),
        Record("REC-001@1", ("CR-001@1",)),
        Record("ART-001@1", ("REC-001@1", "E-003@1"), author="writer"),
        Record("ART-002@1", ("F-013@1",), author="other"),
    ]


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.p = Project(example(), conditions=[
            Condition("knowledge", "KNW-001@1", "CR-001", expires_at=200),
            Condition("legal", "opinion-1", "REC-001"),
            Condition("permission", "read-contract", "F-012"),
        ], actors=SESSIONS, clock=lambda: self.now)
        self.release("PKG-001", "ART-001@1")
        self.release("PKG-002", "ART-002@1", SECOND)

    def release(self, package, ref, approver=HUMAN):
        self.p.prepare(EDITOR, package, (ref,))
        self.p.review(REVIEWER, package)
        self.p.approve(approver, package)
        self.assertTrue(self.p.can_handover(package))

    def adopt(self):
        plan = self.p.preview(EDITOR, [CHANGE])
        self.p.approve_change(HUMAN, plan)
        self.p.apply(EDITOR, plan)

    def test_at36_rebind_follow_edges_and_preserve_decision(self):
        self.p.decide(HUMAN, "DEC-001", ("REC-001@1",), "previous budget")
        self.p.detect(SOURCE, "F-012@1", "SRC-0042@2", "change_detected", value=100000000)
        plan = self.p.preview(EDITOR, [CHANGE])
        self.assertEqual(dict(plan.replacements), {
            f"{key}@1": f"{key}@2" for key in ("F-012", "CALC-001", "E-003", "CR-001")})
        self.assertEqual(plan.review, ("REC-001",))
        self.assertEqual(plan.artifacts, ("ART-001",))
        self.assertEqual(self.p.current("E-003").value, 600000000)
        self.p.approve_change(HUMAN, plan)
        self.p.apply(EDITOR, plan)
        self.assertEqual(self.p.current("F-012").source, "SRC-0042@2")
        self.assertEqual(self.p.current("E-003").value, 500000000)
        self.assertIs(self.p.current("CR-001").value, True)
        self.assertEqual(self.p.current("F-013").ref, "F-013@1")
        self.assertEqual(self.p.current("ART-002").ref, "ART-002@1")
        self.assertEqual(self.p.history("DEC-001@1").inputs, ("REC-001@1",))
        self.assertEqual(self.p.history("REC-001@1").inputs, ("CR-001@1",))
        self.assertEqual(self.p.history("E-003@1").value, 600000000)
        self.assertEqual(self.p.values(), self.p.recalculate_all())
        self.assertFalse(self.p.can_handover("PKG-001"))
        self.assertTrue(self.p.can_handover("PKG-002"))

    def test_at36_diamond_and_repeated_correction(self):
        p = Project(example(), actors=SESSIONS)
        changes = [CHANGE, dict(CHANGE, target_ref="F-013@1", fields={"value": "490000000"})]
        plan = p.preview(EDITOR, changes)
        p.approve_change(HUMAN, plan)
        p.apply(EDITOR, plan)
        self.assertEqual(p.current("CR-001").inputs, ("E-003@2", "F-013@2"))
        self.assertIs(p.current("CR-001").value, False)
        next_plan = p.preview(EDITOR, [dict(CHANGE, target_ref="F-012@2",
                                             fields={"value": "110000000"})])
        self.assertIn("REC-001", next_plan.review)
        self.assertEqual(p.values(), p.recalculate_all())

    def test_at37_hold_before_adoption_and_recheck_if_retained(self):
        before = self.p.events
        self.p.detect(SOURCE, "F-012@1", "SRC-0042@2", "change_detected", value=100000000)
        self.assertFalse(self.p.can_handover("PKG-001"))
        self.assertTrue(self.p.can_handover("PKG-002"))
        self.assertEqual(self.p.current("F-012").value, 120000000)
        self.p.retain(HUMAN, "F-012@1", "SRC-0042@2", "different contract")
        self.assertFalse(self.p.can_handover("PKG-001"))
        self.p.review(REVIEWER, "PKG-001")
        self.assertFalse(self.p.can_handover("PKG-001"))
        self.p.approve(HUMAN, "PKG-001")
        self.assertTrue(self.p.can_handover("PKG-001"))
        self.assertEqual(self.p.events[:len(before)], before)

    def test_at37_unrelated_and_unresolved_sources(self):
        self.p.detect(SOURCE, "F-012@1", "SRC-0042@2", "unchanged", value=120000000)
        self.assertTrue(self.p.can_handover("PKG-001"))
        for state in ("pending_confirmation", "disputed", "unavailable"):
            self.p.detect(SOURCE, "F-012@1", "SRC-0042@3", state)
            self.assertFalse(self.p.can_handover("PKG-001"))
        with self.assertRaises(ValueError):
            self.p.retain(HUMAN, "F-012@1", "SRC-0042@2", "stale")
        self.assertFalse(self.p.can_handover("PKG-001"))

    def test_at37_adoption_requires_new_artifact_review_and_approval(self):
        self.p.detect(SOURCE, "F-012@1", "SRC-0042@2", "change_detected", value=100000000)
        self.adopt()
        self.assertFalse(self.p.can_produce("REC-001@1"))
        with self.assertRaises(PermissionError):
            self.p.revise(HUMAN, "ART-001@1", ("REC-001@1", "E-003@2"))
        self.p.revise(HUMAN, "REC-001@1", ("CR-001@2",))
        self.assertTrue(self.p.can_produce("REC-001@2"))
        self.p.revise(HUMAN, "ART-001@1", ("REC-001@2", "E-003@2"))
        self.release("PKG-003", "ART-001@2")
        self.assertFalse(self.p.can_handover("PKG-001"))
        self.assertTrue(self.p.can_handover("PKG-002"))

    def test_at37_new_observation_rejects_stale_adoption(self):
        self.p.detect(SOURCE, "F-012@1", "SRC-0042@2", "change_detected", value=100000000)
        plan = self.p.preview(EDITOR, [CHANGE])
        self.p.approve_change(HUMAN, plan)
        self.p.detect(SOURCE, "F-012@1", "SRC-0042@3", "pending_confirmation")
        with self.assertRaises(PermissionError):
            self.p.apply(EDITOR, plan)
        self.p.retain(HUMAN, "F-012@1", "SRC-0042@3", "wrong period", reject=True)
        self.assertEqual(self.p.events[-1].action, "rejected")
        self.assertFalse(self.p.can_handover("PKG-001"))

    def test_at37_return_to_original_value_keeps_hold_and_supersedes_quote(self):
        self.p.detect(SOURCE, "F-012@1", "SRC-0042@2", "change_detected", value=100000000)
        plan = self.p.preview(EDITOR, [CHANGE])
        self.p.approve_change(HUMAN, plan)
        self.p.detect(SOURCE, "F-012@1", "SRC-0042@3", "unchanged", value=120000000)
        with self.assertRaises(PermissionError):
            self.p.apply(EDITOR, plan)
        self.p.retain(HUMAN, "F-012@1", "SRC-0042@3", "latest quote confirmed")
        self.assertFalse(self.p.can_handover("PKG-001"))

    def test_at38_deny_protected_types_before_any_write(self):
        before = self.p.events
        for kind in ("APR", "POL", "DEC", "REV", "FND", "OP", "RUN", "PKG", "VER", "CHG"):
            for op in ("add", "replace", "retire"):
                change = ({"op": op, "type": kind, "temp_id": "temp", "fields": {"value": "1"}}
                          if op == "add" else {"op": op, "target_ref": kind + "-001@1", "reason": "test"})
                if op == "replace":
                    change["fields"] = {"value": "1"}
                for batch in ([change], [CHANGE, change]):
                    with self.subTest(kind=kind, op=op, size=len(batch)), self.assertRaises(PermissionError):
                        self.p.preview(EDITOR, batch)
        for change in (dict(CHANGE, fields={"value": "1", "status": "approved"}),
                       dict(CHANGE, target_ref="APR-001@1"), dict(CHANGE, type="APR")):
            with self.assertRaises(PermissionError):
                self.p.preview(EDITOR, [change])
        self.assertEqual(self.p.events, before)
        self.assertEqual(self.p.current("F-012").ref, "F-012@1")
        self.assertTrue(self.p.can_handover("PKG-001"))

    def test_at38_only_source_reader_can_attest_to_a_quote(self):
        with self.assertRaises(PermissionError):
            self.p.detect(EDITOR, "F-012@1", "SRC-0042@2", "unchanged", value=120000000)
        self.p.detect(SOURCE, "F-012@1", "SRC-0042@2", "change_detected", value=100000000)
        with self.assertRaises(PermissionError):
            self.p.preview(EDITOR, [dict(CHANGE, fields={"value": "1"})])
        with self.assertRaises(ValueError):
            self.p.detect(SOURCE, "F-012@1", "SRC-0042@1", "unchanged", value=120000000)
        self.assertFalse(self.p.can_handover("PKG-001"))

    def test_at38_dedicated_paths_and_recheck_at_apply(self):
        plan = self.p.preview(EDITOR, [CHANGE])
        with self.assertRaises(PermissionError):
            self.p.apply(EDITOR, plan)
        with self.assertRaises(PermissionError):
            self.p.approve_change(NO_PROOF, plan)
        with self.assertRaises(PermissionError):
            self.p.approve_change(replace(HUMAN), plan)
        with self.assertRaises(PermissionError):
            self.p.decide(EDITOR, "DEC-001", ("REC-001@1",), "invalid")
        with self.assertRaises(PermissionError):
            self.p.invalidate(EDITOR, "permission", "read-contract", "invalid")
        self.p.prepare(EDITOR, "PKG-003", ("ART-001@1",))
        with self.assertRaises(PermissionError):
            self.p.review(WRITER, "PKG-003")
        self.p.approve_change(HUMAN, plan)
        with self.assertRaises(PermissionError):
            self.p.apply(Actor("editor", "view"), plan)
        with self.assertRaises(PermissionError):
            self.p.apply(EDITOR, replace(plan, review=()))
        self.assertEqual(self.p.current("F-012").ref, "F-012@1")

    def test_reject_non_mapping_change_before_preview(self):
        with self.assertRaisesRegex(TypeError, "invalid change"):
            self.p.preview(EDITOR, [None])

    def test_at38_only_allowed_leaf_fields_can_be_added_or_retired(self):
        for changes in ([{"op": "add", "type": "AS", "temp_id": "tmp", "fields": {"value": "2.5"}}],
                        [{"op": "retire", "target_ref": "AS-002@1", "reason": "not used"}]):
            plan = self.p.preview(EDITOR, changes)
            self.p.approve_change(HUMAN, plan)
            self.p.apply(EDITOR, plan)
        self.assertNotIn("AS-002", self.p.values())
        self.assertEqual(self.p.history("AS-002@1").value, 2.5)
        with self.assertRaises(ValueError):
            self.p.preview(EDITOR, [{"op": "retire", "target_ref": "F-012@1", "reason": "used"}])

    def test_at41_revoked_after_preview_prevents_apply(self):
        for kind, key in (("permission", "read-contract"), ("approver", "owner")):
            with self.subTest(kind=kind):
                p = Project(example(), [Condition("permission", "read-contract", "F-012")],
                            actors=SESSIONS)
                plan = p.preview(EDITOR, [CHANGE])
                p.approve_change(HUMAN, plan)
                p.invalidate(ADMIN, kind, key, "revoked")
                with self.assertRaises(PermissionError):
                    p.apply(EDITOR, plan)
                self.assertEqual(p.current("F-012").ref, "F-012@1")

    def test_at41_revoked_approver_blocks_only_affected_packages(self):
        before = self.p.events
        self.p.invalidate(ADMIN, "approver", "owner", "qualification revoked")
        self.assertFalse(self.p.can_handover("PKG-001"))
        self.assertTrue(self.p.can_handover("PKG-002"))
        self.assertEqual(self.p.events[:len(before)], before)
        self.assertIn("qualification revoked", self.p.reasons("PKG-001"))
        with self.assertRaises(PermissionError):
            self.p.approve(HUMAN, "PKG-001")
        self.p.approve(SECOND, "PKG-001")
        self.assertTrue(self.p.can_handover("PKG-001"))
        self.p.invalidate(ADMIN, "approval", "PKG-001", "withdrawn")
        self.assertFalse(self.p.can_handover("PKG-001"))
        self.assertTrue(self.p.can_handover("PKG-002"))

    def test_at42_clock_expiry_at_handover_and_resume(self):
        values = self.p.values()
        self.now = 200
        self.assertFalse(self.p.can_produce("REC-001@1"))
        self.assertFalse(self.p.can_handover("PKG-001"))
        self.assertTrue(self.p.can_handover("PKG-002"))
        impacted = self.p.refresh()
        for target in ("CR-001", "REC-001", "ART-001", "PKG-001"):
            self.assertIn(target, impacted)
            self.assertIn("KNW-001@1", " ".join(impacted[target]))
        self.assertNotIn("ART-002", impacted)
        self.assertEqual(values, self.p.values())

    def test_at42_loss_of_review_independence_or_knowledge(self):
        self.p.invalidate(ADMIN, "independence", "ART-001@1", "reviewer became author")
        self.assertFalse(self.p.can_handover("PKG-001"))
        self.assertTrue(self.p.can_handover("PKG-002"))
        with self.assertRaises(PermissionError):
            self.p.review(REVIEWER, "PKG-001")
        self.p.review(NEW_REVIEWER, "PKG-001")
        self.assertFalse(self.p.can_handover("PKG-001"))
        self.p.approve(HUMAN, "PKG-001")
        self.assertTrue(self.p.can_handover("PKG-001"))
        self.p.invalidate(ADMIN, "knowledge", "KNW-001@1", "retired")
        self.p.invalidate(ADMIN, "legal", "opinion-1", "withdrawn")
        self.assertIn("retired", self.p.reasons("REC-001"))
        self.assertIn("withdrawn", self.p.reasons("PKG-001"))
