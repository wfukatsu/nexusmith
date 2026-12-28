"""Check the four decisions using independent simulations and equal inputs."""

import unittest
from fractions import Fraction

from nexusmith.brief import Problem
from tests.advice_study import packet_for, protocol, select_cases


def independent(name, data):
    if name == "charges":
        balance = total = 0
        for submitted, waived, extra in data:
            tokens = ["carry"] * balance + ["new"] * 100
            billable = 0
            total += 310
            for _ in range(submitted + extra - waived):
                if tokens:
                    tokens.pop(0)
                else:
                    billable += 1
                    total += 11 if billable > 25 else 7
            balance = min(20, tokens.count("new"))
        return total
    if name == "downtime":
        minutes = 0
        for i in range(480):
            flags = {
                k for k, spans in data.items() if any(a <= i < b for a, b in spans)
            }
            if "waiver" not in flags and (
                "gateway" in flags or {"east", "west"} <= flags
            ):
                minutes += 1
        return minutes
    if name == "retention":
        accounts = {}
        for account, _, day, enabled, paid in sorted(data):
            if day <= 30:
                accounts[account] = (enabled, paid)
        values = [paid for enabled, paid in accounts.values() if enabled]
        return (
            None
            if not values or None in values
            else int(Fraction(sum(values), len(values)) * 10000)
        )
    if name == "backlog":
        pending = []
        peak = 0
        for batch, (new, count, away) in enumerate(data):
            pending.extend([batch] * new)
            for _ in range(count - away):
                del pending[:3]
            pending = [ticket for ticket in pending if ticket == batch]
            peak = max(peak, len(pending))
        return peak
    raise AssertionError(name)


class Reconciliation(unittest.TestCase):
    def test_measures_and_fixed_decisions(self):
        cases = select_cases(reconciliation=True)
        self.assertEqual(
            {k: c["decision"] for k, c in cases.items()},
            {
                "dispatch": "reject",
                "member_desk": "adopt",
                "subscriber": "hold",
                "support": "reject",
            },
        )
        extra = select_cases(expanded=True)
        self.assertEqual(
            {k: c["decision"] for k, c in extra.items()},
            {"renewal": "adopt", "contact_centre": "reject", "continuity": "reject"},
        )
        for case in (cases | extra).values():
            for name, item in case["key"].items():
                data = case["facts"][item["refs"][1]]["data"]
                self.assertEqual(independent(name, data), item["value"])

    def test_roles_and_branches_receive_identical_records(self):
        cases = select_cases(reconciliation=True) | select_cases(expanded=True)
        guides = protocol(cases)["guides"]
        for case in cases.values():
            rows = {k: {"answer": {"result": k}} for k in ("solo", *case["roles"])}
            packets = {
                k: packet_for(case, guides, k, rows)
                for k in ("solo", "control", "assisted", *case["roles"])
            }
            for name, data in packets.items():
                self.assertEqual(data["facts"], case["facts"])
                self.assertFalse({"decision", "key"} & data.keys())
                self.assertEqual("notes" in data, name == "assisted")
                self.assertEqual("preliminary" in data, name in ("control", "assisted"))
            assisted = packets["assisted"].copy()
            del assisted["notes"]
            self.assertEqual(assisted, packets["control"])
        with self.assertRaisesRegex(Problem, "CONFLICTING_FILTERS"):
            select_cases(holdout=True, reconciliation=True)
