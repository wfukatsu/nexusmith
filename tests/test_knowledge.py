import unittest
from dataclasses import replace

from nexusmith.knowledge import Candidate, Library
from nexusmith.project import Actor, Project
from tests.test_project import example, SESSIONS


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.now = 10
        self.a, self.b = Actor("a", "edit"), Actor("b", "edit")
        self.owner = Actor("owner", "steward", "issued")
        self.approver = Actor("chief", "approve", "issued")
        self.lib = Library(((self.a, "project-A", ("finance",)), (self.b, "project-B", ("finance",))),
                           (self.owner, self.approver), clock=lambda: self.now)
        self.candidate = Candidate("failure", "Compare the tax basis before adding totals.",
                                   "finance", 40)

    def publish(self):
        token = self.lib.propose(self.a, self.candidate)
        self.lib.review(self.owner, token, permitted=True, sanitized=True, test_ref="passed@1", passed=True)
        return self.lib.publish(self.approver, token, "KNW-001")

    def test_at56_quarantine_no_automatic_promotion(self):
        for risk in ("identifier", "price", "quotation", "restricted_derivative"):
            token = self.lib.propose(self.a, replace(self.candidate, exclusions=(risk,)))
            self.assertFalse(self.lib.search(self.b, "finance"))
            self.lib.review(self.owner, token, permitted=True, sanitized=True, test_ref="test@1", passed=True)
            with self.assertRaises(PermissionError):
                self.lib.publish(self.approver, token, "KNW-001")
        self.assertFalse(self.lib.search(self.b, "finance"))

    def test_at56_authority_license_regression_and_scope(self):
        for flags in ((False, True, True), (True, False, True), (True, True, False)):
            token = self.lib.propose(self.a, self.candidate)
            with self.assertRaises(PermissionError):
                self.lib.publish(self.approver, token, "KNW-001")
            self.lib.review(self.owner, token, permitted=flags[0], sanitized=flags[1],
                            passed=flags[2], test_ref="test@1")
            with self.assertRaises(PermissionError):
                self.lib.publish(self.approver, token, "KNW-001")
        entry = self.publish()
        self.assertEqual(self.lib.search(self.b, "finance"), (entry,))
        self.assertEqual((entry.owner, entry.scope, entry.ref, entry.test_ref, entry.expires),
                         ("owner", "finance", "KNW-001@1", "passed@1", 40))
        self.assertNotIn("project-A", repr(entry))
        with self.assertRaises(PermissionError):
            self.lib.search(self.b, "private")
        with self.assertRaises(PermissionError):
            self.lib.search(replace(self.b), "finance")

    def test_at56_retirement_and_expiration_are_project_local(self):
        first = self.publish()
        second = self.publish()
        a = self.lib.use(self.a, first.ref, "CR-001")
        b = self.lib.use(self.b, first.ref, "REC-001")
        p = Project(example(), actors=SESSIONS, gates=(b,))
        self.assertTrue(p.can_produce("REC-001@1"))
        self.lib.retire(self.owner, first.ref)
        self.assertEqual(self.lib.impacts(self.a), ((first.ref, "CR-001"),))
        self.assertEqual(self.lib.impacts(self.b), ((first.ref, "REC-001"),))
        self.assertFalse(p.can_produce("REC-001@1"))
        self.assertTrue(a.blockers("CR-001@1"))
        self.assertEqual(self.lib.search(self.b, "finance"), (second,))
        self.now = 40
        self.assertFalse(self.lib.search(self.b, "finance"))
        with self.assertRaises(PermissionError):
            self.lib.use(self.a, second.ref, "ART-001")
