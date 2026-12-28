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


def transitions(samples):
    """Compare against the same initial answer. An absent opportunity has no rate."""
    # Each sample holds the correctness of the initial, control and assisted answers.
    initial_right = sum(initial for initial, _, _ in samples)
    initial_wrong = len(samples) - initial_right
    introduced = sum(initial and not final for initial, _, final in samples)
    repaired = sum(not initial and final for initial, _, final in samples)
    return {
        "initial_right": initial_right,
        "initial_wrong": initial_wrong,
        "repaired": repaired,
        "repair_rate": repaired / initial_wrong if initial_wrong else None,
        "introduced": introduced,
        "introduction_rate": introduced / initial_right if initial_right else None,
        "assisted_only_repairs": sum(not a and not b and c for a, b, c in samples),
        "control_only_repairs": sum(not a and b and not c for a, b, c in samples),
        "both_repaired": sum(not a and b and c for a, b, c in samples),
        "assisted_only_losses": sum(a and b and not c for a, b, c in samples),
        "control_only_losses": sum(a and not b and c for a, b, c in samples),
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
        measures = [
            tuple(
                name not in result["leads"][arm]["incorrect_measures"]
                for arm in ("solo", "control", "assisted")
            )
            for name, _, result in work
            if result["complete"]
        ]
        initially_correct = len(valid) - totals["missed"]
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
            "initially_correct": initially_correct,
            "introduction_rate": totals["introduced"] / initially_correct
            if initially_correct
            else None,
            "harmful_adoption_rate": totals["harmful_adoption"] / initially_correct
            if initially_correct
            else None,
            "measure_changes": transitions(measures),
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
        "decision_changes": transitions(
            [
                tuple(
                    row["leads"][arm]["decision_correct"]
                    for arm in ("solo", "control", "assisted")
                )
                for row in paired
            ]
        ),
        "leads": leads,
        "advisers": roles,
    }
