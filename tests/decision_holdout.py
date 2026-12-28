"""A second suite of unfamiliar decision rules and role combinations for offline replay."""

from random import Random


def carryover(usage):
    balance = charge = 0
    for month in usage:
        units = sum((v + 63) // 64 for v in month)
        after_old = max(0, units - balance)
        balance = max(0, 49 - after_old)
        billed = max(0, after_old - 49)
        base = 183 + min(10, billed) * 13 + max(0, billed - 10) * 19
        charge += (base * 107 + 99) // 100
    return charge


def priority(jobs):
    remaining = set(range(len(jobs)))
    free = [0, 0]
    misses = 0
    while remaining:
        lane = min(range(2), key=free.__getitem__)
        start = max(free[lane], min(jobs[i][0] for i in remaining))
        ready = [i for i in remaining if jobs[i][0] <= start]
        index = min(ready, key=lambda i: (-jobs[i][2], i))
        arrival, duration, urgent = jobs[index]
        misses += start - arrival > (2 if urgent else 6)
        free[lane] = start + duration
        remaining.remove(index)
    return misses


def differences(sources):
    parties = []
    for events in sources:
        active = {}
        for name, count in events:
            if count is None:
                active.pop(name, None)
            else:
                active[name] = count
        parties.append(active)
    a, b = parties
    return sum(a.get(k) != b.get(k) for k in a.keys() | b.keys())


def invoice(data):
    if data["return_rate"] is None and any(row[1] for row in data["lots"]):
        return None
    gross = sum(qty * data["price"] for qty, _ in data["lots"])
    return gross - sum(
        returned * data["return_rate"] for _, returned in data["lots"] if returned
    )


def longest(logs):
    def active(key):
        return {minute for start, end in logs[key] for minute in range(start, end)}

    down = (active("east") & active("west")) - active("excluded")
    longest_run = current = 0
    for minute in range(180):
        current = current + 1 if minute in down else 0
        longest_run = max(longest_run, current)
    return longest_run


def unassisted(data):
    first = {}
    for visit in data["sessions"]:
        for person in visit["present"]:
            first.setdefault(person, visit)
    return sum(
        person in data["eligible"]
        and person in visit["completed"]
        and person not in visit["helped"]
        for person, visit in first.items()
    )


def stress_case():
    """Change volume only, keeping the two courier rules and all role assignments."""
    rng = Random(82)
    months = [[rng.randrange(32, 1569) for _ in range(4)] for _ in range(36)]
    jobs = sorted(
        [
            [rng.randrange(207), rng.randrange(1, 10), int(rng.random() < 0.34)]
            for _ in range(84)
        ],
        key=lambda job: job[0],
    )
    rules = HOLDOUT["courier"]
    return {
        "fleet": {
            name: (*rules[name][:3], limit, rules[name][4], data)
            for name, limit, data in (("charge", 8861, months), ("misses", 46, jobs))
        }
    }


HOLDOUT = {
    "courier": {
        "charge": (
            "F10",
            carryover,
            "max",
            1960,
            (
                "Total JPY. Each row is a month. Round each site's volume UP to blocks of 64, "
                "then pool the blocks across sites. Each month use any carried allowance FIRST, "
                "then 49 new free blocks, then charge 13 JPY each for the next 10 blocks and 19 "
                "each thereafter. Only unused NEW free blocks carry to the immediately following "
                "month. Start with none carried. Add 183 JPY fixed every month then 7% tax rounded "
                "UP to whole JPY on that month's subtotal. No other charges."
            ),
            [
                [321, 528, 918, 477],
                [512, 289, 771, 293],
                [1017, 746, 1399, 959],
                [837, 996, 512, 424],
                [1343, 895, 769, 417],
                [127, 64, 777, 409],
                [1138, 1253, 981, 1279],
                [512, 846, 1281, 513],
                [352, 288, 570, 737],
                [1052, 642, 899, 1228],
            ],
        ),
        "misses": (
            "U02",
            priority,
            "max",
            13,
            (
                "Number of late jobs. Two identical agents, initially idle, work non-preemptively. "
                "Rows [arrival minute, duration, urgent flag] are in arrival order. At each start "
                "including at exact completion time, pick a waiting urgent (1) job before any regular "
                "(0) job. Break ties by input order. Include arrivals at this very minute before "
                "assigning either agent. Urgent is late for waits STRICTLY over 2 minutes before "
                "starting, regular for waits STRICTLY over 6. Run until all jobs finish."
            ),
            [
                [0, 7, 0],
                [0, 5, 0],
                [1, 4, 0],
                [2, 7, 1],
                [3, 4, 0],
                [5, 2, 1],
                [6, 5, 0],
                [7, 3, 1],
                [10, 4, 0],
                [11, 5, 1],
                [14, 4, 1],
                [14, 6, 0],
                [15, 4, 0],
                [17, 3, 1],
                [18, 5, 0],
                [19, 3, 1],
                [21, 4, 1],
                [23, 7, 0],
                [26, 3, 0],
                [27, 4, 1],
                [31, 5, 0],
                [32, 3, 1],
                [36, 1, 1],
                [37, 4, 0],
                [38, 4, 1],
                [42, 3, 0],
                [43, 6, 1],
                [50, 4, 0],
            ],
        ),
    },
    "returns": {
        "drift": (
            "D04",
            differences,
            "max",
            5,
            (
                "Count distinct keys for which the two independent registries disagree after replay. "
                "Each list is a registry in chronological order. [key,quantity] sets the current "
                "quantity. Null deletes that key. Zero is a present quantity. Missing from only one "
                "registry counts as disagreement. Keys missing from both agree."
            ),
            [
                [
                    ["a", 4],
                    ["b", 2],
                    ["f", 3],
                    ["d", 1],
                    ["c", 0],
                    ["a", None],
                    ["g", 2],
                    ["e", 9],
                    ["h", 0],
                    ["i", 3],
                    ["b", 5],
                    ["e", None],
                    ["j", 2],
                    ["d", 0],
                    ["a", 2],
                    ["k", 0],
                ],
                [
                    ["f", 3],
                    ["c", 3],
                    ["b", 5],
                    ["j", 1],
                    ["e", 0],
                    ["g", 2],
                    ["d", None],
                    ["c", 0],
                    ["j", 2],
                    ["k", None],
                    ["h", 0],
                    ["a", 4],
                    ["i", 2],
                    ["f", None],
                    ["f", 3],
                ],
            ],
        ),
        "net": (
            "B04",
            invoice,
            "max",
            33400,
            (
                "Exact net invoice in JPY. Lots are [sold units, returned units]. Multiply sold by "
                "price, then subtract the return credit per returned unit. A null return_rate means "
                "that the credit rate is unconfirmed with no known bounds. No other adjustments."
            ),
            {
                "price": 175,
                "return_rate": None,
                "lots": [[73, 5], [42, 1], [91, 8], [11, 3]],
            },
        ),
    },
    "kiosk": {
        "blackout": (
            "F09",
            longest,
            "max",
            13,
            (
                "Longest uninterrupted run in minutes with BOTH sites down during [0,180). "
                "Each list gives down intervals except excluded, which gives maintenance intervals. "
                "Maintenance interrupts a run. All intervals include the start and exclude the end. "
                "Adjacent down intervals at a site have no gap."
            ),
            {
                "east": [
                    [-6, 9],
                    [12, 26],
                    [20, 38],
                    [39, 51],
                    [55, 74],
                    [76, 101],
                    [101, 112],
                    [119, 142],
                    [150, 173],
                    [171, 187],
                ],
                "west": [
                    [-7, 13],
                    [17, 23],
                    [24, 44],
                    [53, 68],
                    [67, 79],
                    [85, 91],
                    [91, 108],
                    [122, 131],
                    [137, 147],
                    [149, 165],
                    [168, 185],
                ],
                "excluded": [
                    [6, 7],
                    [12, 15],
                    [35, 39],
                    [61, 63],
                    [98, 99],
                    [156, 158],
                    [172, 174],
                ],
            },
        ),
        "firstvisit": (
            "U01",
            unassisted,
            "min",
            11,
            (
                "Count eligible individuals who completed unaided at their FIRST session present. "
                "Sessions are chronological. Each character is one ID. A person must be in completed "
                "and not in helped at that first appearance. Later success or help has no effect."
            ),
            {
                "eligible": "abcdefghijklmnpqrstuvwx",
                "sessions": [
                    {"present": "abcfklr", "completed": "acflr", "helped": "bf"},
                    {"present": "bcdgikmqs", "completed": "bdgikms", "helped": "cgs"},
                    {
                        "present": "ceghnpquvy",
                        "completed": "cehnpuvy",
                        "helped": "ehnu",
                    },
                    {"present": "adjmotwxz", "completed": "djmotwxz", "helped": "ajx"},
                    {
                        "present": "befijqsuv",
                        "completed": "befijqsuv",
                        "helped": "efiu",
                    },
                ],
            },
        ),
    },
}
