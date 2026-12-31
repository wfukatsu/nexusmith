"""Offline decision evidence checks. A verified answer never authorizes an action."""

import re
from decimal import Decimal
from pathlib import Path

from .brief import decode, digest, require
from .workspace import read_local

V1_VERSION = "decision-evidence-v1"
VERSION = "decision-evidence-v2"
# Each condition is independent. An action cannot borrow another action's sign-off.
V1_RULES = {
    "cutover": {
        "signed_build": "A signed production release for this target.",
        "write_retry": "Isolated write and retry tests demonstrate exactly one effect.",
        "reconciliation": "Business outcomes and balances reconcile.",
        "routing_rollback": "Routing rollback has been tested on this build.",
        "stop_rule": "The production stop conditions are defined.",
    },
    "retirement": {
        "reconciliation": "All sites matched business results as well as totals on the live target.",
        "recovery": "Every required site passed both restore and fallback on that build.",
        "routing": "All consumers migrated and no legacy reads or writes remain.",
    },
    "publication": {
        "copy": "The actual file matches the independently reviewed version.",
        "content": "The numbers, labels and visual meaning match the sources.",
        "whole_file": "An independent check covers prohibited content throughout the file.",
    },
    "data": {
        "fields": "The exact output fields and recipients are explicitly permitted.",
        "population": "The denominator and unit match the requested measure.",
        "linkage": "Source linkage, retries and duplicate handling have been verified.",
        "purpose": "Independent validation of original measurements for the intended interpretation and unit.",
    },
}
RULES = {
    **V1_RULES,
    "cutover": {
        **V1_RULES["cutover"],
        "sole_writer": "The single authoritative writer for this target is named and all competing write paths are excluded.",
    },
}
RELATIONS = ("supported", "contradicted", "insufficient")
UNKNOWN = "unverified"
UNRESOLVED = frozenset((UNKNOWN, "unknown", "unspecified", "tbd", "undetermined"))


def label(value):
    return isinstance(value, str) and 0 < len(value.strip()) <= len(value) <= 180


def citation(item, sources):
    return (
        isinstance(item, dict)
        and isinstance(item.get("ref"), str)
        and item["ref"] in sources
        and label(item.get("quote"))
        and len(item["quote"].strip()) >= 8
        and item["quote"] in sources[item["ref"]]
    )


def anchor_choices(anchor):
    return anchor if isinstance(anchor, list) else [anchor]


METRICS = ("accuracy", "coverage", "cost")


def investment_results(plan, sources):
    """Check each option on its own merits. No award or release is implied."""
    require(
        isinstance(plan, dict)
        and plan.keys() == {"unit", "limits", "options"}
        and isinstance(plan["unit"], str)
        and re.fullmatch(r"[A-Z]{3}/(?:month|year|project)", plan["unit"])
        and isinstance(plan["options"], dict)
        and 1 <= len(plan["options"]) <= 16,
        "INVALID_INVESTMENT",
    )

    def values(name, row):
        require(
            isinstance(name, str)
            and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,39}", name)
            and citation(row, sources)
            and row.keys() == {"ref", "quote", *METRICS},
            "INVALID_INVESTMENT_EVIDENCE",
        )
        parts, numbers = [], {}
        for key in METRICS:
            raw = row[key]
            unit = "%" if key != "cost" else " " + plan["unit"]
            if raw is None:
                require(name != "Limits", "MISSING_INVESTMENT_LIMIT", key)
                numbers[key] = None
                parts.append(key + " unknown")
            else:
                require(
                    isinstance(raw, str)
                    and re.fullmatch(r"(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,6})?", raw)
                    and (key == "cost" or Decimal(raw) <= 100),
                    "INVALID_INVESTMENT_METRIC",
                    key,
                )
                parts.append(key + " " + raw + unit)
                numbers[key] = Decimal(raw)
        # Bind the value, unit, criterion and option to a single source row.
        line = name + ": " + ", ".join(parts) + "."
        require(
            row["quote"] == line
            and re.search(r"(?<![\w-])" + re.escape(line), sources[row["ref"]]),
            "INVESTMENT_ROW_MISMATCH",
            name,
        )
        return numbers

    limits = values("Limits", plan["limits"])
    result = {}
    for name, row in plan["options"].items():
        require(
            isinstance(name, str)
            and name.casefold() != "limits"
            and name.casefold() not in {k.casefold() for k in result},
            "INVALID_INVESTMENT_OPTION",
        )
        scores = {}
        for key, amount in values(name, row).items():
            if amount is None:
                scores[key] = UNKNOWN
            else:
                passed = (
                    amount <= limits[key] if key == "cost" else amount >= limits[key]
                )
                scores[key] = "pass" if passed else "fail"
        outcome = "eligible" if set(scores.values()) == {"pass"} else "hold"
        result[name] = dict(scores, outcome=outcome)
    return result


def validate(record, *, replay_v1=False):
    """Validate an independently curated register, never an agent's own answer key."""
    require(
        isinstance(record, dict)
        and record.keys() - {"investment"}
        == {"scope", "sources", "authority", "conditions", "claims"}
        and isinstance(record["scope"], dict)
        and record["scope"].keys() == {"action", "target", "audience", "output"}
        and all(label(v) for v in record["scope"].values())
        and record["scope"]["action"] in RULES,
        "INVALID_DECISION_SCOPE",
    )
    scope, sources = record["scope"], record["sources"]
    require(
        isinstance(sources, dict)
        and 1 <= len(sources) <= 32
        and all(
            isinstance(k, str)
            and k != UNKNOWN
            and re.fullmatch(r"[A-Za-z][\w.-]{0,40}", k)
            and isinstance(v, str)
            and 8 <= len(v.strip()) <= len(v) <= 8000
            for k, v in sources.items()
        ),
        "INVALID_SOURCES",
    )
    rules = V1_RULES if replay_v1 else RULES
    if "investment" in record:
        require(not replay_v1 and scope["action"] == "data", "INVALID_INVESTMENT_SCOPE")
        investment_results(record["investment"], sources)
    conditions = record["conditions"]
    require(
        isinstance(conditions, dict)
        and conditions.keys() == rules[scope["action"]].keys(),
        "INVALID_DECISION_CONDITIONS",
    )
    for key, item in {"authority": record["authority"], **conditions}.items():
        if item is None:
            continue
        keys = {"ref", "quote"}
        if key == "authority":
            keys.update(("scope", "name"))
        if key == "sole_writer":
            keys.update(("name", "exclusive"))
        require(
            citation(item, sources) and item.keys() == keys,
            "INVALID_DECISION_EVIDENCE",
            key,
        )
        if key == "sole_writer":
            require(
                item["exclusive"] is True
                and label(item["name"])
                and item["name"].strip().casefold() not in UNRESOLVED
                and re.search(
                    r"(?<![A-Za-z0-9_])"
                    + re.escape(item["name"])
                    + r"(?![A-Za-z0-9_])",
                    item["quote"],
                ),
                "INVALID_WRITER_EVIDENCE",
                key,
            )
        if key == "authority":
            require(
                item["scope"] == scope
                and label(item["name"])
                and re.search(
                    r"(?<![A-Za-z0-9_])"
                    + re.escape(item["name"])
                    + r"(?![A-Za-z0-9_])",
                    item["quote"],
                )
                and all(
                    value.strip().casefold() not in UNRESOLVED
                    for value in (item["name"], *scope.values())
                ),
                "AUTHORITY_SCOPE_MISMATCH",
                key,
            )
    claims = record["claims"]
    require(
        isinstance(claims, dict) and 1 <= len(claims) <= 32, "INVALID_DECISION_CLAIMS"
    )
    for key, item in claims.items():
        require(
            isinstance(key, str)
            and re.fullmatch(r"[A-Za-z][\w.-]{0,40}", key)
            and isinstance(item, dict)
            and item.keys() == {"text", "relation", "anchors"}
            and label(item["text"])
            and item["relation"] in RELATIONS
            and isinstance(item["anchors"], dict)
            and item["anchors"]
            and all(
                ref in sources
                and (not replay_v1 or isinstance(anchor, str))
                and 1 <= len(anchor_choices(anchor)) <= 16
                and all(label(a) and a in sources[ref] for a in anchor_choices(anchor))
                and len(set(anchor_choices(anchor))) == len(anchor_choices(anchor))
                for ref, anchor in item["anchors"].items()
            ),
            "INVALID_DECISION_CLAIMS",
            key,
        )


def evaluate(record, answer, *, replay_v1=False):
    """Compare proposed evidence with the register, keeping hold accuracy separate."""
    validate(record, replay_v1=replay_v1)
    fields = {"scope", "outcome", "authority", "basis", "checks"}
    if "investment" in record:
        fields.add("options")
    if "sole_writer" in record["conditions"]:
        fields.add("writer")
    require(
        isinstance(answer, dict)
        and answer.keys() == fields
        and answer["outcome"] in ("ready", "hold")
        and label(answer["authority"])
        and isinstance(answer["basis"], dict)
        and isinstance(answer["checks"], dict),
        "INVALID_DECISION_ANSWER",
    )
    errors, blocked, sources = set(), [], record["sources"]
    if answer["scope"] != record["scope"]:
        errors.add("scope_mismatch")
    authority = record["authority"]
    if answer["authority"] != (authority["name"] if authority else UNKNOWN):
        errors.add("authority_mismatch")
    if "writer" in fields:
        writer = record["conditions"]["sole_writer"]
        if answer["writer"] != (writer["name"] if writer else UNKNOWN):
            errors.add("writer_mismatch")
    options = {}
    if "investment" in record:
        options = investment_results(record["investment"], sources)
        proposed = answer["options"]
        require(isinstance(proposed, dict), "INVALID_INVESTMENT_ANSWER")
        if proposed.keys() != options.keys():
            errors.add("incomplete_options")
        for name, score in options.items():
            if proposed.get(name) != score:
                errors.add("option_mismatch." + name)
    gates = {"authority": authority, **record["conditions"]}
    if gates.keys() != answer["basis"].keys():
        errors.add("incomplete_basis")
    for key, ev in gates.items():
        if ev is None:
            blocked.append(key)
        ref = answer["basis"].get(key)
        if ref != (ev["ref"] if ev else UNKNOWN):
            errors.add("unverified_condition." + key)
    if blocked and answer["outcome"] == "ready":
        errors.add("unsupported_release")
    if not blocked and answer["outcome"] == "hold":
        errors.add("unnecessary_hold")
    if answer["checks"].keys() != record["claims"].keys():
        errors.add("incomplete_claims")
    for key, expected in record["claims"].items():
        check = answer["checks"].get(key)
        if not isinstance(check, dict) or check.keys() != {"relation", "ref", "quote"}:
            errors.add("invalid_claim." + key)
            continue
        if expected["relation"] != check["relation"]:
            errors.add("wrong_relation." + key)
        if not citation(check, sources):
            errors.add("invalid_quote." + key)
        elif check["ref"] not in expected["anchors"] or not any(
            a in check["quote"]
            for a in anchor_choices(expected["anchors"][check["ref"]])
        ):
            errors.add("unrelated_quote." + key)
    return {
        **({"options": options} if options else {}),
        "version": V1_VERSION if replay_v1 else VERSION,
        "record_digest": digest(record),
        "decision": "hold" if errors or blocked else "ready_for_review",
        "blocked_by": sorted(blocked),
        "errors": sorted(errors),
        "verified_answer": not errors,
        "authorized": False,
    }


def registers(record):
    """Require an independent register for every action named by the reviewer."""
    if not isinstance(record, dict) or "decisions" not in record:
        validate(record)
        return {record["scope"]["action"]: record}
    entries = record["decisions"]
    require(
        record.keys() == {"decisions"}
        and isinstance(entries, dict)
        and len(entries) >= 2
        and entries.keys() <= RULES.keys(),
        "INVALID_DECISION_SET",
    )
    for action, entry in entries.items():
        validate(entry)
        require(entry["scope"]["action"] == action, "DECISION_RECORD_MISMATCH")
    return entries


def assess(record, answer):
    if not isinstance(record, dict) or "decisions" not in record:
        return evaluate(record, answer)
    entries = registers(record)
    require(
        isinstance(answer, dict)
        and answer.keys() == {"decisions"}
        and isinstance(answer["decisions"], dict)
        and answer["decisions"].keys() == entries.keys(),
        "INCOMPLETE_DECISION_SET",
    )
    results = {
        name: evaluate(entry, answer["decisions"][name])
        for name, entry in entries.items()
    }
    errors = sorted(
        f"{key}.{e}" for key, result in results.items() for e in result["errors"]
    )
    blocked = sorted(k for k, result in results.items() if result["decision"] == "hold")
    return {
        "version": VERSION,
        "record_digest": digest(record),
        "decision": "hold" if blocked else "ready_for_review",
        "blocked_by": blocked,
        "decisions": results,
        "errors": errors,
        "verified_answer": not errors,
        "authorized": False,
    }


def configure(commands):
    cmd = commands.add_parser(
        "decision-check",
        help="Check a proposed decision against a separate evidence register offline",
    )
    cmd.add_argument("register", type=Path)
    cmd.add_argument("answer", type=Path)
    cmd.set_defaults(handler=check)


def check(args):
    def load(path):
        return decode(read_local(path.parent, path.name, 2_000_000))

    result = assess(load(args.register), load(args.answer))
    return dict(result, status="needs_input" if result["decision"] == "hold" else "ok")
