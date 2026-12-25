"""Compare matched work and 90-day opportunity cohorts without disclosing individual cases."""

from datetime import date
from pathlib import Path

from .brief import decode, phrase, require
from .comparison import Deal, Proposal, conversion, reduction

STAGES = ("research", "production", "review", "correction")


def configure(commands):
    p = commands.add_parser(
        "outcomes", help="Calculate anonymized matched effort, quality and opportunity counts"
    )
    p.add_argument("input", type=Path)
    p.set_defaults(handler=lambda a: summarize(decode(a.input.read_bytes())))


def cohort(rows, as_of, minimum):
    start, end = (date.fromisoformat(rows[k]) for k in ("start", "end"))
    require(start < end, "INVALID_PERIOD")
    proposals = [Proposal(p["id"], date.fromisoformat(p["date"])) for p in rows["proposals"]]
    deals = [
        Deal(d["id"], d["proposal"], date.fromisoformat(d["date"]), d["qualified"]) for d in rows["deals"]
    ]
    require(
        all(phrase(p.key) and p.presented <= as_of for p in proposals)
        and all(
            phrase(d.key)
            and type(d.qualified) is bool
            and d.accepted <= as_of
            and d.proposal in {p.key for p in proposals}
            for d in deals
        ),
        "INVALID_DEAL",
    )
    by_id = {}
    for deal in deals:
        require(by_id.setdefault(deal.key, deal) == deal, "CONFLICTING_DEAL")
    if (as_of - end).days < 90:
        return {"reason": "incomplete_observation", "rate": None}
    n, c, d, rate = conversion(proposals, deals, start, end, as_of)
    if n < minimum:
        return {"reason": "insufficient_sample", "rate": None}
    return {
        "proposals": n,
        "converted": c,
        "deals": d,
        "rate": round(float(rate), 4),
        "duplicate_records": len(deals) - len(by_id),
    }


def summarize(data):
    policy = data["policy"]
    rows = data["cases"]
    require(
        type(data["fictional"]) is bool
        and all(phrase(c["id"]) for c in rows)
        and len({c["id"] for c in rows}) == len(rows)
        and all(phrase(policy[k], 500) for k in ("scope", "quality", "qualified"))
        and type(policy["minimum"]) is int
        and policy["minimum"] >= 3,
        "INVALID_PLAN",
    )
    matched = [c for c in rows if c["comparable"] is True]
    enough = len(matched) >= policy["minimum"]
    for c in matched:
        for label in ("before", "after"):
            work = c[label]
            require(
                set(work) == set(STAGES) and all(type(t) is int and t >= 0 for t in work.values()),
                "INVALID_MINUTES",
            )
        require(
            all(
                type(c[k]) is int and c[k] >= 0
                for k in ("model_minutes", "wait_minutes", "major", "quality_before", "quality_after")
            )
            and max(c["quality_before"], c["quality_after"]) <= 100
            and (c["yen"] is None or type(c["yen"]) is int and c["yen"] >= 0),
            "INVALID_OBSERVATION",
        )
    require(all(type(c["comparable"]) is bool for c in rows), "INVALID_PLAN")

    def total(key):
        return sum(c[key] for c in matched) if enough and all(c[key] is not None for c in matched) else None

    times = {
        label: {stage: sum(c[label][stage] for c in matched) for stage in STAGES}
        for label in ("before", "after")
    }
    change = reduction(*(sum(t.values()) for t in times.values()), comparable=enough)
    as_of = date.fromisoformat(data["as_of"])
    periods = data["cohorts"]
    require(len(periods) == 2, "INVALID_PERIOD")
    previous, current = [cohort(p, as_of, policy["minimum"]) for p in periods]
    same = True
    for key in ("start", "end"):
        old, new = [date.fromisoformat(p[key]) for p in periods]
        same &= old.year + 1 == new.year and (old.month, old.day) == (new.month, new.day)
    known = same and all(p["rate"] is not None for p in (previous, current))
    limits = []
    if data["fictional"]:
        limits.append("fictional_inputs_only")
    if not enough:
        limits.append("insufficient_matched_cases")
    elif not sum(times["before"].values()):
        limits.append("no_positive_baseline")
    if any(c["yen"] is None for c in matched):
        limits.append("incomplete_cost")
    if not same:
        limits.append("mismatched_periods")
    for cohort_row in (previous, current):
        if "reason" in cohort_row and cohort_row["reason"] not in limits:
            limits.append(cohort_row["reason"])
    return {
        "limitations": limits,
        "eligible_for_business_reporting": not limits and known and change is not None,
        "observation_days": 90,
        "human_totals": {stage: sum(t.values()) for stage, t in times.items()} if enough else None,
        "quality_change": round((total("quality_after") - total("quality_before")) / len(matched), 2)
        if enough
        else None,
        "fictional": data["fictional"],
        "matched": len(matched),
        "excluded": len(rows) - len(matched),
        "human_minutes": times if enough else None,
        "model_minutes": total("model_minutes"),
        "wait_minutes": total("wait_minutes"),
        "measured_yen": total("yen"),
        "unpriced": sum(c["yen"] is None for c in matched),
        "major_omissions": total("major"),
        "quality_means": [round(total(k) / len(matched), 2) for k in ("quality_before", "quality_after")]
        if enough
        else None,
        "reduction_percent": round(float(change) * 100, 2) if change is not None else None,
        "targets": {str(k): change * 100 >= k if change is not None else None for k in (30, 50)},
        "prior": previous,
        "current": current,
        "deal_count_change": current["deals"] - previous["deals"] if known else None,
        "conversion_change_points": (
            round(
                100
                * (
                    current["converted"] / current["proposals"]
                    - previous["converted"] / previous["proposals"]
                ),
                2,
            )
            if known
            else None
        ),
        "comparable_cohorts": known,
    }
