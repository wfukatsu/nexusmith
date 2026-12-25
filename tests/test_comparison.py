import unittest
from dataclasses import replace
from datetime import date
from fractions import Fraction

from nexusmith.comparison import (
    Benchmark,
    Cost,
    Deal,
    Proposal,
    Trial,
    Work,
    compare_teams,
    conversion,
    reduction,
    select,
)


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.spec = Benchmark("maintenance@3", "slides+workbook@1", "rubric@2", "research", 90, 2)
        self.trial = Trial(self.spec, "model-a@7", "team", 95, 0, 1, 2,
                           Cost("measured", 90), True, 2, 180, 40, 60,
                           (Work("owner", 0, 40), Work("owner", 30, 50, correction=True),
                            Work("editor", 30, 60)))

    def test_at54_eligibility_comes_before_price(self):
        a = self.trial
        for task in ("research", "calculation", "writing", "verification"):
            spec = replace(self.spec, task=task)
            good = replace(a, benchmark=spec)
            cheap = replace(good, method="local@1", cost=Cost("estimated", 1, "tariff@2"))
            rows = [good, replace(cheap, permitted=False), replace(cheap, independence=1),
                    replace(cheap, quality=89), replace(cheap, critical=1),
                    replace(cheap, cost=Cost("unknown", None))]
            decision = select(rows)
            self.assertEqual(decision.selected, good)
            self.assertEqual(decision.selected.benchmark.fixture, "maintenance@3")
            self.assertEqual(decision.selected.method, "model-a@7")
            self.assertEqual(len(decision.comparison), 6)
            self.assertTrue(decision.reason)
            self.assertEqual(good.human_seconds, 80)
            self.assertEqual(good.correction_seconds, 20)
            self.assertEqual(good.retries, 2)

    def test_at54_cost_unknown_and_different_input(self):
        unknown = replace(self.trial, cost=Cost("unknown", None))
        self.assertIsNone(select([unknown]).selected)
        self.assertIsNone(unknown.cost.yen)
        self.assertEqual(select([unknown, self.trial]).selected, self.trial)
        with self.assertRaises(ValueError):
            Cost("unknown", 0)
        with self.assertRaises(ValueError):
            Cost("estimated", 12)
        for k in ("fixture", "rubric", "outputs"):
            with self.assertRaises(ValueError):
                select([self.trial, replace(unknown, benchmark=replace(self.spec, **{k: "other@2"}))])

    def test_at54_choose_among_eligible_methods_by_declared_rules(self):
        measured = self.trial
        estimated = replace(measured, method="model-b@2", cost=Cost("estimated", 90, "prices@1"))
        self.assertEqual(select([estimated, measured]).selected, measured)
        quicker = replace(measured, method="local@3", work=(Work("owner", 0, 20),))
        self.assertEqual(select([measured, quicker]).selected, quicker)
        self.assertEqual(select([quicker, measured]).selected, quicker)
        cheaper = replace(estimated, cost=Cost("estimated", 60, "prices@1"))
        self.assertEqual(select([cheaper, quicker]).selected, cheaper)

    def test_at57_solo_benchmark_cannot_become_delivery_authorization(self):
        solo = replace(self.trial, staffing="solo", critical=2, corrections=3)
        results = compare_teams(solo, self.trial)
        self.assertEqual(results[0].critical, 2)
        self.assertEqual(results[1].corrections, 1)
        self.assertEqual((results[0].ai_seconds, results[0].wait_seconds), (40, 60))
        self.assertIsNone(select([replace(solo, critical=0)]).selected)
        with self.assertRaises(ValueError):
            compare_teams(self.trial, self.trial)
        with self.assertRaises(ValueError):
            compare_teams(solo, replace(self.trial, benchmark=replace(self.spec, outputs="new")))
        self.assertEqual(reduction(100, 80), Fraction(1, 5))
        for base in (None, 0):
            self.assertIsNone(reduction(base, 80))
        self.assertIsNone(reduction(100, 80, comparable=False))

    def test_at57_sales_cohort_no_double_counting_or_immature_period(self):
        start, end = date(2026, 1, 1), date(2026, 4, 1)
        rows = [Proposal("P1", start), Proposal("P1", date(2026, 2, 1)),
                Proposal("P2", start), Proposal("P3", date(2026, 3, 31)), Proposal("P4", end)]
        deals = [Deal("D1", "P1", start), Deal("D1", "P1", start), Deal("D2", "P1", start),
                 Deal("D3", "P2", date(2026, 4, 2)), Deal("D4", "P3", end, qualified=False),
                 Deal("D5", "P4", end), Deal("D6", "P3", start)]
        self.assertEqual(conversion(rows, deals, start, end, date(2026, 7, 1)),
                         (3, 1, 2, Fraction(1, 3)))
        with self.assertRaises(ValueError):
            conversion(rows, deals, start, end, end)
        with self.assertRaises(ValueError):
            conversion(rows, deals + [Deal("D1", "P2", start)], start, end, date(2026, 7, 1))
