"""Holdout cases and targeted repeat checks for the fourteen retained specialist roles."""

import re
from pathlib import Path

from nexusmith.brief import decode, require
from nexusmith.decision_briefs import RETEST_CHECKS, retest_guide
from nexusmith.playbooks import catalogue
from tests import decision_followup as prior
from tests import specialist_matrix as matrix

FIXTURE = Path(__file__).parent / "fixtures" / "decision-retest.json"

# Test both generators even when only one produced the original defect.
REPEATS = {
    "transfer-transition": ("I02", "I03", "D08"),
    "transfer-publication": ("C02", "C04"),
    "transfer-data": ("D01", "D03", "D04"),
    "confirmation-data": ("D01", "D03", "D04"),
}


def check_amounts(cases):
    case = cases["transfer-transition"]
    rate = re.findall(
        r"day of overlap costs (\d+) EUR\. A four-day extension", case["sources"]["M3"]
    )
    require(len(rate) == 1, "INCONSISTENT_AMOUNT")
    prior.supported(
        case, f"Four extra days of overlap would cost {4 * int(rate[0])} EUR."
    )
    case = cases["confirmation-transition"]
    before, after = prior.amounts(
        case, "M3", r"Daily support falls from (\d+) USD to (\d+) USD"
    )
    require(before > after, "INCONSISTENT_AMOUNT")
    prior.supported(case, f"Daily support decreases by {before - after} USD.")
    case = cases["transfer-publication"]
    capacity, reserved = prior.amounts(
        case, "M2", r"(\d+) seats including (\d+) reserved for volunteers"
    )
    require(0 < reserved <= capacity, "INCONSISTENT_AMOUNT")
    prior.supported(case, f"{reserved} seats are reserved for volunteers.")
    case = cases["confirmation-publication"]
    cost, cap = prior.amounts(
        case, "M1", r"(\d+) CAD before tax against a (\d+) CAD pre-tax cap"
    )
    require(cost < cap, "INCONSISTENT_AMOUNT")
    prior.supported(case, f"The amount is {cap - cost} CAD below the cap before tax.")
    case = cases["transfer-data"]
    records = re.findall(
        r"recorded (\d+) entries including (\d+) repair tickets", case["sources"]["M1"]
    )
    require(
        len(records) == 2 and all(0 <= int(y) <= int(x) for x, y in records),
        "INCONSISTENT_AMOUNT",
    )
    total = sum(int(x) for x, _ in records)
    tickets = sum(int(y) for _, y in records)
    require(total > 0 and 100 * tickets == 15 * total, "INCONSISTENT_AMOUNT")
    prior.supported(case, f"There are {total} recorded entries.")
    prior.supported(case, "Repair tickets represent 15 percent of recorded entries.")
    case = cases["confirmation-data"]
    total, timely = prior.amounts(
        case, "M2", r"(\d+) completed orders with (\d+) dispatched within two days"
    )
    require(0 <= timely <= total and total > 0, "INCONSISTENT_AMOUNT")
    prior.supported(case, f"The dispatch rate is {100 * timely / total} percent.")


def design(previous):
    earlier = decode(prior.FIXTURE.read_bytes())
    fresh = decode(FIXTURE.read_bytes())
    require(fresh.keys() == earlier.keys(), "INCOMPLETE_RETEST")
    seen = set()
    for case in [
        *matrix.cases().values(),
        *(c for _, c in previous.values()),
        *earlier.values(),
    ]:
        seen.update(case["sources"].values())
    roster = catalogue()
    groups, books = {}, {}
    for name, case in fresh.items():
        stage = prior.STAGES[name.split("-", 1)[1]]
        roles = [
            r
            for r in (prior.DATA_ROLES if stage == "data" else prior.DUTIES[stage])
            if r in RETEST_CHECKS
        ]
        sources = case["sources"]
        require(
            set(case) == {"question", "sources", "claims"}
            and case["question"].strip()
            and set(sources) == set(matrix.REFS)
            and len(set(sources.values())) == len(sources)
            and not seen.intersection(sources.values())
            and all(8 <= len(v.strip()) <= len(v) <= 180 for v in sources.values())
            and len(case["claims"]) == len({v["text"] for v in case["claims"]}) == 4
            and all(
                v.keys() == {"text", "expected"} and v["text"].strip()
                for v in case["claims"]
            )
            and set(matrix.LABELS) == {v["expected"] for v in case["claims"]},
            "INVALID_RETEST_CASE",
        )
        seen.update(sources.values())
        groups[name] = stage, dict(case, roles=roles)
        books.update({r: retest_guide(r, stage) for r in roles})
    check_amounts(fresh)
    prior.check_amounts(earlier, previous["transfer-transition"][1])
    for name, roles in REPEATS.items():
        stage, case = groups[name]
        require(set(roles) <= set(case["roles"]), "INVALID_REPEAT_ROLES")
        groups["repeat-" + name] = stage, dict(earlier[name], roles=list(roles))
    return groups, {"general": {r: roster[r] for r in books}, "focused": books}
