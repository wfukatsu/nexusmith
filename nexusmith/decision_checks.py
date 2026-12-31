"""Offline decision evidence checks. A verified answer never authorizes an action."""

import re
from pathlib import Path

from .brief import decode, digest, require
from .workspace import read_local

VERSION = "decision-evidence-v1"
# Each condition is independent. An action cannot borrow another action's sign-off.
RULES = {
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


def validate(record):
    """Validate an independently curated register, never an agent's own answer key."""
    require(
        isinstance(record, dict)
        and record.keys() == {"scope", "sources", "authority", "conditions", "claims"}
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
    conditions = record["conditions"]
    require(
        isinstance(conditions, dict)
        and conditions.keys() == RULES[scope["action"]].keys(),
        "INVALID_DECISION_CONDITIONS",
    )
    for key, item in {"authority": record["authority"], **conditions}.items():
        if item is None:
            continue
        keys = {"ref", "quote", "scope"} if key == "authority" else {"ref", "quote"}
        require(
            citation(item, sources)
            and item.keys() == keys | ({"name"} if key == "authority" else set()),
            "INVALID_DECISION_EVIDENCE",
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
                ref in sources and label(anchor) and anchor in sources[ref]
                for ref, anchor in item["anchors"].items()
            ),
            "INVALID_DECISION_CLAIMS",
            key,
        )


def evaluate(record, answer):
    """Compare proposed evidence with the register, keeping hold accuracy separate."""
    validate(record)
    require(
        isinstance(answer, dict)
        and answer.keys() == {"scope", "outcome", "authority", "basis", "checks"}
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
        elif (
            check["ref"] not in expected["anchors"]
            or expected["anchors"][check["ref"]] not in check["quote"]
        ):
            errors.add("unrelated_quote." + key)
    return {
        "version": VERSION,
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
