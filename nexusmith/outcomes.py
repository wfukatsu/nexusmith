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
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("input", type=Path, nargs="?")
    source.add_argument("--template", type=Path, help="Write a private blank measurement form")
    p.set_defaults(handler=outcomes)


def outcomes(args):
    if args.input:
        return summarize(decode(args.input.read_bytes()))
    from .discovery import save

    case = {
        "id": None, "comparable": None, "before": dict.fromkeys(STAGES), "after": dict.fromkeys(STAGES),
        "model_minutes": None, "wait_minutes": None, "yen": None, "major": None,
        "quality_before": None, "quality_after": None,
    }
    period = {
        "start": None, "end": None,
        "proposals": [{"id": None, "date": None}],
        "deals": [{"id": None, "proposal": None, "date": None, "qualified": None}],
    }
    form = {
        "fictional": None, "as_of": None,
        "policy": {"minimum": 3, "scope": None, "quality": None, "qualified": None},
        "cases": [case] * 3, "cohorts": [period, period],
    }
    save(args.template.parent, args.template.name, form)
    return {"template_created": True, "eligible_for_business_reporting": False}


def cohort(rows, as_of, minimum):
    start, end = (date.fromisoformat(rows[k]) for k in ("start", "end"))
    require(start < end, "INVALID_PERIOD")
    proposals = [Proposal(p["id"], date.fromisoformat(p["date"])) for p in rows["proposals"]]
    first = {}
    for proposal in proposals:
        require(phrase(proposal.key) and proposal.presented <= as_of, "INVALID_DEAL")
        first[proposal.key] = min(first.get(proposal.key, proposal.presented), proposal.presented)
    deals = [
        Deal(d["id"], d["proposal"], date.fromisoformat(d["date"]), d["qualified"]) for d in rows["deals"]
    ]
    require(
        all(
            phrase(d.key)
            and type(d.qualified) is bool
            and d.accepted <= as_of
            and phrase(d.proposal)
            and d.proposal in first
            for d in deals
        ),
        "INVALID_DEAL",
    )
    by_id = {}
    for deal in deals:
        require(by_id.setdefault(deal.key, deal) == deal, "CONFLICTING_DEAL")
    require(
        all(not d.qualified or d.accepted >= first[d.proposal] for d in by_id.values()),
        "DEAL_BEFORE_PROPOSAL",
    )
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
    require(
        len(periods) == 2
        and date.fromisoformat(periods[0]["end"]) <= date.fromisoformat(periods[1]["start"]),
        "INVALID_PERIOD",
    )
    previous, current = [cohort(p, as_of, policy["minimum"]) for p in periods]
    for kind in ("proposals", "deals"):
        prior_ids, current_ids = ({row["id"] for row in p[kind]} for p in periods)
        require(prior_ids.isdisjoint(current_ids), "DUPLICATE_COHORT_ID")
    same = True
    for key in ("start", "end"):
        old, new = [date.fromisoformat(p[key]) for p in periods]
        same &= old.year + 1 == new.year and (old.month, old.day) == (new.month, new.day)
    future = not data["fictional"] and as_of > date.today()
    known = same and not future and all(p["rate"] is not None for p in (previous, current))
    limits = []
    if data["fictional"]:
        limits.append("fictional_inputs_only")
    if future:
        limits.append("future_observation")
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
    eligible = not limits and known and change is not None
    targets = {str(k): change * 100 >= k if change is not None else None for k in (30, 50)}
    return {
        "limitations": limits,
        "eligible_for_business_reporting": eligible,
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
        "measured_yen": None if data["fictional"] else total("yen"),
        "simulated_yen": total("yen") if data["fictional"] else None,
        "unpriced": sum(c["yen"] is None for c in matched),
        "major_omissions": total("major"),
        "quality_means": [round(total(k) / len(matched), 2) for k in ("quality_before", "quality_after")]
        if enough
        else None,
        "reduction_percent": round(float(change) * 100, 2) if change is not None else None,
        "targets": targets,
        "verified_targets": targets if eligible else dict.fromkeys(targets),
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
