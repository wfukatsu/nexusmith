"""Opt-in estimates for supplemental advice. Execution quotas remain authoritative."""

import re
from fractions import Fraction
from itertools import combinations

from .brief import ROSTER, phrase, require
from .ledger import BINARY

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
PAIRED_TOPICS = {
    "multiple_platforms", "ai_experiment", "platform_cutover", "service_economics"
}
ADAPTIVE_POLICIES = {"proposal@6", "proposal@7", "proposal@8"}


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
        and policy.keys() - {"extended", "minimal", "evidence", "adaptive", "criterion_topics", "sensitivity"}
        == {"initial_limit", "estimates"}
        and type(policy.get("extended", False)) is bool
        and type(policy.get("minimal", False)) is bool
        and type(policy.get("adaptive", False)) is bool
        and (not policy.get("adaptive") or policy.get("minimal") is True)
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
    if "criterion_topics" in policy:
        mapping = policy["criterion_topics"]
        require(
            policy.get("adaptive") is True
            and isinstance(nodes, dict)
            and isinstance(mapping, dict)
            and mapping
            and mapping.keys() <= nodes.keys()
            and all(
                isinstance(key, str)
                and re.fullmatch(r"CR-[0-9]{3,6}", key)
                and isinstance(names, list)
                and 1 <= len(names) <= len(PAIRED_TOPICS)
                and all(isinstance(n, str) and n in PAIRED_TOPICS for n in names)
                and len(names) == len(set(names))
                for key, names in mapping.items()
            ),
            "INVALID_CRITERION_TOPICS",
        )
    if "sensitivity" in policy:
        variations = policy["sensitivity"]
        require(
            isinstance(variations, dict)
            and variations
            and variations.keys() <= policy.get("criterion_topics", {}).keys(),
            "INVALID_SENSITIVITY",
        )
        for key, refs in variations.items():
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
                "INVALID_SENSITIVITY", key,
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
    for names in policy.get("criterion_topics", {}).values():
        require(all(len(topics.get(n, ())) > 1 for n in names), "INELIGIBLE_CRITERION_TOPIC")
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


def _factors(rows, criteria, mode, customer):
    """Walk only the inputs used by these decisions, counting shared rows once."""
    relevant = set()
    pending = criteria.copy()
    while pending:
        key = pending.pop()
        if key not in relevant:
            relevant.add(key)
            pending.extend(rows[key].get("inputs", []))
    factors = []
    if sum(rows[k].get("op") not in (None, "copy") for k in relevant - set(criteria)) >= 2:
        factors.append("multiple_calculations")
    if any(rows[k]["exact"] is None for k in relevant):
        factors.append("unresolved_value")
    if any(k.startswith("AS-") for k in relevant):
        factors.append("assumption")
    for key in criteria:
        left, right = (rows[k]["exact"] for k in rows[key]["inputs"])
        if left is not None and left == right:
            factors.append("at_threshold")
            break
    if mode == "Strict":
        factors.append("strict_review")
    if customer:
        factors.append("customer_exposure")
    return factors


def sensitivity_alerts(variations, rows):
    """Check alternative observations without replacing the authoritative values."""
    alerts = {}
    for key, refs in sorted(variations.items()):
        rule = rows[key]
        original, limit = rule["inputs"]
        bound = rows[limit]["exact"]
        for ref in sorted(refs):
            other = rows[ref]
            require(
                ref not in rule["inputs"]
                and all(other[k] == rows[original][k] for k in ("unit", "tax", "scope")),
                "INCOMPARABLE_SENSITIVITY", key,
            )
            if None in (rule["exact"], other["exact"], bound):
                reason = "uncertain_alternative"
            else:
                alternative = BINARY["CR"][rule["op"]](Fraction(other["exact"]), Fraction(bound))
                if alternative == rule["exact"]:
                    continue
                reason = "decision_reversal"
            alerts.setdefault(key, {})[ref] = reason
    return alerts


def _assessment(spec, mode, audience):
    from .brief import compute

    rows = compute(spec)["rows"]
    criteria = [key for key in rows if key.startswith("CR-")]
    customer = audience == "customer" or spec.get("scope") == "customer"
    alerts = sensitivity_alerts(spec.get("staffing", {}).get("sensitivity", {}), rows)

    def reasons(keys):
        extra = {reason for k in keys for reason in alerts.get(k, {}).values()}
        return _factors(rows, keys, mode, customer) + sorted(extra)

    factors = reasons(criteria)
    mapping = spec.get("staffing", {}).get("criterion_topics", {})
    scoped = {}
    for topic in sorted({name for names in mapping.values() for name in names}):
        # An unassigned criterion continues to affect every topic. Complexity
        # remains global even when the calculations span different decisions.
        relevant = [k for k in criteria if k not in mapping or topic in mapping[k]]
        local = reasons(relevant)
        scoped[topic] = [f for f in factors if f == "multiple_calculations" or f in local]
    return factors, scoped, alerts


def decision_factors(spec, mode, audience):
    """Use only the quantitative decision graph and declared exposure."""
    return _assessment(spec, mode, audience)[0]


def adapt(policy, spec, mode, audience):
    """Reserve complementary reviewers for exposed decisions without enlarging wave one."""
    factors, scoped, alerts = _assessment(spec, mode, audience)
    deferred = set(policy["deferred"])
    reserved = deferred.intersection(policy.get("evidence_reviews", {}))
    # Only broaden topics where the proposal already defines complementary expertise.
    extra = {}
    for topic, initial in policy["initial_reviewers"].items():
        remaining = {r for r in deferred if topic in policy["coverage"][r]}
        if scoped.get(topic, factors) and len(remaining | set(initial)) > 1:
            for role in sorted(remaining - reserved):
                extra.setdefault(role, []).append(topic)
    if scoped:
        policy["topic_factors"] = {
            topic: scoped.get(topic, factors)
            for topic in sorted(PAIRED_TOPICS.intersection(policy["initial_reviewers"]))
        }
    version = "proposal@7" if scoped else "proposal@6"
    if "sensitivity" in spec["staffing"]:
        version = "proposal@8"
        policy["sensitivity_alerts"] = alerts
        policy["sensitivity_reviews"] = {}
        for key, variants in alerts.items():
            refs = {*spec["nodes"][key]["inputs"], *variants}
            for topic in spec["staffing"]["criterion_topics"][key]:
                reviewers = set(policy["initial_reviewers"][topic])
                reviewers.update(r for r, topics in policy["coverage"].items() if topic in topics)
                for role in sorted(reviewers):
                    old = policy["sensitivity_reviews"].get(role, [])
                    policy["sensitivity_reviews"][role] = sorted(refs.union(old))
    policy.update(
        policy=version,
        decision_factors=factors,
        additional_reviews={r: sorted(topics) for r, topics in extra.items()},
        required_followup=sorted(reserved | extra.keys()),
    )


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
    assigned = set(policy.get("evidence_reviews", {}).get(role, []))
    assigned.update(policy.get("sensitivity_reviews", {}).get(role, []))
    refs = {f"{key}@{state['versions'][key]}" for key in assigned}
    return sorted(refs | {r["ref"] for r in policy.get("activated", {}).get(role, []) if "ref" in r})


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
        if role in policy.get("additional_reviews", {}):
            topics = policy["additional_reviews"][role]
            factors = policy["decision_factors"]
            if "topic_factors" in policy:
                factors = [f for f in factors if any(f in policy["topic_factors"][t] for t in topics)]
            policy["activated"][role].append({
                "origin": "assessment", "topics": topics, "factors": factors,
            })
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
    if policy.get("policy") in ADAPTIVE_POLICIES:
        adapt(policy, state["brief"], state["mode"], state["audience"])
        required = {t["role"] for t in state["tasks"].values()} | set(policy["required_followup"])
        state["missing"] = sorted(required.intersection(policy.get("unavailable", [])))
