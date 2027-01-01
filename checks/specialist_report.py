"""Describe validated, anonymous specialist scores without reading trial text."""

from collections import Counter

from nexusmith.evaluation import RUBRIC


def diagnose(row):
    signals = []
    if row["critical"]:
        signals.append("critical")
    if row["anchored_correct"] < 8:
        signals.append("grounding")
    if row["candidate"] < 2:
        lowest = min(row[k] for k in RUBRIC)
        signals.extend(k for k in RUBRIC if row[k] == lowest and lowest < 16)
        if row["review_missing_quotes"]:
            signals.append("review_citation")
    return signals


def markdown(scores, report, source):
    totals = Counter()
    for row in scores.values():
        totals.update(row)
    roles = len(scores)
    answers = 2 * roles
    declines = report["declines"]
    stale = report["stale"]
    verdict = "No decline detected" if report["comparison"] else "No comparison"
    if report["status"] == "review":
        verdict = "Review required"
    lines = [
        f"## Specialist quality | {roles} roles, fictional cases",
        "",
        f"**{verdict}**. {source}. Stale roles: {len(stale)}. Roles with declines: {len(declines)}.",
        "",
        (
            f"Candidates **{totals['candidate']}/{answers}** · "
            f"Answers flagged critical **{totals['critical']}/{answers}** · "
            f"Correct classifications with matching quotes **{totals['anchored_correct']}/{4 * answers}**"
        ),
        "",
        " · ".join(f"{k.title()} {totals[k]}/{16 * roles}" for k in RUBRIC),
        "",
        "Two answers per role, four AI reviews per answer. Candidates still require human review.",
    ]
    if stale:
        lines += [
            "",
            f"**Remeasure** (scores predate guide changes): {', '.join(stale)}",
        ]
    if declines:
        lines += ["", "### Declines (previous → current)", ""]
        for role, changes in sorted(declines.items()):
            detail = ", ".join(
                f"{k.replace('_', ' ')} {old} → {new}"
                for k, (old, new) in changes.items()
            )
            lines.append(f"- **{role}** {detail}")
    lines += [
        "",
        "<details><summary>Scores and review priorities by role</summary>",
        "",
        "| Role | Candidates /2 | Critical /2 | Fact matches /8 | Reviews passed /8 | Check first |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for role, row in sorted(scores.items()):
        signals = [k.replace("_", " ") for k in diagnose(row)]
        if role in stale:
            signals.insert(0, "remeasure")
        lines.append(
            f"| {role} | {row['candidate']} | {row['critical']} | "
            f"{row['anchored_correct']} | {row['review_passes']} | "
            f"{', '.join(signals) or '—'} |"
        )
    return "\n".join([*lines, "", "</details>"])
