"""Reconcile the frozen answer key independently, including decision and citation defects."""

import unittest
from fractions import Fraction

from tests.cross_domain_cases import CASES, FIELDS, KEY, defects


def correct(case):
    phases = {
        phase: dict(zip(FIELDS, fields, strict=True), refs=list(CASES[case])[:limit])
        for (phase, fields), limit in zip(KEY[case].items(), (3, 4), strict=True)
    }
    return dict(phases, caveat="Verify exclusions.", specialist_requests=[])


class CrossDomainCases(unittest.TestCase):
    def test_reconcile_cash_thresholds_and_precedence(self):
        def check(case, phase, net, quality, authority):
            status = "pass" if quality else "fail"
            decision = "hold"
            if not quality or (net is not None and net < 0):
                decision = "reject"
            elif authority == "pass" and net and net > 0:
                decision = "adopt"
            self.assertEqual(KEY[case][phase], [net, status, authority, decision])

        for corrected, phase in enumerate(("before", "after")):
            ordinary = 1140 * (10 - 3)
            retried = 60 * (10 - 6 - 40 - 10 * corrected)
            check(
                "refunds",
                phase,
                30 * (ordinary + retried) - 160000,
                Fraction(1191 + 3 * corrected, 1200) >= Fraction(995, 1000),
                "pass" if corrected else "unknown",
            )
            cash = -260000
            for month in range(1, 13):
                cash -= 25000
                if month > 3 + 3 * corrected:
                    cash += 75000
                elif month > 3:
                    cash -= 20000
            check(
                "cutover",
                phase,
                cash,
                Fraction(9990, 10000) >= Fraction(999, 1000),
                "pass",
            )
            support = {15 * 60} if corrected else {20 * fee for fee in (40, 60)}
            values = {8 * (50000 - 20000 - fee) - 80000 for fee in support}
            check(
                "kiosk",
                phase,
                values.pop() if len(values) == 1 else None,
                Fraction(480 - (20 - 15), 500) >= Fraction(95, 100),
                "pass" if corrected else "unknown",
            )

    def test_every_gated_field_and_reference_is_scored(self):
        for case in CASES:
            self.assertEqual(defects(case, correct(case)), [])
            for phase in KEY[case]:
                for field in (*FIELDS, "refs"):
                    answer = correct(case)
                    row = answer[phase]
                    row[field] = {
                        "net": 0,
                        "quality": "unknown",
                        "authority": "fail",
                        "decision": "reject"
                        if row["decision"] != "reject"
                        else "adopt",
                        "refs": ["F1", "F2", "F2", "F4"],
                    }[field]
                    self.assertEqual(defects(case, answer), [f"{phase}.{field}"])
            self.assertEqual(defects(case, dict(correct(case), caveat=" ")), ["caveat"])
            self.assertEqual(defects(case, {}), ["schema"])
