"""Read a scoped event catalog and schedule a five-year migration."""

import itertools
import re
from collections import Counter
from fractions import Fraction
from graphlib import CycleError, TopologicalSorter

from .brief import Problem, digest, phrase, require

LAYERS = ("business", "data", "application", "infrastructure")
CHAIN = ("migration", "reconciliation", "acceptance", "rollback", "retirement")


def words(item, names, limit=140):
    require(all(phrase(item[key], limit) for key in names), "INVALID_STRATEGY")


def index(items, pattern, limit=24):
    require(isinstance(items, list) and 1 <= len(items) <= limit, "INVALID_STRATEGY")
    result = {}
    for item in items:
        key = item["id"]
        require(re.fullmatch(pattern, key) and key not in result, "INVALID_STRATEGY")
        result[key] = item
    return result


def catalog(architecture, steps):
    """Version 1 is a design catalog. Never infer live behavior or permission from scope."""
    a = architecture
    words(a, ("source",))
    require(type(a["revision"]) is int and a["revision"] > 0, "INVALID_REVISION")
    require(
        a["disclosure"] == "internal" and a["approved"] is True,
        "SCOPE_DENIED",
        status="denied",
    )
    require(a["method"] in ("report", "nexus-architect"), "INVALID_STRATEGY")
    require(
        isinstance(a["unassessed"], list) and all(phrase(v) for v in a["unassessed"])
    )
    require(a["method"] != "report" or a["unassessed"], "UNASSESSED_SCOPE_REQUIRED")
    require(isinstance(a["allowed_contexts"], list), "CATALOG_SCOPE")
    scope = set(a["allowed_contexts"])
    require(0 < len(scope) <= 40 and all(phrase(v, 48) for v in scope))
    doc = a["catalog"]
    if "catalog_digest" in a:
        require(a["catalog_digest"] == digest(doc), "CATALOG_DIGEST_MISMATCH")
    require(
        type(doc["schema_version"]) is int and doc["schema_version"] == 1,
        "UNSUPPORTED_CATALOG_VERSION",
    )
    contexts = doc["contexts"]
    require(
        isinstance(contexts, list)
        and len(contexts) == len(set(contexts))
        and set(contexts) <= scope,
        "CATALOG_SCOPE",
    )
    require(
        isinstance(doc["events"], list) and len(doc["events"]) <= 128, "INVALID_CATALOG"
    )
    links = {k: [] for k in contexts}
    events = {}
    for i, event in enumerate(doc["events"]):
        name = event["name"]
        require(phrase(name, 64) and name not in events, "INVALID_EVENT")
        origin = event["publisher"]["bounded_context"]
        require(
            isinstance(event["consumers"], list) and len(event["consumers"]) <= 128,
            "INVALID_EVENT",
        )
        targets = [c["bounded_context"] for c in event["consumers"]]
        require(origin in links and set(targets) <= set(links), "CATALOG_SCOPE")
        links[origin].extend(targets)
        events[name] = {
            "origin": origin,
            "targets": targets,
            "locator": f"/events/{i}",
            "digest": digest(event),
        }
    warnings = []
    try:
        tuple(TopologicalSorter(links).static_order())
    except CycleError as exc:
        warnings.append({"code": "CONTEXT_CYCLE", "contexts": exc.args[1]})
    missing = sorted(scope - set(contexts))
    if missing:
        warnings.append({"code": "MISSING_CONTEXT", "contexts": missing})
    findings = {}
    require(isinstance(a["findings"], list) and 1 <= len(a["findings"]) <= 128)
    for item in a["findings"]:
        name = item["event"]
        words(item, ("event", "risk", "target", "owner"))
        require(
            item["step"] in steps
            and name not in findings
            and item["status"] in ("verified", "pending", "withdrawn"),
            "INVALID_FINDING",
        )
        status = (
            item["status"]
            if name in events or item["status"] == "withdrawn"
            else "missing"
        )
        findings[name] = {
            **item,
            "status": status,
            "dependency": events.get(name),
            "uses": [
                "as-is.drawio",
                "target.drawio",
                "risk.md",
                "decision.md",
                "strategy.xlsx",
                "roadmap.drawio",
            ],
        }
        if status != "verified":
            warnings.append(
                {
                    "code": "FINDING_" + status.upper(),
                    "step": item["step"],
                    "event": name,
                }
            )
    return {
        "source": a["source"],
        "revision": a["revision"],
        "method": a["method"],
        "disclosure": a["disclosure"],
        "unassessed": a["unassessed"],
        "events": events,
        "findings": findings,
        "warnings": warnings,
    }


def schedule(migration, value):
    """Allocate fixed work pro rata by month. Charge overlap from migration start through retirement."""
    steps = index(migration["steps"], r"M\d{2}")
    layers = migration["layers"]
    require(set(layers) == set(LAYERS), "MISSING_LAYER")
    for layer in layers.values():
        words(layer, ("current", "target"))
        require(layer["step"] in steps, "INVALID_REFERENCE")
    dependencies = {}
    stages = {}
    for key, step in steps.items():
        words(step, ("owner", "purpose", "effect", "done", "stop"))
        require(phrase(step["name"], 32), "INVALID_ROADMAP")
        parents = step["after"]
        require(
            isinstance(parents, list)
            and len(set(parents)) == len(parents) <= 3
            and set(parents) <= steps.keys(),
            "INVALID_REFERENCE",
        )
        dependencies[key] = parents
        kind = step["stage"]
        if kind != "other":
            require(kind in CHAIN and kind not in stages, "INVALID_STAGE")
            stages[kind] = key
    try:
        order = tuple(TopologicalSorter(dependencies).static_order())
    except CycleError:
        raise Problem("SCHEDULE_CYCLE") from None
    require(stages.keys() == set(CHAIN), "MISSING_STAGE")

    def integer(ref, unit, minimum=0):
        number = value(ref, unit)
        require(
            number is not None and number.denominator == 1 and number >= minimum,
            "MISSING_PLAN_VALUE",
            ref,
        )
        return int(number)

    plan, ancestors = {}, {}
    staff = Counter()
    spend = Counter()
    for key in order:
        step = steps[key]
        parents = dependencies[key]
        ancestors[key] = set(parents).union(*(ancestors[p] for p in parents))
        start = max((plan[p]["end"] for p in parents), default=0) + 1
        length = integer(step["duration"], "months", 1) + integer(
            step["delay"], "months"
        )
        end = start + length - 1
        require(end <= 600, "PLAN_TOO_LONG")
        cost = integer(step["cost"], "JPY")
        people = integer(step["people"], "people", 1)
        annual = Counter()
        for month in range(start, end + 1):
            money = Fraction(cost, length)
            annual[(month - 1) // 12] += money
            spend[(month - 1) // 12] += money
            staff[month] += people
        plan[key] = {
            **step,
            "start": start,
            "end": end,
            "amount": cost,
            "staff": people,
            "annual_cost": [str(annual[i]) for i in range(5)],
            "annual_staff": [
                people if start <= 12 * (i + 1) and end > 12 * i else 0
                for i in range(5)
            ],
        }
    for prev, current in itertools.pairwise(CHAIN):
        require(stages[prev] in ancestors[stages[current]], "INVALID_STAGE_ORDER")
    first, last = plan[stages["migration"]]["start"], plan[stages["retirement"]]["end"]
    overlap = last - first + 1
    rate = integer(migration["dual_run_rate"], "JPY/months")
    for month in range(first, last + 1):
        spend[(month - 1) // 12] += rate
    limits = migration["years"]
    require(isinstance(limits, list) and len(limits) == 5, "INVALID_HORIZON")
    years, warnings = [], []
    for i, limit in enumerate(limits):
        budget, cap = integer(limit["budget"], "JPY"), integer(limit["staff"], "people")
        peak = max(staff[j] for j in range(12 * i + 1, 12 * i + 13))
        years.append(
            {
                "year": i + 1,
                "budget": budget,
                "cap": cap,
                "cost": str(spend[i]),
                "peak": peak,
            }
        )
        for violation, code in (
            (spend[i] > budget, "BUDGET_EXCEEDED"),
            (peak > cap, "STAFF_EXCEEDED"),
        ):
            if violation:
                warnings.append({"code": code, "year": i + 1})
    if max(s["end"] for s in plan.values()) > 60:
        warnings.append({"code": "HORIZON_EXCEEDED"})
    return {
        "steps": list(plan.values()),
        "layers": layers,
        "years": years,
        "retirement": last,
        "overlap": overlap,
        "rate": rate,
        "double_cost": rate * overlap,
        "investment": int(sum(spend.values())),
        "warnings": warnings,
    }
