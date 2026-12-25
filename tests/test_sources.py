import unittest
from dataclasses import replace

from nexusmith.project import Actor, Project
from nexusmith.sources import (
    LegalReview,
    Quote,
    Request,
    SourceBook,
    SourceKey,
    Version,
)
from tests.test_project import CHANGE, EDITOR, HUMAN, SESSIONS, SOURCE, example

KEY = SourceKey("project", "drive", "account", "costs")
OLD = Version(KEY, "v3")
NEW = Version(KEY, "v4")
COST = Quote(120000000, "annual maintenance", "2026")
CAP = Quote(550000000, "budget", "2026-30")


def fixture():
    book = SourceBook("project")
    book.register("SRC-0042@1", OLD, {"F-012": COST, "F-013": CAP})
    return book, Project(example(), actors=SESSIONS, sources=book)


class SourceTests(unittest.TestCase):
    def test_at45_identical_resource_ids_and_all_revisions(self):
        book, project = fixture()
        for i, other in enumerate((replace(KEY, provider="box"), replace(KEY, account_ref="second"))):
            book.register(f"SRC-00{50+i}@1", Version(other, "v3"), {"F-012": CAP})
            self.assertFalse(project.refresh_source(SOURCE, f"SRC-00{50+i}@1"))
        book.register("SRC-0042@2", NEW, {"F-012": replace(COST, value=100000000), "F-013": CAP})
        self.assertEqual(project.refresh_source(SOURCE, "SRC-0042@2"), ("F-012@1", "F-013@1"))
        plan = project.preview(EDITOR, [CHANGE])
        self.assertEqual(plan.source_versions, (("F-012", NEW),))
        project.approve_change(HUMAN, plan)
        project.apply(EDITOR, plan)
        book.register("SRC-0042@3", Version(KEY, "v5"), {"F-013": CAP})
        self.assertEqual(project.refresh_source(SOURCE, "SRC-0042@3"), ("F-012@2", "F-013@1"))
        self.assertIn("unavailable", str(project.reasons("F-012")))
        self.assertEqual(book.audit[-1][2].key, KEY)
        self.assertNotIn("annual maintenance", repr(book.audit))

    def test_at45_reject_partial_or_conflicting_identity(self):
        book, project = fixture()
        with self.assertRaises(ValueError):
            replace(KEY, account_ref="")
        for invalid in (replace(KEY, project_uid="other"), replace(KEY, account_ref="other")):
            with self.assertRaises(ValueError):
                book.register("SRC-0042@2", Version(invalid, "v4"), {})
        with self.assertRaises(ValueError):
            project.refresh_source(SOURCE, "SRC-0042@9")
        with self.assertRaises(ValueError):
            book.register("SRC-0055@1", OLD, {})

    def test_at50_same_number_different_meaning_or_period(self):
        for quote in (replace(COST, period="2027"), replace(COST, meaning="partial coverage")):
            book, project = fixture()
            book.register("SRC-0042@2", NEW, {"F-012": quote, "F-013": CAP})
            project.refresh_source(SOURCE, "SRC-0042@2")
            self.assertFalse(project.can_produce("REC-001@1"))
            plan = project.preview(EDITOR, [dict(CHANGE, fields={"value": "120000000"})])
            project.approve_change(HUMAN, plan)
            project.apply(EDITOR, plan)
            self.assertEqual(project.current("CR-001").ref, "CR-001@2")
            self.assertIn("REC-001", project.refresh())

    def test_at47_clause_version_and_human_conditions(self):
        counsel = Actor("lawyer", "counsel", "host:legal")
        req = Request("LQ-001@1", OLD, ("section-5",), "JP", "2026-12-01",
                      "Does the cap apply?", "two readings", "CR-001")
        legal = LegalReview(req, (counsel,))
        p = Project(example(), actors=SESSIONS, gates=(legal,))
        self.assertFalse(p.can_produce("REC-001@1"))
        for actor in (HUMAN, replace(counsel)):
            with self.assertRaises(PermissionError):
                legal.answer(actor, OLD, "2026-12-02", "conditional", permitted=True)
        legal.answer(counsel, OLD, "2026-12-02", "conditional", ("signed",), permitted=True)
        self.assertFalse(p.can_produce("REC-001@1"))
        legal.confirm(counsel, OLD, "signed", "SRC-012@1")
        self.assertTrue(p.can_produce("REC-001@1"))
        self.assertIsNone(legal.observe(NEW, {"section-6"}))
        self.assertTrue(p.can_produce("REC-001@1"))
        self.assertEqual(legal.observe(NEW, {"section-5"}), req.ref)
        self.assertFalse(p.can_produce("REC-001@1"))
        legal.revise(replace(req, ref="LQ-001@2", contract=NEW))
        self.assertFalse(p.can_produce("REC-001@1"))
        with self.assertRaises(ValueError):
            legal.answer(counsel, OLD, "2026-12-04", "old terms", permitted=True)
        legal.answer(counsel, NEW, "2026-12-05", "prohibited", permitted=False)
        self.assertFalse(p.can_produce("REC-001@1"))
        legal.answer(counsel, NEW, "2026-12-06", "confirmed", permitted=True)
        self.assertTrue(p.can_produce("REC-001@1"))
        self.assertEqual(legal.answers[0].request, req)
        self.assertEqual(legal.answers[0].respondent, "lawyer")
