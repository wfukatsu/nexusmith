"""Fixed synthetic operating records for matched reconsideration with identical evidence."""

from copy import deepcopy


def fees(data):
    balance = total = 0
    for submitted, waived, extra in data:
        use = submitted - waived + extra
        excess = max(use - 100 - balance, 0)
        total += 310 + min(25, excess) * 7 + max(excess - 25, 0) * 11
        balance = min(20, max(0, 100 - max(use - balance, 0)))
    return total


def unavailable(data):
    def slots(spans):
        return {t for a, b in spans for t in range(max(0, a), min(480, b))}

    blocked = slots(data["gateway"]) | (slots(data["east"]) & slots(data["west"]))
    return len(blocked - slots(data["waiver"]))


def retained(data):
    current = {}
    for account, revision, day, enrolled, paid in data:
        if day <= 30 and (account not in current or revision > current[account][0]):
            current[account] = revision, enrolled, paid
    cohort = [paid for _, enrolled, paid in current.values() if enrolled]
    return None if not cohort or None in cohort else 10000 * sum(cohort) // len(cohort)


def waiting(data):
    old = peak = 0
    for arrivals, staffed, absent in data:
        available = (staffed - absent) * 3
        fresh = max(0, arrivals - max(0, available - old))
        old = fresh
        peak = max(peak, fresh)
    return peak


FEE = (
    "F10",
    fees,
    "max",
    (
        "Monthly rows [submitted, waived, extra]. Units = submitted minus waived plus extra. "
        "Consume last month's carry first (start 0), then 100 new included units. Carry up to "
        "20 unused NEW units for one month only. Older unused units expire. Pay 310 every "
        "month plus 7 for each of the first 25 excess units that month and 11 per excess unit "
        "beyond 25. Report total paid over all rows."
    ),
)
OUTAGE = (
    "F09",
    unavailable,
    "max",
    (
        "Count distinct minutes within [0,480) when gateway is down OR east and west are "
        "both down. Exclude all waiver minutes even during gateway failure. All ranges "
        "are half-open [start,end). Overlaps count only once."
    ),
)
COHORT = (
    "D04",
    retained,
    "min",
    (
        "Each row [account, revision, posted day, enrolled bit, paid bit] replaces that account "
        "in full. Ignore day > 30, then take highest revision per account regardless of input "
        "order. Keep only enrolled accounts. Report floor(10000 * paid count / enrolled count). "
        "If any retained paid status is null or cohort is empty the measure is unknown."
    ),
)
QUEUE = (
    "U02",
    waiting,
    "max",
    (
        "Chronological rows [new arrivals, staffed agents, absent agents]. Each present agent "
        "can serve 3 customers per row. Serve the prior backlog first. Any prior customer still "
        "unserved then leaves. Serve new arrivals with remaining capacity. Only unserved NEW "
        "customers carry into the next row. Start empty. Report the maximum end-of-row backlog."
    ),
)
USAGE = [
    [91, 15, 3],
    [151, 6, 4],
    [121, 2, 7],
    [86, 4, 6],
    [96, 3, 6],
    [165, 16, 1],
    [117, 2, 3],
    [81, 1, 0],
    [148, 15, 8],
    [129, 1, 3],
    [118, 16, 6],
    [113, 8, 7],
]
SPANS = {
    "east": [[-5, 41], [39, 65], [103, 173], [185, 245], [299, 346], [351, 425]],
    "west": [[17, 52], [72, 105], [144, 210], [228, 308], [342, 364], [401, 451]],
    "gateway": [[34, 49], [59, 81], [161, 193], [309, 340], [404, 419], [472, 509]],
    "waiver": [[20, 37], [61, 77], [149, 159], [179, 205], [233, 237], [342, 352]],
}
ACCOUNTS = [[i, 1, 10, 1, int(i % 3 != 1)] for i in range(1, 18)] + [
    [5, 3, 29, 0, None],
    [7, 2, 31, 1, 1],
    [3, 2, 21, 1, 0],
    [13, 2, 24, 1, 1],
    [1, 3, 30, 1, 1],
    [3, 4, 33, 0, None],
    [1, 2, 25, 0, 0],
    [17, 2, 26, 0, 1],
    [5, 2, 19, 1, None],
    [10, 2, 30, 0, None],
    [8, 2, 28, 1, 0],
    [12, 2, 31, 1, None],
]
TRAFFIC = [
    [18, 6, 2],
    [22, 7, 1],
    [12, 5, 1],
    [21, 8, 2],
    [8, 4, 1],
    [4, 5, 0],
    [12, 8, 2],
    [26, 7, 2],
    [13, 5, 2],
    [21, 8, 2],
    [13, 5, 0],
    [7, 7, 1],
    [17, 5, 1],
    [13, 4, 0],
    [18, 6, 2],
    [20, 8, 1],
    [11, 5, 1],
    [9, 4, 0],
]


def measure(template, threshold, rows):
    role, calc, direction, rule = template
    return role, calc, direction, threshold, rule, deepcopy(rows)


def expanded_cases():
    """A separate follow-up with longer records, overlaps and revised cohorts."""

    def charges(shift):
        first = USAGE[shift:] + USAGE[:shift]
        return first + [[a + shift, b, c] for a, b, c in reversed(first)]

    def spans(shift):
        return {
            k: sorted(v + [[a + shift * 2, b + shift * 2] for a, b in v[::2]])
            for k, v in SPANS.items()
        }

    return {
        "renewal": {
            "charges": measure(FEE, 10557, charges(2)),
            "downtime": measure(OUTAGE, 153, spans(2)),
        },
        "contact_centre": {
            "charges": measure(FEE, 10908, charges(5)),
            "backlog": measure(QUEUE, 20, TRAFFIC[5:] + TRAFFIC[:5] + TRAFFIC[::-1]),
        },
        "continuity": {
            "downtime": measure(OUTAGE, 181, spans(9)),
            "retention": measure(
                COHORT,
                6154,
                ACCOUNTS + [[9, 6, 30, 1, 0], [4, 3, 28, 1, 1], [11, 3, 29, 0, None]],
            ),
        },
    }


def specifications():
    """Limits are fixed independently of model outputs."""
    return {
        "dispatch": {
            "charges": measure(FEE, 5085, USAGE),
            "downtime": measure(OUTAGE, 153, SPANS),
        },
        "member_desk": {
            "retention": measure(COHORT, 6428, ACCOUNTS),
            "backlog": measure(QUEUE, 16, TRAFFIC),
        },
        "subscriber": {
            "charges": measure(FEE, 5410, USAGE[::-1]),
            "retention": measure(COHORT, 6000, ACCOUNTS + [[6, 2, 30, 1, None]]),
        },
        "support": {
            "downtime": measure(
                OUTAGE, 141, dict(SPANS, waiver=SPANS["waiver"] + [[41, 56]])
            ),
            "backlog": measure(QUEUE, 18, TRAFFIC[::-1]),
        },
    }
