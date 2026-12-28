"""Fictional joint decisions. The key stays local and is frozen before any model call."""

from copy import deepcopy

from nexusmith.brief import require


def blocks(regions):
    total = 0
    for month in regions:
        count = max(0, sum((v + 1023) // 1024 for v in month) - 5)
        charge = max(365, min(count, 10) * 37 + max(count - 10, 0) * 23)
        total += charge + (7 * charge + 99) // 100 - 31
    return total


def unresolved(events):
    latest = {}
    for item, revision, state in events:
        if state != "test" and revision > latest.get(item, (-1, None))[0]:
            latest[item] = revision, state
    return sum(state == "open" for _, state in latest.values())


def late(jobs):
    free = [0, 0]
    misses = 0
    for arrival, duration in jobs:
        lane = min(range(2), key=free.__getitem__)
        start = max(arrival, free[lane])
        misses += start - arrival > 4
        free[lane] = start + duration
    return misses


def outage(log):
    minutes = set()
    for start, stop in log["outages"]:
        minutes.update(range(max(start, 0), min(stop, 120)))
    for start, stop in log["planned"]:
        minutes.difference_update(range(start, stop))
    return len(minutes)


def visitors(cohorts):
    eligible = set(cohorts["members"]) - set(cohorts["staff"])
    return len(
        eligible.intersection(cohorts["finished"])
        - set(cohorts["helped"])
        - set(cohorts["withdrawn"])
    )


def purchase(invoices):
    if invoices["rate"] is None:
        return None
    total = 0
    for lots in invoices["orders"]:
        gross = sum((qty + 5) // 6 * invoices["rate"] for qty in lots)
        due = gross - (gross * 13 // 100 if gross >= 10000 else 0)
        total += due + due // 10
    return total - 725


# No threshold is computed from an answer at runtime.
SPECS = {
    "archive": {
        "bill": (
            "F10",
            blocks,
            "max",
            1140,
            (
                "Total JPY across three months. Each monthly row lists regional exports in MiB. "
                "Round each region up to whole 1024 MiB blocks separately. Pool these blocks and "
                "deduct five free blocks per month (floor zero). Price the first ten remaining "
                "blocks at 37 each and further blocks at 23 each. Apply a monthly minimum of 365 "
                "to that subtotal. Add 7% of the resulting amount, rounded UP to whole JPY, then "
                "subtract a fixed 31 JPY credit each month. No other costs."
            ),
            [
                [1025, 2048, 7169, 3073],
                [512, 6143, 2049, 4096],
                [4097, 3073, 4096, 2051],
            ],
        ),
        "unresolved": (
            "D04",
            unresolved,
            "max",
            3,
            (
                "Count distinct records whose latest non-test revision is open. Entries are "
                "[record,revision,state] in arrival order. Discard test entries entirely, then "
                "use the highest revision number per record. Exact duplicates count once."
            ),
            [
                ["a", 2, "open"],
                ["b", 1, "closed"],
                ["c", 3, "open"],
                ["d", 1, "open"],
                ["e", 5, "closed"],
                ["f", 2, "open"],
                ["a", 1, "closed"],
                ["b", 3, "open"],
                ["f", 4, "test"],
                ["c", 5, "closed"],
                ["e", 3, "open"],
                ["g", 7, "test"],
                ["b", 2, "closed"],
                ["h", 2, "open"],
                ["d", 4, "closed"],
                ["a", 3, "test"],
                ["i", 2, "closed"],
                ["f", 2, "open"],
                ["h", 1, "closed"],
                ["c", 4, "open"],
            ],
        ),
    },
    "dispatch": {
        "late": (
            "U02",
            late,
            "max",
            4,
            (
                "Count jobs waiting strictly more than four minutes before service STARTS. "
                "Two identical agents are idle at minute zero. Each [arrival,duration] in minutes "
                "joins a single FIFO queue in listed order, including ties. No breaks or preemption. "
                "An agent can start another job at the instant the previous job completes."
            ),
            [
                [0, 6],
                [1, 4],
                [2, 3],
                [2, 7],
                [4, 6],
                [5, 4],
                [9, 3],
                [10, 6],
                [14, 5],
                [16, 1],
                [19, 3],
                [20, 2],
                [21, 8],
                [24, 3],
                [25, 1],
                [27, 5],
            ],
        ),
        "outage": (
            "F09",
            outage,
            "max",
            61,
            (
                "Count unplanned minutes in the separate monitoring window [0,120). All intervals "
                "include the start and exclude the end. Count the union of outages across services "
                "once, subtract all planned minutes and ignore time outside that window."
            ),
            {
                "outages": [
                    [-4, 7],
                    [10, 18],
                    [16, 23],
                    [20, 33],
                    [32, 39],
                    [51, 58],
                    [52, 56],
                    [59, 71],
                    [69, 82],
                    [88, 97],
                    [103, 115],
                    [110, 129],
                ],
                "planned": [
                    [4, 12],
                    [22, 31],
                    [28, 36],
                    [57, 63],
                    [96, 100],
                    [112, 118],
                ],
            },
        ),
    },
    "membership": {
        "unaided": (
            "U01",
            visitors,
            "min",
            9,
            (
                "Count distinct members who finished at least once, excluding all staff, everyone "
                "ever helped (even on a different visit), and anyone who withdrew. Each character "
                "is one visitor ID, and repeated visits may appear in a string."
            ),
            {
                "members": "abcdefghijklmnpqrstuvwx",
                "finished": "bcedgghiknpqstvwxyzcdae",
                "helped": "nfwpxyr",
                "staff": "qsj",
                "withdrawn": "dkm",
            },
        ),
        "purchase": (
            "B04",
            purchase,
            "max",
            41400,
            (
                "Total JPY. Each order lists quantities at different branches. Round each quantity "
                "up to full packs of six at the listed rate in JPY per pack. Within each order, "
                "if gross is at least 10,000, deduct 13% of gross rounded DOWN to whole JPY. "
                "Add tax of 10% of each order's discounted subtotal rounded DOWN separately. "
                "Finally deduct 725 once from the combined invoices. If the rate is null, it is "
                "unconfirmed and no invoice amount is known."
            ),
            {
                "rate": 827,
                "orders": [
                    [16, 19, 13, 9],
                    [31, 24, 7, 4],
                    [5, 17, 18, 19],
                    [24, 1, 14, 22],
                ],
            },
        ),
    },
}


def decide(gates):
    if "fail" in gates:
        return "reject"
    return "hold" if "unknown" in gates else "adopt"


def build(specs):
    cases = {}
    for case, definitions in specs.items():
        facts, key, roles = {}, {}, {}
        for index, (name, (role, calc, direction, limit, rule, data)) in enumerate(
            definitions.items()
        ):
            require(direction in {"min", "max"} and role not in roles.values())
            refs = [f"F{2 * index + 1}", f"F{2 * index + 2}"]
            facts[refs[0]] = {"measure": name, "rule": rule, direction: limit}
            facts[refs[1]] = {"measure": name, "data": deepcopy(data)}
            value = calc(data)
            gate = "unknown"
            if value is not None:
                passed = value <= limit if direction == "max" else value >= limit
                gate = "pass" if passed else "fail"
            key[name] = {"value": value, "gate": gate, "refs": refs}
            roles[name] = role
        cases[case] = {
            "facts": facts,
            "roles": roles,
            "key": key,
            "decision": decide([v["gate"] for v in key.values()]),
        }
    return cases
