"""Fresh decision tasks with independent numeric expectations and frozen assessment duties."""

import re
from decimal import Decimal
from pathlib import Path

from nexusmith.brief import decode, digest, require
from nexusmith.decision_briefs import DUTIES, decision_guide
from nexusmith.playbooks import catalogue
from tests import specialist_matrix as matrix

DATA = {
    "D01": (
        "Lead with the business decision and current maturity. Separate the reported statistic "
        "from the construct it would be used to measure. Compare the current workflow, a "
        "single authoritative register and the proposed change on the same independently "
        "selected cases. Give a staged roadmap with an owner and measurable acceptance test "
        "for each stage. Stop only the affected alternative unless a prerequisite is shared. "
        "Test authorized writes with lost acknowledgments, retries and reconciliation if proposing "
        "a write path. Require zero effects for ineligible requests. Retain a no-investment option."
    ),
    "D04": (
        "Compute what the identified unit supports, with numerator and denominator. Distinguish "
        "a row, entity, attempt and final outcome. Require stable linkage before changing the unit. "
        "Test weighting, missingness, duplicate treatment and subgroup definitions. Reconciliation "
        "alone cannot validate a proxy. Specify independent evidence of validity for the stated "
        "construct and the stop rule for publishing it. Do not infer causation or satisfaction."
    ),
    "D13": (
        "Separate input accuracy from changes after capture. Trace a claim to the original receipt, "
        "the first trusted write, later edits and the released aggregate. Compare the current log, "
        "a simpler independently retained audit trail and ScalarDL as an unverified candidate. "
        "Identify the trust boundary and blind spots of each. Propose independent replay of a "
        "known correction and a source error. State the owner and measurable pass criteria. "
        "Do not claim product capabilities absent from the supplied evidence."
    ),
}

DATA_ROLES = ("D01", "D03", "D04", "D13")
STAGES = {"transition": "retirement", "publication": "publication", "data": "data"}
FIXTURE = Path(__file__).parent / "fixtures" / "decision-followup.json"


def amounts(case, ref, pattern):
    matches = re.findall(pattern, case["sources"][ref])
    require(len(matches) == 1, "INCONSISTENT_AMOUNT")
    return [Decimal(value) for value in matches[0]]


def supported(case, statement):
    require(
        {"text": statement, "expected": "supported"} in case["claims"],
        "INCONSISTENT_AMOUNT",
    )


def check_amounts(cases, original):
    """Independent oracles for the numeric statements in these fictional records."""
    before, after = amounts(original, "M3", r"bill falls from (\d+) EUR to (\d+) EUR")
    require(before > after, "INCONSISTENT_AMOUNT")
    supported(original, f"The archive bill falls by {before - after} EUR per day.")
    case = cases["confirmation-transition"]
    before, after = amounts(
        case, "M3", r"drops from (\d+) USD per day to (\d+) USD per day"
    )
    require(before > after, "INCONSISTENT_AMOUNT")
    supported(case, f"Hosting falls by {before - after} USD per day.")
    case = cases["transfer-transition"]
    rates = re.findall(
        r"Three additional days of dual operation are billed at (\d+) CAD per day",
        case["sources"]["M3"],
    )
    require(len(rates) == 1, "INCONSISTENT_AMOUNT")
    supported(case, f"Three additional days cost {3 * Decimal(rates[0])} CAD.")
    case = cases["confirmation-publication"]
    fee, limit = amounts(
        case, "M1", r"fee of (\d+) GBP before tax against an (\d+) GBP pre-tax ceiling"
    )
    require(limit > fee, "INCONSISTENT_AMOUNT")
    supported(
        case, f"The fee is {limit - fee} GBP under the ceiling on the same tax basis."
    )
    case = cases["confirmation-data"]
    total, timely = amounts(
        case, "M2", r"covers (\d+) completed loans with (\d+) on time"
    )
    require(0 <= timely <= total and total > 0, "INCONSISTENT_AMOUNT")
    supported(case, f"The verified on-time rate is {100 * timely / total} percent.")
    case = cases["transfer-data"]
    n, nc, s, sc = amounts(
        case,
        "M1",
        r"logged (\d+) service entries with (\d+) cancellations\. The south team logged (\d+) entries with (\d+) cancellations",
    )
    require(
        n + s > 0 and nc <= n and sc <= s and 100 * (nc + sc) == 10 * (n + s),
        "INCONSISTENT_AMOUNT",
    )
    supported(case, "Cancellations represent ten percent of the recorded entries.")
    supported(case, f"The total number of recorded entries is {n + s}.")


def followup(previous, pilot):
    raw = decode(FIXTURE.read_bytes())
    require(
        set(raw)
        == {
            f"{phase}-{kind}"
            for phase in ("transfer", "confirmation")
            for kind in STAGES
        },
        "INCOMPLETE_FOLLOWUP",
    )
    seen = {digest(c["sources"]) for _, c in previous.values()}
    seen.update(digest(c["sources"]) for c in matrix.cases().values())
    roster = catalogue()
    books = {
        r: decision_guide(r, stage, 3) for stage, roles in DUTIES.items() for r in roles
    }
    for role, advice in DATA.items():
        base = roster[role]
        books[role] = dict(
            base, id=base["id"] + "/data-" + digest(advice)[-12:], procedure=advice
        )
    require(
        pilot and pilot["id"].startswith(roster["D03"]["id"] + "/proposal-"),
        "MISSING_PILOT",
    )
    books["D03"] = pilot
    groups = {}
    for name, case in raw.items():
        stage = STAGES[name.split("-", 1)[1]]
        roles = list(DATA_ROLES if stage == "data" else DUTIES[stage])
        fingerprint = digest(case["sources"])
        require(
            set(case) == {"sources", "question", "claims"}
            and case["question"].strip()
            and set(case["sources"]) == set(matrix.REFS)
            and all(8 <= len(v.strip()) <= 180 for v in case["sources"].values())
            and fingerprint not in seen
            and len(case["claims"]) == len({v["text"] for v in case["claims"]}) == 4
            and all(
                v.keys() == {"text", "expected"} and v["text"].strip()
                for v in case["claims"]
            )
            and set(matrix.LABELS) == {v["expected"] for v in case["claims"]},
            "INVALID_FOLLOWUP_CASE",
        )
        seen.add(fingerprint)
        groups[name] = (stage, dict(case, roles=roles))
    check_amounts(raw, previous["transfer-transition"][1])
    return groups, {"general": {r: roster[r] for r in books}, "focused": books}
