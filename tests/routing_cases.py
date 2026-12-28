"""Six fictional intake snapshots and subsequent corrections. No project data."""

from nexusmith.brief import proposal_team, require
from tests.decision_cases import build
from tests.decision_reconciliation import FEE, OUTAGE, SPANS, USAGE, measure


def available(sites):
    usable = [capacity - reserved for capacity, reserved in sites]
    return sum(usable) - max(usable)


def untested(register):
    current = {}
    for item, revision, state in register:
        if revision > current.get(item, (-1, None))[0]:
            current[item] = revision, state
    states = [state for _, state in current.values()]
    return None if "unknown" in states else states.count("pending")


CAPACITY = (
    "F01",
    available,
    "min",
    (
        "For each site [installed, reserved] compute installed minus reserved. "
        "Report the sum after losing the site with the most usable capacity."
    ),
)
INTERFACES = (
    "I02",
    untested,
    "max",
    (
        "Rows are [interface, revision, test status]. Keep the highest revision per "
        "interface, regardless of order. Count pending interfaces only. If any current "
        "status is unknown, report null. Ignore retired interfaces."
    ),
)
# Shift, four inclusive limits, final interface state, and the two intake observations.
# The observations below predate the corrected operating records. They are used for
# staffing only. They contain neither final values nor flags from the answer key.
SCENARIOS = {
    "studio": (1, 90, 5501, 160, "tested", 5300, 140),
    "harbor": (3, 90, 5538, 165, "tested", 5538, 142),
    "depot": (6, 93, 5900, 176, "unknown", 5600, None),
    "theatre": (8, 94, 6233, 187, "tested", None, 171),
    "station": (11, 94, 6500, 205, "pending", 6100, 184),
    "hall": (15, 95, 6955, 221, "unknown", 6955, 221),
}
TOPICS = {"CR-001": "multiple_platforms", "CR-002": "platform_cutover"}


def cases():
    specs = {}
    for name, (n, minimum, budget, minutes, status, _, _) in SCENARIOS.items():
        rotated = USAGE[n % 12 :] + USAGE[: n % 12]
        monthly = [[a + n, b, c + i % 3] for i, (a, b, c) in enumerate(rotated)]
        spans = {
            k: rows + [[a + n, b + 2 * n] for a, b in rows[1::2]]
            for k, rows in SPANS.items()
        }
        sites = [[37 + n, 7], [40, 8], [32, 4], [43, 9]]
        versions = [
            [n + 1, 3, "tested"],
            [n + 2, 2, status],
            [n + 3, 4, "retired"],
            [n + 3, 3, "pending"],
            [n + 2, 1, "tested"],
            [n + 1, 2, "unknown"],
        ]
        specs[name] = {
            "capacity": measure(CAPACITY, minimum, sites),
            "charges": measure(FEE, budget, monthly),
            "downtime": measure(OUTAGE, minutes, spans),
            "untested": measure(INTERFACES, 0, versions),
        }
    return build(specs)


def intake(name, *, scoped=False):
    _, _, budget, minutes, _, forecast, history = SCENARIOS[name]

    def source(label, value, unit):
        return {
            "label": label,
            "unit": unit,
            "source": "Synthetic intake: " + label,
            "value": str(value) if value is not None else None,
        }

    def criterion(label, left, right):
        return {"label": label, "unit": "verdict", "op": "le", "inputs": [left, right]}

    rates = {"F01": 2, "F10": 3, "F09": 2, "I02": 3}
    spec = dict(
        title="Hosting transition",
        question="Should the service move?",
        owner="Platform team",
        alternative="Keep the current hosting arrangement.",
        challenge="Failover may exhaust spare capacity even when downtime meets its limit.",
        next="Check the latest billing, operating and interface records.",
        flow=["Platform team", "Operations", "Decision owner"],
        **{
            "pass": "Check remaining dependencies before committing to the transition.",
            "fail": "Keep current hosting until the failed conditions have been resolved.",
        },
        topics=["aws", "onprem", "roadmap"],
        staffing={
            "extended": True,
            "minimal": True,
            "adaptive": True,
            "initial_limit": 4,
            "estimates": rates,
        },
        nodes={
            "F-001": source("Initial forecast", forecast, "JPY"),
            "F-002": source("Spending limit", budget, "JPY"),
            "F-003": source("Prior downtime", history, "minutes"),
            "F-004": source("Downtime limit", minutes, "minutes"),
            "CR-001": criterion("Budget check", "F-001", "F-002"),
            "CR-002": criterion("Availability check", "F-003", "F-004"),
        },
        metrics=["F-001", "F-003"],
    )
    if scoped:
        spec["staffing"]["criterion_topics"] = {k: [v] for k, v in TOPICS.items()}
    return spec


def selection(name, *, scoped=False):
    spec = intake(name, scoped=scoped)
    # Only the four optional advisers vary. Other production roles are not simulated here.
    initial, policy = proposal_team(
        spec, [], mode="Strict" if name == "station" else "Auto", audience="internal"
    )
    candidates = set(spec["staffing"]["estimates"])
    require(set(policy["coverage"]) == candidates, "INVALID_STUDY_PANEL")
    first = sorted(candidates.intersection(initial))
    follow = policy["required_followup"]
    return {
        "policy": policy["policy"],
        "factors": policy["decision_factors"],
        "first": first,
        "follow": follow,
        "fixed": sorted(candidates),
        "adaptive": sorted(first + follow),
        "solo": [],
    }
