"""Compute expected answers a second way without using the study's scoring functions."""

import unittest
from decimal import ROUND_CEILING, Decimal
from itertools import groupby
from random import Random

from nexusmith.brief import digest
from tests.decision_cases import SPECS, build
from tests.decision_holdout import HOLDOUT, stress_case


def independent(name, data):
    if name == "charge":
        total = saved = 0
        for month in data:
            n = sum(len(range(0, v, 64)) for v in month)
            billed = sum(13 if i < 10 else 19 for i in range(n - saved - 49))
            saved = min(49, max(0, saved + 49 - n))
            gross = Decimal(183 + billed) * Decimal("1.07")
            total += int(gross.to_integral_value(rounding=ROUND_CEILING))
        return total
    if name == "misses":
        queues = [[], []]
        end = [0, 0]
        count = started = time = 0
        while started < len(data):
            for row in data:
                if row[0] == time:
                    queues[row[2]].append(row)
            for agent in range(2):
                if end[agent] <= time and any(queues):
                    arrival, duration, urgent = (queues[1] or queues[0]).pop(0)
                    count += time > arrival + (2 if urgent else 6)
                    end[agent] = time + duration
                    started += 1
            time += 1
        return count
    if name == "drift":
        left, right = map(dict, data)
        return sum(left.get(k) != right.get(k) for k in left.keys() | right.keys())
    if name == "net":
        sold, returns = map(sum, zip(*data["lots"]))
        if not returns:
            return sold * data["price"]
        if data["return_rate"] is None:
            return None
        return sold * data["price"] - returns * data["return_rate"]
    if name == "blackout":

        def down(t):
            flags = {
                site
                for site, spans in data.items()
                if any(a <= t < b for a, b in spans)
            }
            return flags == {"east", "west"}

        return max(
            (len(list(run)) for match, run in groupby(range(180), down) if match),
            default=0,
        )
    if name == "firstvisit":
        seen, included = set(), set()
        for row in data["sessions"]:
            included.update(set(row["completed"]) - seen - set(row["helped"]))
            seen.update(row["present"])
        return len(included.intersection(data["eligible"]))
    if name == "bill":
        total = 0
        for row in data:
            units = sum(len(range(0, amount, 1024)) for amount in row)
            fee = sum(37 if i < 15 else 23 for i in range(5, units))
            gross = Decimal(max(365, fee)) * Decimal("1.07")
            total += int(gross.to_integral_value(rounding=ROUND_CEILING)) - 31
        return total
    if name == "unresolved":
        count = 0
        for record in {row[0] for row in data}:
            versions = [
                (rev, state)
                for key, rev, state in data
                if key == record and state != "test"
            ]
            count += bool(versions and max(versions)[1] == "open")
        return count
    if name == "late":
        departures = []
        minute = 0
        late_count = 0
        for arrival, duration in data:
            minute = max(minute, arrival)
            while sum(end > minute for end in departures) >= 2:
                minute += 1
            departures.append(minute + duration)
            late_count += minute > arrival + 4
        return late_count
    if name == "outage":

        def included(t, field):
            return any(a <= t < b for a, b in data[field])

        return sum(
            included(t, "outages") and not included(t, "planned") for t in range(120)
        )
    if name == "unaided":
        excluded = data["helped"] + data["staff"] + data["withdrawn"]
        return sum(
            person in data["finished"] and person not in excluded
            for person in set(data["members"])
        )
    if name == "purchase":
        if data["rate"] is None:
            return None
        total = -725
        for order in data["orders"]:
            packs = sum(len(range(0, qty, 6)) for qty in order)
            amount = Decimal(packs * data["rate"])
            if amount >= 10000:
                amount -= int(amount * Decimal("0.13"))
            total += int(amount * Decimal("1.10"))
        return total
    raise AssertionError(name)


def reconcile(test, cases):
    for case in cases.values():
        facts = case["facts"]
        statuses = []
        for name, expected in case["key"].items():
            rule, source = (facts[key] for key in expected["refs"])
            test.assertEqual(name, rule["measure"])
            test.assertEqual(name, source["measure"])
            value = independent(name, source["data"])
            test.assertEqual(value, expected["value"])
            if value is None:
                gate = "unknown"
            else:
                admitted = rule.get("min", value) <= value <= rule.get("max", value)
                gate = "pass" if admitted else "fail"
            test.assertEqual(gate, expected["gate"])
            statuses.append(gate)
        expected = (
            "adopt"
            if set(statuses) == {"pass"}
            else "reject"
            if "fail" in statuses
            else "hold"
        )
        test.assertEqual(expected, case["decision"])


class DecisionCases(unittest.TestCase):
    def test_stress_changes_volume_without_redefining_the_rules(self):
        specs = stress_case()
        answers = build(specs)
        reconcile(self, answers)
        self.assertEqual(
            digest(answers),
            "v1:sha256:9ab3d9151a4bd511e1a5d57a17773bac4514a9bf540c9ea2d58ca6bd5289d21a",
        )
        for key, n in (("charge", 36), ("misses", 84)):
            rule = specs["fleet"][key]
            self.assertEqual(len(rule[-1]), n)
            self.assertEqual(rule[4], HOLDOUT["courier"][key][4])
            self.assertEqual(rule[3], answers["fleet"]["key"][key]["value"])

    def test_frozen_holdout_rules_and_decisions(self):
        original, new = build(SPECS), build(HOLDOUT)
        self.assertEqual(
            digest(original),
            "v1:sha256:39bb9b3d19e70cbd96383386b8f65cb7783a8c3d09d34a0403764b803d3d65e5",
        )
        self.assertEqual(
            digest(new),
            "v1:sha256:18cdaa7c03acbb45c5082471894e3f394131e0a8ef8d438e5def052034c27301",
        )
        reconcile(self, new)
        self.assertEqual(
            {k: v["decision"] for k, v in new.items()},
            {"courier": "reject", "returns": "hold", "kiosk": "adopt"},
        )
        self.assertFalse(
            {m for c in original.values() for m in c["roles"]}
            & {m for c in new.values() for m in c["roles"]}
        )

    def test_independent_oracles_on_reproducible_perturbations(self):
        rand = Random(20261228)
        solvers = {
            k: spec[1]
            for case in (SPECS | HOLDOUT).values()
            for k, spec in case.items()
        }

        def sample(ids):
            return "".join(rand.sample(ids, rand.randrange(len(ids) + 1)))

        for _ in range(64):
            ids = "abcdefghi"
            windows = {
                k: [
                    [n, n + rand.randint(1, 26)]
                    for n in rand.choices(range(-12, 190), k=14)
                ]
                for k in ("east", "west", "excluded")
            }
            lots = [[rand.randint(0, 3800) for _ in range(4)] for _ in range(6)]
            jobs = [
                [t, rand.randint(1, 10), rand.randrange(2)]
                for t in sorted(rand.choices(range(54), k=25))
            ]
            observed = [sample(ids) for _ in range(6)]
            inputs = {
                "bill": lots,
                "charge": lots,
                "late": [row[:2] for row in jobs],
                "misses": jobs,
                "unresolved": [
                    [rand.choice(ids), n, rand.choice(["open", "closed", "test"])]
                    for n in rand.sample(range(50), 40)
                ],
                "drift": [
                    [
                        [rand.choice(ids), rand.choice([None, 0, 1, 2])]
                        for _ in range(20)
                    ]
                    for _ in range(2)
                ],
                "outage": {"outages": windows["east"], "planned": windows["excluded"]},
                "blackout": windows,
                "firstvisit": {
                    "eligible": sample(ids),
                    "sessions": [
                        {"present": p, "completed": sample(p), "helped": sample(p)}
                        for p in observed
                    ],
                },
                "unaided": {
                    k: sample(ids)
                    for k in ("members", "staff", "finished", "helped", "withdrawn")
                },
                "net": {
                    "price": 10,
                    "return_rate": rand.choice([None, 0, 7]),
                    "lots": [[12, rand.randrange(3)], [8, 0]],
                },
                "purchase": {"rate": rand.choice([None, 500, 1001]), "orders": lots},
            }
            self.assertEqual(inputs.keys(), solvers.keys())
            for metric, data in inputs.items():
                self.assertEqual(
                    solvers[metric](data), independent(metric, data), metric
                )

    def test_original_scenarios(self):
        cases = build(SPECS)
        reconcile(self, cases)
        for case, (values, decision) in {
            "archive": ([1140, 4], "reject"),
            "dispatch": ([4, 61], "adopt"),
            "membership": ([9, 41402], "reject"),
        }.items():
            self.assertEqual(
                [entry["value"] for entry in cases[case]["key"].values()], values
            )
            self.assertEqual(cases[case]["decision"], decision)
