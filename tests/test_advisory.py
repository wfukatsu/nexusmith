import unittest
from dataclasses import replace

from nexusmith.advisory import (
    RUBRICS,
    Action,
    Brief,
    Candidate,
    Case,
    Claim,
    Findings,
    Hypothesis,
    Measure,
    Question,
    Rebuttal,
    evaluate,
    staff,
)
from nexusmith.project import Project
from tests.test_project import SESSIONS, example


class AdvisoryTests(unittest.TestCase):
    def setUp(self):
        self.brief = Brief(("finance",), ("recommendation", "workbook"), budget=20, deadline=4)
        self.people = tuple(Candidate(role, role, cost=2, duration=2)
                            for role in ("O01", "B04", "Q03", "Q01", "Q04"))

    def test_at48_repeatable_coverage_and_submission(self):
        plan = staff(self.brief, self.people)
        self.assertEqual(plan, staff(self.brief, reversed(self.people)))
        self.assertTrue(plan.feasible)
        self.assertEqual(plan.confirm(self.brief, self.people), plan.assignments)
        self.assertFalse(plan.complete({}))
        with self.assertRaises(PermissionError):
            plan.confirm(self.brief, self.people[:-1])
        self.assertIn("Q01", dict(plan.assignments))
        self.assertIn("B04", dict(plan.candidates))
        self.assertEqual(plan.missing({"Q03", "Q04", "Q01", "O01"}, {"B04": "no quote"}),
                         (("B04", "no quote", "O01"),))
        self.assertFalse(plan.missing(dict(plan.assignments), {}))
        self.assertTrue(staff(Brief((), ("format",)), self.people[:1]).feasible)

    def test_at48_permissions_independence_cost_and_deadline(self):
        for bad in (replace(self.people[1], allowed=False), replace(self.people[1], duration=5),
                    replace(self.people[1], person="Q03")):
            plan = staff(self.brief, (self.people[0], bad, *self.people[2:]))
            self.assertFalse(plan.feasible)
            self.assertTrue(plan.reasons)
        self.assertFalse(staff(self.brief, self.people[:-1]).feasible)
        plan = staff(replace(self.brief, budget=5), self.people)
        self.assertIn("O01", plan.next_step)
        self.assertFalse(plan.feasible)
        with self.assertRaises(PermissionError):
            plan.confirm(self.brief, self.people)
        plan = staff(self.brief, (*self.people, Candidate("cheaper", "B04", 1, 2)))
        self.assertEqual(dict(plan.assignments)["B04"], "cheaper")
        self.assertTrue(plan.reasons)

    def test_at51_coverage_is_evaluated_for_each_claim(self):
        for role, checks in RUBRICS.items():
            evidence = tuple((check, "F-001@1") for check in checks)
            claim = Claim("CLM-001@1", "Q-001@1", evidence)

            def assess(row, role=role, **kwargs):
                return evaluate(role, (row,), "Q-001@1", {"F-001@1"}, **kwargs)

            self.assertEqual(assess(claim).action, "accept")
            partial = replace(claim, findings=evidence[:-1])
            result = assess(partial)
            self.assertEqual(result.action, "research")
            self.assertIn(checks[-1], result.issues[0].missing)
            self.assertEqual(result.issues[0].claim, claim.ref)
            self.assertIn("F-001@1", result.issues[0].sources)
            self.assertEqual(assess(partial, retries=2).action, "stop")
            self.assertTrue(assess(partial, retries=2).owner)
            self.assertEqual(assess(replace(claim, needs_human=True)).action, "human")
            self.assertEqual(assess(replace(claim, question="Q-002@1")).action, "research")
            self.assertEqual(assess(replace(claim, findings=(("wrong", "F-999@1"),))).action, "research")
        self.assertIn("sensitivity", RUBRICS["B04"])
        self.assertIn("without_ai", RUBRICS["A01"])

    def test_at49_major_objections_block_until_rechecked(self):
        checks = Findings("REC-001")
        project = Project(example(), actors=SESSIONS, gates=(checks,))
        self.assertFalse(project.can_produce("REC-001@1"))
        alternatives = (("stay", "over budget"), ("defer", "deadline"),
                        ("competitor", "cost"), ("failure", "price increase"))
        with self.assertRaises(ValueError):
            checks.examine("REC-001@1", alternatives[:-1], ())
        checks.examine("REC-001@1", alternatives, (
            Rebuttal("a", "Critical", "wrong premise"),
            Rebuttal("b", "High", "missing quote"),
            Rebuttal("c", "Medium", "disclose limits"),
            Rebuttal("d", "Low", "label"),
        ))
        self.assertFalse(project.can_produce("REC-001@1"))
        self.assertEqual(checks.route("a"), "rebuild")
        with self.assertRaises(ValueError):
            checks.resolve("a", "REC-001@1", "", "rechecked")
        checks.resolve("a", "REC-001@1", "F-012@1", "premise verified")
        self.assertFalse(project.can_produce("REC-001@1"))
        checks.resolve("b", "REC-001@1", "SRC-002@1", "new quote")
        self.assertFalse(project.can_produce("REC-001@1"))
        checks.resolve("c", "REC-001@1", "APR-001@1", "limitations accepted")
        self.assertTrue(project.can_produce("REC-001@1"))
        self.assertTrue(checks.blockers("REC-001@2"))
        self.assertEqual(checks.history[0][1], alternatives)
        self.assertEqual(checks.history[-1][-2:], ("APR-001@1", "limitations accepted"))
        with self.assertRaises(ValueError):
            checks.examine("REC-001@2", alternatives, ())

    def test_at52_decision_chain_uses_references(self):
        root = Question("Q-001@1", "Reduce cost?", "renewal", "CR-001@1")
        sub = Question("Q-002@1", "Replace?", "budget risk", "CR-001@1", root.ref)
        old = Hypothesis("HYP-001@1", sub.ref, "rejected", "over budget",
                         ("E-003@1",), "ALT-002@1")
        revised = replace(old, ref="HYP-002@1", status="revised", reason="new terms")
        metric = Measure("KPI-001@1", "F-012@1", "CR-001@1", "monthly invoices", "monthly")
        action = Action("ACT-001@1", "CFO", "team", "reduce cost", metric.ref)
        case = Case("REC-001@1", (root, sub), (old, revised), (action,), (metric,))
        trace = case.trace({"CR-001@1", "ALT-002@1", "F-012@1", "E-003@1", "REC-001@1"})
        self.assertIn("Q-001@1", trace)
        self.assertEqual(trace["HYP-001@1"].alternative, "ALT-002@1")
        self.assertEqual(trace[trace[action.ref].measure].method, "monthly invoices")
        with self.assertRaises(ValueError):
            case.trace({"REC-001@1"})
        with self.assertRaises(ValueError):
            replace(case, questions=(root, replace(sub, parent=sub.ref))).trace(
                {"CR-001@1", "ALT-002@1", "F-012@1", "E-003@1", "REC-001@1"})
