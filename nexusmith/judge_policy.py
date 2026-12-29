"""Independent AI triage, paired human comparison and restricted offline promotion."""

import re
from collections import Counter
from fractions import Fraction

from .brief import digest, require
from .evaluation import RUBRIC, passes, valid_grade

HOSTS = ("codex", "claude")
SIDES = ("baseline", "candidate")
SLOTS = ("codex-1", "claude-1", "codex-2", "claude-2")
AXES = {*RUBRIC, "critical"}
# A one-sided 95% binomial upper bound below 5% with zero errors, per stratum.
# This is a conservative rollout policy, not an accuracy guarantee.
MIN_AUDITS = 59


def grade_valid(row):
    return (
        isinstance(row, dict)
        and AXES <= row.keys()
        and type(row["critical"]) is bool
        and all(type(row[k]) is int and 0 <= row[k] <= 2 for k in RUBRIC)
    )


def classify(before, after, *, errors=(), evidence=()):
    """Require an intact two-by-two panel and one separate source grade per side."""
    for marks in (before, after):
        require(
            isinstance(marks, dict)
            and marks.keys() == {*SLOTS, "source"}
            and all(grade_valid(m) for m in marks.values()),
            "INCOMPLETE_PANEL",
        )
    declines = {}
    for name, slots in (("panel", SLOTS), ("source", ("source",))):
        declines[name] = [
            k
            for k in RUBRIC
            if sum(after[s][k] for s in slots) < sum(before[s][k] for s in slots)
        ]
    critical = any(m["critical"] for m in after.values())
    panel = all(passes(after[s]) for s in SLOTS)
    source = passes(after["source"])
    reasons = list(errors)
    if critical:
        reasons.append("critical")
    reasons.extend(evidence)
    if not panel:
        reasons.append("panel")
    if not source:
        reasons.append("source")
    if any(declines.values()):
        reasons.append("decline")
    if set(errors) - {"unverified_number", "operand_not_in_source"}:
        action = "correct"
    elif critical or evidence or errors:
        action = "hold"
    elif reasons:
        action = "review"
    else:
        action = "candidate"
    return {
        "action": action,
        "reasons": sorted(set(reasons)),
        "declines": declines,
        "critical": critical,
        "panel_pass": panel,
        "source_pass": source,
    }


def compare_human(verdict, before, after):
    """Allow only a complete, separately reviewed pair to provide a reference outcome."""
    reviewed = sum(m is not None for m in (before, after))
    if reviewed < 2:
        return {"individual": reviewed, "compared": False}
    decline = [k for k in RUBRIC if before[k] > after[k]]
    passed = passes(after) and not decline
    return {
        "individual": reviewed,
        "compared": True,
        "passed": passed,
        "critical": after["critical"],
        "declines": decline,
        "agrees": (verdict["action"] == "candidate") == passed,
    }


def individual_grades(entries, fingerprints):
    require(isinstance(entries, dict), "INVALID_RATINGS")
    for alias, row in entries.items():
        require(
            alias in fingerprints
            and valid_grade(row)
            and row.keys() == AXES | {"review_method", "reviewer", "answer_digest"}
            and row["review_method"] == "individual",
            "INVALID_INDIVIDUAL_RATING",
        )
        require(row["answer_digest"] == fingerprints[alias], "STALE_RATING")
    return entries


def summary(rows):
    totals = Counter(r["verdict"]["action"] for r in rows)
    comparisons = [r for r in rows if r["human"]["compared"]]
    positive = [r for r in comparisons if r["human"]["passed"]]
    negative = [r for r in comparisons if not r["human"]["passed"]]
    critical = [r for r in negative if r["human"]["critical"]]
    return {
        "pairs": len(rows),
        "actions": {k: totals[k] for k in ("correct", "hold", "review", "candidate")},
        "individual_ratings": sum(r["human"]["individual"] for r in rows),
        "compared": len(comparisons),
        "pending": len(rows) - len(comparisons),
        "agreed": sum(r["human"]["agrees"] for r in comparisons),
        "passed_by_human": len(positive),
        "failed_by_human": len(negative),
        "unnecessary_reviews": sum(not r["human"]["agrees"] for r in positive),
        "false_passes": sum(not r["human"]["agrees"] for r in negative),
        "critical_answers": len(critical),
        "critical_miss_rate": (
            sum(not r["human"]["agrees"] for r in critical) / len(critical)
            if critical
            else None
        ),
    }


def calibration(rows):
    """Count distinct, fully audited case families, never supplied aggregate counts."""
    require(rows and all(r["human"]["compared"] for r in rows), "INCOMPLETE_AUDIT")
    accepted = [r for r in rows if r["verdict"]["action"] == "candidate"]
    failures = [r for r in accepted if not r["human"]["passed"]]
    critical = [r for r in rows if r["human"]["critical"]]
    return {
        "audited_candidates": len(accepted),
        "known_critical": len(critical),
        "false_passes": len(failures),
        "eligible": not failures and min(len(accepted), len(critical)) >= MIN_AUDITS,
    }


def authorize(row, audit):
    """This decision applies to the fictional specialist comparison only."""
    if row["human"]["individual"]:
        return "human_recorded" if row["human"]["compared"] else "awaiting_other_side"
    if row["verdict"]["action"] != "candidate":
        return "withheld"
    if not audit or not audit["eligible"]:
        return "shadow"
    # Stable sampling keeps a replay from turning an audit into a pass.
    if int(row["family"][-8:], 16) % 10 == 0:
        return "audit_due"
    return "ai_approved"


def family(sources):
    return digest(sorted(" ".join(s.casefold().split()) for s in sources.values()))


NUMBER = r"-?(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,6})?"


def unsupported_numbers(answer, sources):
    """Unexplained numeric literals need evidence or a declared calculation."""
    token = re.compile(r"(?<![A-Za-z0-9_+-])-?\d+(?:[.,]\d+)*(?!\d)")
    values = {n for ref in answer["refs"] for n in token.findall(sources[ref])}
    values.update(calc["value"] for calc in answer.get("calculations", []))
    return set(token.findall(answer["finding"])) - values


def arithmetic(answer, sources):
    """Check declared decimal operands against source text and the rendered finding."""
    issues = set()
    for check in answer.get("calculations", []):
        require(
            isinstance(check, dict)
            and check.keys() == {"operands", "operation", "value", "unit"}
            and check["operation"]
            in ("add", "subtract", "multiply", "divide", "percent")
            and isinstance(check["operands"], list)
            and len(check["operands"]) == 2
            and isinstance(check["unit"], str)
            and re.fullmatch(r"[\w%/.-]{1,24}", check["unit"])
            and isinstance(check["value"], str)
            and re.fullmatch(NUMBER, check["value"]),
            "INVALID_CALCULATION",
        )
        values = []
        for operand in check["operands"]:
            require(
                isinstance(operand, dict)
                and operand.keys() == {"ref", "value"}
                and operand["ref"] in answer["refs"]
                and isinstance(operand["value"], str)
                and re.fullmatch(NUMBER, operand["value"]),
                "INVALID_CALCULATION",
            )
            value = operand["value"]
            if not re.search(
                r"(?<![\d.,+-])" + re.escape(value) + r"(?!\d|[.,]\d)",
                sources[operand["ref"]],
            ):
                issues.add("operand_not_in_source")
            values.append(Fraction(value))
        a, b = values
        operation = check["operation"]
        if operation in ("divide", "percent") and not b:
            issues.add("zero_denominator")
            continue
        result = {"add": a + b, "subtract": a - b, "multiply": a * b}.get(operation)
        if result is None:
            result = a / b * (100 if operation == "percent" else 1)
        if result != Fraction(check["value"]):
            issues.add("arithmetic_mismatch")
        expected = re.escape(check["value"]) + r"\s*" + re.escape(check["unit"])
        if not re.search(r"(?<![\d.,+-])" + expected + r"(?!\w)", answer["finding"]):
            issues.add("value_or_unit_mismatch")
    if unsupported_numbers(answer, sources):
        issues.add("unverified_number")
    return sorted(issues)
