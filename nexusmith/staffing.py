"""Opt-in estimates for supplemental advice. Execution quotas remain authoritative."""

from itertools import combinations

from .brief import ROSTER, phrase, require

OPTIONAL = {"F01": "cross-platform architecture", "F10": "operating cost and billing"}


def validate(policy):
    require(
        isinstance(policy, dict)
        and policy.keys() == {"initial_limit", "estimates"}
        and type(policy["initial_limit"]) is int
        and 0 <= policy["initial_limit"] <= 10**9
        and isinstance(policy["estimates"], dict)
        and policy["estimates"].keys() <= OPTIONAL.keys()
        and all(
            type(v) is int and 0 < v <= 10**9 for v in policy["estimates"].values()
        ),
        "INVALID_STAFFING",
    )


def select(policy, signals, required):
    """Maximize covered role/signal pairs, then prefer lower cost and stable role order."""
    validate(policy)
    coverage = {
        role: sorted(k for k, group in signals.items() if role in group)
        for role in sorted(OPTIONAL.keys() - required.keys())
    }
    coverage = {k: v for k, v in coverage.items() if v}
    rates = policy["estimates"]
    require(coverage.keys() <= rates.keys(), "STAFFING_ESTIMATE_REQUIRED")
    options = []
    for size in range(len(coverage) + 1):
        for subset in combinations(coverage, size):
            cost = sum(rates[r] for r in subset)
            if cost <= policy["initial_limit"]:
                options.append((-sum(len(coverage[r]) for r in subset), cost, subset))
    _, cost, chosen = min(options)
    return {
        "policy": "proposal@2",
        "coverage": coverage,
        "initial_limit": policy["initial_limit"],
        "estimates": {r: rates[r] for r in coverage},
        "initial_estimate": cost,
        "maximum_estimate": sum(rates[r] for r in coverage),
        "deferred": sorted(coverage.keys() - set(chosen)),
        "activated": {},
    }


def candidates(state, role):
    from .specialists import stage

    policy = state.get("selection") or {}
    if stage(role) != "analysis" or policy.get("activated"):
        return {}
    return {k: OPTIONAL[k] for k in policy.get("deferred", [])}


def focus_refs(state, role):
    """Point a follow-up at the cited rows without exposing a peer's reasoning."""
    activated = (state.get("selection") or {}).get("activated", {})
    return sorted({r["ref"] for r in activated.get(role, [])})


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
        state["missing"] = []
