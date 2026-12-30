"""Portable proposal model. Only a closed set of arithmetic operations is executable."""

import hashlib
import json
import math
import re
from collections import Counter
from contextlib import contextmanager
from fractions import Fraction
from graphlib import CycleError
from itertools import groupby
from pathlib import Path

from .advisory import ROLES
from .ledger import BINARY, Record, order

ROOT = Path(__file__).parent
TOPICS = {
    **ROLES,
    "aws": ("F02",),
    "azure": ("F03",),
    "gcp": ("F04",),
    "oci": ("F05",),
    "onprem": ("F06",),
    "admin": ("AD01",),
    "files": ("AD02",),
    "email": ("AD03",),
    "slack": ("AD03",),
    "github": ("AD04",),
    "gitlab": ("AD04",),
    "video": ("C06",),
    "model": ("C05",),
    "ui": ("U04",),
    "user_research": ("U01",),
    "analysis": ("R01", "Q02"),
    "ledger": ("R03",),
    "questions": ("C01",),
}
LABELS = {"pass": "Pass", "fail": "Fail", "unknown": "Undetermined"}
# These two wire identifiers occur in saved 0.1.0 briefs. Retain their original
# spelling in stored quotes and history so previously issued references still match.
RATIO_UNITS = frozenset(("ratio", "\u6bd4\u7387"))
VERDICT_UNITS = frozenset(("verdict", "\u5224\u5b9a"))
SYMBOLS = {
    "add": "+",
    "subtract": "-",
    "multiply": "*",
    "divide": "/",
    "le": "<=",
    "lt": "<",
    "ge": ">=",
    "gt": ">",
    "eq": "=",
}
TEXT = ("title", "question", "owner", "alternative", "challenge", "pass", "fail", "next")
REQUIRED = {*TEXT, "flow", "metrics", "topics", "nodes"}


class Problem(Exception):
    def __init__(self, code, path="", status="needs_input", refs=()):
        super().__init__(code)
        self.code, self.path, self.status, self.refs = code, path, status, list(refs)


@contextmanager
def translate_failures(code, *, path="", status="needs_input"):
    """Preserve known problems and expose only a fixed code for unexpected failures."""
    try:
        yield
    except Problem:
        raise
    except Exception as cause:
        # The cause may contain private input. Only Problem fields may leave the caller.
        raise Problem(code, path, status) from cause


def require(test, code="INVALID_REQUEST", path="", status="needs_input"):
    if not test:
        raise Problem(code, path, status)


def unique(pairs):
    require(len(pairs) == len(dict(pairs)))
    return dict(pairs)


def finite_number(text):
    value = float(text)
    require(math.isfinite(value))
    return value


def decode(raw):
    require(len(raw) <= 2_000_000)
    return json.loads(raw, object_pairs_hook=unique, parse_float=finite_number,
                      parse_constant=lambda _: require(False))


def encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()


def digest(value):
    return "v1:sha256:" + hashlib.sha256(value if isinstance(value, bytes) else encoded(value)).hexdigest()


def phrase(value, limit=100):
    return (
        isinstance(value, str)
        and 0 < len(value) <= limit
        and value.strip()
        and all(c.isprintable() or c == "\N{IDEOGRAPHIC SPACE}" for c in value)
    )


def load_roster(raw):
    roster = decode(raw)
    counts = {"O": 1, "AD": 9, "R": 3, "B": 7, "I": 7, "D": 13, "A": 7, "S": 7, "F": 11, "U": 7, "C": 6, "Q": 4}
    expected = {f"{prefix}{i:02}" for prefix, n in counts.items() for i in range(1, n + 1)} | {"T05"}
    require(
        isinstance(roster, dict)
        and roster.keys() == expected
        and all(set(roles) <= expected for roles in TOPICS.values())
        and all(
            isinstance(v, dict)
            and set(v) == {"name", "question", "check"}
            and all(phrase(field, 1000) for field in v.values())
            for v in roster.values()
        ),
        "INVALID_ROSTER",
    )
    references = re.compile(r"(?<![A-Za-z0-9])[A-Z]{1,2}\d{2}(?![A-Za-z0-9])")
    for role, fields in roster.items():
        require(set(references.findall(" ".join(fields.values()))) <= expected, "UNDEFINED_ROLE", role)
    return roster


ROSTER = load_roster((ROOT / "roles.json").read_bytes())


def team(tags):
    result = {"O01"}
    for tag in tags:
        require(tag in TOPICS or tag in ROSTER, "UNSUPPORTED_CAPABILITY", "topics", "unsupported")
        result.update(TOPICS.get(tag, (tag,)))
    return {key: ROSTER[key] for key in sorted(result)}


def proposal_team(spec, outputs, *, mode, audience, requirements=()):
    """Expand a proposal from structured evidence only. Never drop requested capabilities."""
    requested = team([*spec["topics"], *requirements])
    base = team([*requested, *outputs, "recommendation", "Q04"])
    signals = {}

    def include(reason, *roles):
        signals[reason] = sorted(roles)

    comparison = spec.get("comparison")
    if spec.get("strategy_comparison") or (
        comparison
        and (
            comparison.get("selection_rule") == "lowest_eligible"
            or any(
                node.get("tax") or node["unit"].split("/")[0] in {"JPY", "EUR", "USD"}
                for node in (spec["nodes"][key] for key in spec["metrics"])
            )
        )
    ):
        include("option_comparison", "B04", "Q03")
    elif comparison:
        include("numeric_comparison", "Q03")
    if spec.get("roadmap"):
        include("delivery_dependencies", "I03")
    platforms = requested.keys() & {"F02", "F03", "F04", "F05", "F06"}
    if len(platforms) > 1:
        include("multiple_platforms", "F01", "F10")
    if platforms and ("I03" in requested or spec.get("roadmap")) and "D01" in requested:
        include("platform_data_transition", "D08")
    # Do not confuse the AD (administration) family with AI specialists.
    if any(re.fullmatch(r"A\d{2}", role) for role in requested):
        if "D01" in requested or "D05" in requested:
            include("ai_data_governance", "D03")
        if "B04" in requested or "F10" in requested:
            include("ai_unit_economics", "F10")
        if mode == "Strict" or "S02" in requested or "S06" in requested:
            include("ai_operational_risk", "A07", "S02")
        if audience == "customer" or spec.get("scope") == "customer":
            include("customer_ai", "A07", "B07", "S02")

    policy = {"policy": "proposal@1"}
    if "staffing" in spec:
        from .staffing import adapt, select, supplemental_signals, validate

        validate(spec["staffing"], spec.get("nodes"))
        if spec["staffing"].get("extended"):
            signals.update(supplemental_signals(
                requested, platforms, "I03" in requested or spec.get("roadmap")
            ))
        policy = select(spec["staffing"], signals, base, nodes=spec.get("nodes"))
        if spec["staffing"].get("adaptive"):
            adapt(policy, spec, mode, audience)
    roles = team([*base, *(role for group in signals.values() for role in group)])
    if "decision_guides" in spec:
        from .decision_briefs import selected_guides

        require(selected_guides(spec).keys() <= roles.keys(), "UNASSIGNED_DECISION_GUIDE")
    for role in policy.get("deferred", []):
        del roles[role]
    advisers = [role for role in roles if not role.startswith(("O", "C", "AD", "Q"))]
    complex_case = len(advisers) > 3 or len(signals) > 1 or bool(
        signals.keys() & {"multiple_platforms", "customer_ai", "ai_operational_risk"}
    )
    return roles, {
        **policy,
        "complexity": "complex" if complex_case else "standard" if signals or len(advisers) > 1 else "basic",
        "signals": signals,
        "added": sorted(roles.keys() - base.keys()),
    }


def unit(text):
    require(re.fullmatch(r"[\w]+(?:[*/][\w]+)*", text), "UNIT_MISMATCH")
    dims = Counter()
    for sign, name in re.findall(r"([*/]?)([\w]+)", text):
        if name not in RATIO_UNITS:
            dims[name] += -1 if sign == "/" else 1
    return dims


def numeric(value, key):
    if value is None:
        return None
    require(
        isinstance(value, str)
        and re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", value)
        and len(value.replace(".", "").lstrip("-0")) <= 15
        and len(value) <= 32,
        "INVALID_REQUEST",
        key,
    )
    return Fraction(value)


def ranking_basis(ranking):
    """Bind comparative prose to price tiers and eligibility, not to fixed amounts."""
    return {k: ranking[k] for k in ("order", "eligible")}


def cost_ranking(group, values, selected, target, reviewed):
    """Rank comparable offers by exact cost, independently of the budget test."""
    keys = [item["ref"] for item in group["options"]]
    eligible = [
        key for key in keys
        if values[key] is not None and values[target] is not None and values[key] <= values[target]
    ]
    complete = values[target] is not None and all(values[k] is not None for k in keys)
    order = []
    if complete:
        ordered = sorted(keys, key=values.get)
        order = [list(tier) for _, tier in groupby(ordered, key=values.get)]
    lowest = order[0] if order and eligible else []
    if not complete:
        status = "unknown"
    elif not lowest:
        status = "none"
    elif len(lowest) > 1:
        status = "tie"
    elif selected not in lowest:
        status = "reselect"
    elif group.get("review_required") or (
        reviewed is not None and reviewed != {"order": order, "eligible": eligible}
    ):
        status = "review"
    else:
        status = "current"
    return {"rule": "lowest_eligible", "order": order, "eligible": eligible, "lowest": lowest, "status": status}


def require_current_selection(report):
    ranking = report.get("ranking")
    if ranking:
        require(ranking["status"] == "current", "RANKING_REVIEW_REQUIRED", ranking["status"])


def compute(spec, revisions=None):
    """Use exact values for all decisions. Missing values propagate explicitly."""
    require(
        isinstance(spec, dict)
        and REQUIRED <= spec.keys() <= REQUIRED | {
            "checks", "scope", "comparison", "profile", "roadmap", "strategy_comparison", "staffing",
            "decision_guides",
        }
    )
    if "decision_guides" in spec:
        from .decision_briefs import selected_guides

        selected_guides(spec)
    require(spec.get("profile", "executive") in ("executive", "technical"), "UNKNOWN_PROFILE")
    require(all(phrase(spec[k], 36 if k in ("title", "question", "owner") else 100) for k in TEXT))
    require(spec.get("scope", "internal") in ("internal", "customer"))
    flow, nodes, metrics = spec["flow"], spec["nodes"], spec["metrics"]
    require(isinstance(flow, list) and 2 <= len(flow) <= 6 and all(phrase(v, 24) for v in flow))
    require(isinstance(spec["topics"], list) and len(spec["topics"]) <= 83)
    team(spec["topics"])
    if "staffing" in spec:
        from .staffing import validate

        validate(spec["staffing"], nodes)
    require(isinstance(nodes, dict) and 1 <= len(nodes) <= 300, path="nodes")
    if "roadmap" in spec:
        steps = spec["roadmap"]
        require(isinstance(steps, list) and 1 <= len(steps) <= 24, "INVALID_ROADMAP")
        seen = set()
        for step in steps:
            require(
                isinstance(step, dict)
                and set(step) == {"id", "name", "period", "after", "basis"}
                and re.fullmatch(r"M[0-9]{2}", step["id"])
                and step["id"] not in seen
                and phrase(step["name"], 32)
                and phrase(step["period"], 24)
                and isinstance(step["after"], list)
                and len(step["after"]) <= 3
                and len(set(step["after"])) == len(step["after"])
                and set(step["after"]) <= seen
                and step["basis"] in nodes,
                "INVALID_ROADMAP",
            )
            seen.add(step["id"])
    require(
        isinstance(metrics, list)
        and 1 <= len(metrics) <= 3
        and len(set(metrics)) == len(metrics)
        and all(k in nodes and not k.startswith("CR-") for k in metrics),
        path="metrics",
    )
    revisions = revisions or {}
    refs = {k: f"{k}@{revisions.get(k, 1)}" for k in nodes}
    records = {}
    for k, n in nodes.items():
        require(re.fullmatch(r"(F|AS|CALC|E|CR)-[0-9]{3,6}", k) and isinstance(n, dict), path="nodes")
        require(phrase(n.get("label"), 28) and phrase(n.get("unit"), 24), path=k)
        require(
            n.get("scope", "internal") in ("internal", "customer")
            and n.get("tax") in (None, "including", "excluding"),
            path=k,
        )
        common = {"label", "unit", "tax", "scope"}
        if k.startswith(("F-", "AS-")):
            require(
                n.keys() <= common | {"value", "source"} and "value" in n and phrase(n.get("source"), 140),
                path=k,
            )
            records[k] = Record(refs[k], value=numeric(n["value"], k), source=n["source"])
        else:
            parents = n.get("inputs")
            require(
                n.keys() <= common | {"op", "inputs"}
                and isinstance(parents, list)
                and all(p in nodes for p in parents),
                "INVALID_REFERENCE",
                k,
            )
            op = n["op"]
            allowed = BINARY["CR"] if k.startswith("CR-") else {*BINARY["CALC"], "copy", "ceil"}
            require(op in allowed and len(parents) == (1 if op in ("copy", "ceil") else 2), path=k)
            records[k] = Record(refs[k], tuple(refs[p] for p in parents), op=op)
    try:
        sequence = order(records)
    except CycleError as error:
        raise Problem("CYCLE", " -> ".join(error.args[1])) from None
    values, rows, criteria = {}, {}, {}
    for k in sequence:
        node, record = nodes[k], records[k]
        op = record.op
        parents = node.get("inputs", [])
        scope = node.get("scope", spec.get("scope", "internal"))
        tax = node.get("tax")
        dim = unit(node["unit"])
        value = record.value
        if op:
            args = [values[p] for p in parents]
            require(all(not p.startswith("CR-") for p in parents), "INVALID_REFERENCE", k)
            if any(rows[p]["scope"] == "internal" for p in parents):
                scope = "internal"
            taxes = {rows[p]["tax"] for p in parents} | {tax}
            taxes.discard(None)
            require(len(taxes) <= 1, "TAX_MISMATCH", k)
            tax = next(iter(taxes), None)
            left = unit(nodes[parents[0]]["unit"])
            if len(parents) == 2:
                right = unit(nodes[parents[1]]["unit"])
                if op in ("multiply", "divide"):
                    for name, count in right.items():
                        left[name] += count if op == "multiply" else -count
                else:
                    require(left == right, "UNIT_MISMATCH", k)
                    require(rows[parents[0]]["tax"] == rows[parents[1]]["tax"], "TAX_MISMATCH", k)
            require(
                node["unit"] in VERDICT_UNITS if record.kind == "CR" else left == dim,
                "UNIT_MISMATCH",
                k,
            )
            if None in args or (op == "divide" and not args[1]):
                value = None
            elif op == "copy":
                value = args[0]
            elif op == "ceil":
                value = Fraction(math.ceil(args[0]))
            else:
                value = BINARY["CR" if record.kind == "CR" else "CALC"][op](*args)
        if record.kind == "CR":
            criteria[k] = "unknown" if value is None else ("pass" if value else "fail")
        if type(value) is Fraction:
            require(abs(value) < 10**15 and value.denominator.bit_length() < 1024, "NUMBER_RANGE", k)
        values[k] = value
        rows[k] = {
            **node,
            "ref": refs[k],
            "basis_refs": list(record.inputs),
            "tax": tax,
            "scope": scope,
            "type": {
                "F": "fact",
                "AS": "assumption",
                "CALC": "calculation",
                "E": "estimate",
                "CR": "criterion",
            }[record.kind],
            "exact": str(value) if type(value) is Fraction else value,
            "display": display(value, node["unit"]),
        }
    require(criteria, "INVALID_REQUEST", "criteria")
    if "sensitivity" in spec.get("staffing", {}):
        from .staffing import sensitivity_alerts

        sensitivity_alerts(spec["staffing"]["sensitivity"], rows)
    verdict = "unknown" if None in values.values() else "fail" if "fail" in criteria.values() else "pass"
    questions = [
        {"ref": refs[k], "owner": spec["owner"], "question": f"Can you verify {nodes[k]['label']}?"}
        for k, v in values.items()
        if v is None and not records[k].op
    ]
    checks = spec.get("checks", {})
    require(isinstance(checks, dict) and all(k in criteria and type(v) is bool for k, v in checks.items()))
    findings = [k for k, v in checks.items() if values[k] != v]
    comparison = []
    sources = None
    ranking = None
    recommendation = spec.get(verdict, "Defer the decision until the evidence is verified.")
    if "comparison" in spec:
        group = spec["comparison"]
        fields = {"period", "selected", "options"}
        require(
            isinstance(group, dict)
            and fields <= group.keys() <= fields | {
                "sources", "selection_rule", "review_required", "reviewed_ranking"
            }
            and isinstance(group["options"], list)
            and all(isinstance(o, dict) and "ref" in o for o in group["options"])
            and "CR-001" in rows
            and phrase(group["period"], 60)
        )
        if "sources" in group:
            sources = group["sources"]
            require(
                isinstance(sources, dict)
                and sources.keys() == {"selection", "challenge"}
                and all(phrase(value, 140) for value in sources.values()),
                "INVALID_COMPARISON_SOURCES",
            )
        require([o["ref"] for o in group["options"]] == metrics and len(metrics) == 3)
        rule = rows["CR-001"]
        selected, target = rule["inputs"]
        require(selected == group["selected"] and selected in metrics and rule["op"] in ("le", "ge"))
        for i, option in enumerate(group["options"]):
            require(
                set(option) == {"ref", "benefit", "risk"}
                and all(phrase(option[k], 160) for k in ("benefit", "risk"))
            )
            key = option["ref"]
            require(all(rows[key][f] == rows[target][f] for f in ("unit", "tax")), "UNIT_MISMATCH", key)
            state = "unknown"
            if values[key] is not None and values[target] is not None:
                state = "pass" if BINARY["CR"][rule["op"]](values[key], values[target]) else "fail"
            comparison.append(dict(**option, verdict=state, selected=key == selected, baseline=i == 0))
        # The archived renewal pilot predates the structured rule. Recognize only
        # its explicit decision question, never infer a preference from a ceiling.
        legacy = (
            "selection_rule" not in group
            and spec["question"] == "Which eligible plan costs least?"
            and rule["op"] == "le"
            and [rows[k]["label"] for k in metrics] == ["Incumbent renewal", "Plan B", "Plan C"]
        )
        if "selection_rule" in group or legacy:
            require(
                group.get("selection_rule", "lowest_eligible") == "lowest_eligible"
                and rule["op"] == "le"
                and target not in metrics
                and type(group.get("review_required", False)) is bool,
                "INVALID_SELECTION_RULE",
            )
            reviewed = group.get("reviewed_ranking")
            # The original renewal brief named the incumbent, fallback and
            # cheapest bid in this order. Preserve the original comparison
            # when an archived JSON document is evaluated without its history.
            if legacy and reviewed is None:
                reviewed = {"order": [[k] for k in reversed(metrics)], "eligible": metrics[1:]}
            ranking = cost_ranking(group, values, selected, target, reviewed)
            status = ranking["status"]
            if status != "current":
                leaders = ", ".join(rows[k]["label"] for k in ranking["lowest"])
                recommendation = {
                    "unknown": "Hold the recommendation until all costs and the ceiling are verified.",
                    "none": "Hold the recommendation. No option meets the ceiling.",
                    "tie": f"Hold the recommendation. Lowest eligible cost tied between {leaders}.",
                    "reselect": f"Hold the prior recommendation. Lowest eligible option: {leaders}.",
                    "review": f"Review the updated comparison. Lowest eligible option: {leaders}.",
                }[status]
                findings.append("RANKING_REVIEW_REQUIRED")
                if verdict == "pass":
                    verdict = "unknown"
                for item in comparison:
                    item.update(selected=False, benefit="Pending review", risk="Pending review")
        else:
            require(not {"review_required", "reviewed_ranking"} & group.keys(), "INVALID_SELECTION_RULE")
    strategy_context = {}
    if "strategy_comparison" in spec:
        from .strategy import comparison_evidence

        strategy_context["strategy_comparison"] = comparison_evidence(spec, rows)
    return {
        "rows": rows,
        **strategy_context,
        **({"comparison": comparison} if comparison else {}),
        **({"comparison_sources": sources} if sources else {}),
        **({"ranking": ranking} if ranking else {}),
        "criteria": criteria,
        "verdict": verdict,
        "questions": questions,
        "findings": findings,
        "recommendation": recommendation,
    }


def display(value, name):
    if value is None:
        return "Unverified"
    if type(value) is bool:
        return LABELS["pass" if value else "fail"]
    if name in RATIO_UNITS:
        return f"{float(value):.2%}"
    text = f"{int(value):,}" if value.denominator == 1 else f"{float(value):,.2f}"
    # Pluralize only the displayed numerator. Formula dimensions and source
    # identifiers stay in their canonical form (e.g. order/day and JPY/order).
    first, separator, rest = name.partition("/")
    if first in {"order", "day", "month", "year"} and abs(value) != 1:
        first += "s"
    return f"{text} {first}{separator}{rest}"


def formula(node, cells):
    op = node["op"]
    args = [cells[p] for p in node["inputs"]]
    if op == "ceil":
        return f"=-INT(-{args[0]})"
    return "=" + SYMBOLS.get(op, "").join(args)
