"""Aggregate only comparable decision pairs. Keep failed work in operational totals."""

from tests.cross_domain_study import token_count

FLAGS = (
    "missed",
    "detected",
    "cited",
    "adopted",
    "invalid_attribution",
    "corrected",
    "also_corrected_without_advice",
    "corrected_only_with_advice",
    "introduced",
    "harmful_adoption",
)


def burden(rows):
    tokens = [token_count(r) for r in rows]
    return {
        "attempts": len(rows),
        "errors": sum("error" in r for r in rows),
        "missing_usage": tokens.count(None),
        "tokens": sum(tokens) if rows and None not in tokens else None,
        "worker_ms": sum(r["duration_ms"] for r in rows),
        "invoice_yen": None,
    }


def summarize(groups):
    """Each item contains the local case definition, attempts and re-scored comparisons."""
    attempts = [r for _, rows, _ in groups for r in rows.values()]
    paired = [result for _, _, result in groups if result["complete"]]
    roles = {}
    for role in sorted({r for case, _, _ in groups for r in case["roles"].values()}):
        work = [
            (name, rows, result)
            for case, rows, result in groups
            for name, owner in case["roles"].items()
            if role == owner
        ]
        reviews = [r["roles"][role] for _, _, r in work if role in r["roles"]]
        valid = [r for r in reviews if r["paired"]]
        totals = {key: sum(r[key] for r in valid) for key in FLAGS}
        roles[role] = {
            **burden([rows[name] for name, rows, _ in work if name in rows]),
            "planned": len(work),
            "scored": sum(r["exact"] is not None for r in reviews),
            "exact": sum(r["exact"] is True for r in reviews),
            "paired": len(valid),
            **totals,
            "detection_rate": totals["detected"] / totals["missed"]
            if totals["missed"]
            else None,
            "correction_rate": totals["corrected"] / totals["detected"]
            if totals["detected"]
            else None,
        }
    leads = {}
    for arm in ("solo", "control", "assisted"):
        scores = [r["leads"][arm] for r in paired]
        if arm == "assisted":
            invalid_notes = sum(r["invalid_attribution"] for r in roles.values())
        else:
            invalid_notes = sum(
                rows[arm]["answer"][name]["adopted"] != "none"
                for case, rows, result in groups
                if result["complete"]
                for name in case["roles"]
            )
        leads[arm] = {
            **burden([rows[arm] for _, rows, _ in groups if arm in rows]),
            "correct_decisions": sum(r["decision_correct"] for r in scores),
            "false_adoptions": sum(r["false_adoption"] for r in scores),
            "missed_gates": sum(len(r["missed_gates"]) for r in scores),
            "incorrect_measures": sum(len(r["incorrect_measures"]) for r in scores),
            "invalid_attributions": invalid_notes,
            "decisions_fixed": sum(
                not r["leads"]["solo"]["decision_correct"]
                and r["leads"][arm]["decision_correct"]
                for r in paired
            ),
            "decisions_lost": sum(
                r["leads"]["solo"]["decision_correct"]
                and not r["leads"][arm]["decision_correct"]
                for r in paired
            ),
        }
    return {
        **burden(attempts),
        "planned_groups": len(groups),
        "paired_groups": len(paired),
        "leads": leads,
        "advisers": roles,
    }
