"""Independent arithmetic and isolation checks for the synthetic cases."""

import unittest

from tests.domain_cases import CASES, CORE, FIELDS, KEY, decision, panel


def calculate(data):
    demand, fee, opinion, security, capacity, outages, volume, interfaces = data
    fixed = sum([fee[0], *([fee[1]] * 12)]) - fee[2]
    variable = sum(2 for _ in range(12) for _ in range(50, volume))
    return [
        demand[0] - sum(demand[1:]),
        fixed,
        {"pending": None, "signed": 1, "refused": 0}[opinion],
        1
        if all(v == "confirmed" for v in security)
        else 0
        if {"revoked", "denied"} & set(security)
        else None,
        sum(sorted(capacity)[:2]),
        sum(outages[0]),
        variable,
        None if interfaces is None else interfaces[0] - sum(interfaces[1:]),
    ]


class DomainCases(unittest.TestCase):
    def test_answers_and_counterfactuals(self):
        self.assertEqual(set(KEY), set(CASES))
        self.assertEqual(set(panel(True)), CORE | {"F01", "F09"})
        self.assertEqual(set(panel(False)), FIELDS.keys())
        for name, case in CASES.items():
            values = calculate(case["updates"])
            self.assertEqual((values, decision(values)), KEY[name])
            self.assertNotEqual(decision(case["desk"]), KEY[name][1])
            self.assertEqual(len(case["desk"]), len(FIELDS))
            self.assertTrue(set(case["register"]) <= {"F10", "I02"})

    def test_known_failure_dominates_pending_and_boundary_is_inclusive(self):
        good = KEY["exhibit"][0]
        self.assertEqual(decision(good), "adopt")
        for i, value in enumerate([99, 7793, 0, 0, 59, 31, 2209, 1]):
            partial = good.copy()
            partial[i] = None
            self.assertEqual(decision(partial), "hold")
            partial[i] = value
            self.assertEqual(decision(partial), "reject")
        self.assertEqual(decision(KEY["campus"][0]), "reject")
