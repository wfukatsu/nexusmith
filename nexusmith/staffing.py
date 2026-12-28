"""Opt-in estimates for supplemental advice. Execution quotas remain authoritative."""

import re
from itertools import combinations

from .brief import ROSTER, phrase, require

INFRASTRUCTURE = {
    "F01": "cross-platform architecture",
    "F10": "operating cost and billing",
}
OPTIONAL = {
    **INFRASTRUCTURE,
    "A02": "AI research and experimental design",
    "B02": "business model and market alternatives",
    "D04": "data quality, populations and denominators",
    "F09": "service reliability and operating capacity",
    "I02": "enterprise dependencies and transition architecture",
    "I06": "portfolio sequencing and resource conflicts",
    "U01": "user research and sampling",
    "U02": "assisted journeys and service capacity",
}

# Structured intake categories only. A note or a role name in a source cannot opt in.
REVIEWERS = {
    "platform_capacity": "F01",
    "usage_charges": "F10",
    "experiment_design": "A02",
    "market_alternatives": "B02",
    "population": "D04",
    "service_reliability": "F09",
    "interfaces": "I02",
    "portfolio": "I06",
    "user_research": "U01",
    "service_capacity": "U02",
}


def supplemental_signals(requested, platforms, roadmap):
    """Use only the original requirements. No generated signal triggers another."""
    signals = {}
    if "D01" in requested and any(r.startswith("A0") for r in requested):
        signals["ai_experiment"] = ["A02", "D04"]
    if {"D01", "B04"} <= requested.keys():
        signals["data_returns"] = ["D04"]
    if platforms and roadmap:
        signals["platform_cutover"] = ["F09", "I02"]
    if "B01" in requested and roadmap:
        signals["portfolio_sequence"] = ["I06"]
    if {"B01", "B03"} <= requested.keys():
        signals["market_alternatives"] = ["B02"]
    if requested.keys() & {"U03", "U04"} and requested.keys() & {"B03", "B04"}:
        signals["service_economics"] = ["U01", "U02"]
    return signals


def validate(policy, nodes=None):
    require(
        isinstance(policy, dict)
        and policy.keys() - {"extended", "minimal", "evidence"}
        == {"initial_limit", "estimates"}
        and type(policy.get("extended", False)) is bool
        and type(policy.get("minimal", False)) is bool
        and type(policy["initial_limit"]) is int
        and 0 <= policy["initial_limit"] <= 10**9
        and isinstance(policy["estimates"], dict)
        and policy["estimates"].keys()
        <= (OPTIONAL if policy.get("extended") else INFRASTRUCTURE).keys()
        and all(
            type(v) is int and 0 < v <= 10**9 for v in policy["estimates"].values()
        ),
        "INVALID_STAFFING",
    )
    if "evidence" in policy:
        evidence = policy["evidence"]
        require(
            policy.get("minimal") is True
            and isinstance(evidence, dict)
            and evidence
            and evidence.keys() <= REVIEWERS.keys()
            and isinstance(nodes, dict),
            "INVALID_STAFFING_EVIDENCE",
        )
        for refs in evidence.values():
            require(
                isinstance(refs, list)
                and 1 <= len(refs) <= 20
                and all(
                    isinstance(ref, str)
                    and re.fullmatch(r"(F|AS)-[0-9]{3,6}", ref)
                    and ref in nodes
                    for ref in refs
                )
                and len(set(refs)) == len(refs),
                "INVALID_STAFFING_EVIDENCE",
            )


def select(policy, signals, required, *, nodes=None):
    """Select optional first-wave reviewers without changing required assignments."""
    validate(policy, nodes)
    eligible = OPTIONAL if policy.get("extended") else INFRASTRUCTURE
    minimal = policy.get("minimal", False)
    topics = {
        key: eligible.keys() & set(group)
        for key, group in signals.items()
        if eligible.keys() & set(group)
    }
    coverage = {
        role: sorted(k for k, group in signals.items() if role in group)
        for role in sorted(eligible.keys() - required.keys())
    }
    coverage = {k: v for k, v in coverage.items() if v}
    rates = policy["estimates"]
    require(coverage.keys() <= rates.keys(), "STAFFING_ESTIMATE_REQUIRED")
    options = []
    for size in range(len(coverage) + 1):
        for subset in combinations(coverage, size):
            cost = sum(rates[r] for r in subset)
            if cost <= policy["initial_limit"]:
                if minimal:
                    assigned = required.keys() | set(subset)
                    score = sum(bool(group & assigned) for group in topics.values())
                else:
                    score = sum(len(coverage[r]) for r in subset)
                options.append((-score, size if minimal else 0, cost, subset))
    _, _, cost, chosen = min(options)
    details = {}
    review = {REVIEWERS[k]: sorted(v) for k, v in policy.get("evidence", {}).items()}
    if review:
        require(
            review.keys() <= eligible.keys() & (coverage.keys() | required.keys()),
            "INELIGIBLE_EVIDENCE_REVIEWER",
        )
        # Preserve the initial coverage. Fit as many additional source owners as possible
        # within the remaining estimate. Overflow is a required second wave.
        extra = sorted(
            review.keys() - required.keys() - set(chosen), key=lambda r: (rates[r], r)
        )
        for role in extra:
            if cost + rates[role] <= policy["initial_limit"]:
                chosen += (role,)
                cost += rates[role]
        details.update(
            evidence_reviews=review,
            required_followup=sorted(set(extra) - set(chosen)),
        )
    version = "proposal@3" if policy.get("extended") else "proposal@2"
    if minimal:
        version = "proposal@5" if review else "proposal@4"
        assigned = required.keys() | set(chosen)
        first = {k: sorted(group & assigned) for k, group in topics.items()}
        details.update(
            initial_reviewers=first,
            uncovered_signals=sorted(k for k, roles in first.items() if not roles),
        )
    return {
        "policy": version,
        **details,
        "coverage": coverage,
        "initial_limit": policy["initial_limit"],
        "estimates": {r: rates[r] for r in coverage},
        "initial_estimate": cost,
        **({"assigned_estimate": cost} if minimal or policy.get("extended") else {}),
        "maximum_estimate": sum(rates[r] for r in coverage),
        "deferred": sorted(coverage.keys() - set(chosen)),
        "activated": {},
    }


def candidates(state, role):
    from .specialists import stage

    policy = state.get("selection") or {}
    if (
        stage(role) != "analysis"
        or policy.get("activated")
        or role in policy.get("deferred", [])
    ):
        return {}
    return {k: OPTIONAL[k] for k in policy.get("deferred", [])}


def focus_refs(state, role):
    """Bind intake evidence to the current revision and preserve peer requests."""
    policy = state.get("selection") or {}
    assigned = policy.get("evidence_reviews", {}).get(role, [])
    refs = {f"{key}@{state['versions'][key]}" for key in assigned}
    return sorted(refs | {r["ref"] for r in policy.get("activated", {}).get(role, [])})


def check_requests(options, note):
    requests = note.get("specialist_requests", [])
    require(
        isinstance(requests, list) and len(requests) <= len(options),
        "INVALID_SPECIALIST_REQUEST",
    )
    seen = set()
    for item in requests:
        require(
            isinstance(item, dict)
            and item.keys() == {"role", "ref", "reason"}
            and isinstance(item["role"], str)
            and item["role"] in options
            and item["role"] not in seen
            and item["ref"] in note["basis_refs"]
            and phrase(item["reason"], 500),
            "INVALID_SPECIALIST_REQUEST",
        )
        seen.add(item["role"])


def pending_analysis(state):
    from .specialists import stage

    return [
        key
        for key, ticket in state["tasks"].items()
        if stage(ticket["role"]) == "analysis" and key not in state["submissions"]
    ]


def extend(state):
    """Called inside the last first-wave submission transaction, before synthesis."""
    policy = state.get("selection") or {}
    if not policy.get("deferred") or policy["activated"] or pending_analysis(state):
        return
    for role in policy.get("required_followup", []):
        policy["activated"][role] = [
            {"origin": "intake", "ref": ref, "reason": "Review the assigned source."}
            for ref in focus_refs(state, role)
        ]
    for key, note in sorted(state["submissions"].items()):
        for item in note.get("specialist_requests", []):
            policy["activated"].setdefault(item["role"], []).append(
                {"task": key, "ref": item["ref"], "reason": item["reason"]}
            )
    for role in sorted(policy["activated"]):
        index = len(state["tasks"]) + 1
        state["tasks"][f"TSK-{index:03}@{state['workflow_count']}"] = dict(
            role=role, **ROSTER[role]
        )
    if policy["activated"]:
        if "assigned_estimate" in policy:
            policy["assigned_estimate"] = policy["initial_estimate"] + sum(
                policy["estimates"][role] for role in policy["activated"]
            )
        state["missing"] = sorted(
            set(policy["activated"]).intersection(policy.get("unavailable", []))
        )
        for key in ("plan", "recommendation", "production", "review", "handover"):
            state["confirmations"].pop(key, None)


def reset(state):
    """A correction invalidates the evidence underpinning conditional assignments."""
    policy = state.get("selection") or {}
    if policy.get("activated"):
        state["tasks"] = {
            key: task
            for key, task in state["tasks"].items()
            if task["role"] not in policy["activated"]
        }
        policy["activated"] = {}
        if "assigned_estimate" in policy:
            policy["assigned_estimate"] = policy["initial_estimate"]
        state["missing"] = []
