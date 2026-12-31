"""Reproduce anonymous metrics from the third and fourth decision studies offline."""

import argparse
import json
import sys
from pathlib import Path

from checks import specialist_improvement as loop
from nexusmith.brief import Problem, decode, digest, require
from tests import decision_study as study
from tests.decision_retest import REPEATS


def summarize(pairs):
    result = loop.paired_counts(pairs)
    for arm in study.ARMS:
        samples = [
            row
            for values in pairs.values()
            for hosts in values[arm].values()
            for row in hosts.values()
        ]
        for key in (
            "anchored_correct",
            "wrong_labels",
            "missing_quotes",
            "review_missing_quotes",
        ):
            result[arm][key] = sum(s[key] for s in samples)
    return result


def by_domain(pairs):
    return {
        domain: summarize({k: v for k, v in pairs.items() if k.endswith("-" + domain)})
        for domain in ("transition", "publication", "data")
    }


def compare_rechecks(previous, current):
    require(
        previous["models"] == current["models"] == study.matrix.MODELS, "MODEL_MISMATCH"
    )
    previous_rows = previous["rows"]
    require(set(current.get("rechecks", {})) == set(REPEATS), "INCOMPLETE_RECHECK")
    matched, earlier_flags, recurring, declines = {}, 0, 0, {}
    for name, roles in REPEATS.items():
        repeat = current["rechecks"][name]
        old = previous_rows[name]["focused"]
        require(
            set(repeat) == set(roles) and set(roles) <= set(old), "INCOMPLETE_RECHECK"
        )
        matched[name] = {"general": {r: old[r] for r in roles}, "focused": repeat}
        for role, samples in repeat.items():
            require(
                samples.keys() == old[role].keys() == current["models"].keys(),
                "INCOMPLETE_RECHECK",
            )
            for host, sample in samples.items():
                before = old[role][host]
                if before["critical"]:
                    earlier_flags += 1
                    recurring += int(sample["critical"])
                losses = loop.changes(before, sample)
                if losses:
                    declines.setdefault(role, set()).update(losses)
    flags = sum(
        m["critical"]
        for v in previous_rows.values()
        for pair in v["focused"].values()
        for m in pair.values()
    )
    require(flags == earlier_flags, "MISSING_CRITICAL_RECHECK")

    def label(stats):
        stats["previous"] = stats.pop("general")
        stats["retested"] = stats.pop("focused")
        return stats

    result = label(summarize(matched))
    result["by_domain"] = {k: label(v) for k, v in by_domain(matched).items()}
    result["prior_critical_repeated"] = recurring
    result["new_critical"] = result["retested"]["critical"] - recurring
    result["declines"] = {role: sorted(items) for role, items in declines.items()}
    return result


def report(previous, current, guides):
    repeated = compare_rechecks(previous, current)
    assessment = loop.decision_report(current)
    rows = current["rows"]
    require(set(guides) == set(assessment["roles"]), "INCOMPLETE_RETEST")
    roles = {}
    for role, values in assessment["roles"].items():
        require(values["comparisons"] == 4, "INCOMPLETE_RETEST")
        samples = {
            arm: [
                v for cases in rows.values() for v in cases[arm].get(role, {}).values()
            ]
            for arm in study.ARMS
        }
        roles[role] = {
            "pairs": values["comparisons"],
            "baseline_candidates": sum(s["candidate"] for s in samples["general"]),
            "new_candidates": sum(s["candidate"] for s in samples["focused"]),
            "critical": sum(s["critical"] for s in samples["focused"]),
            "status": values["status"],
            "risks": values["risks"],
            "declines": values["declines"],
            "guide_digest": digest(guides[role]),
        }
    return {
        "fictional": True,
        "models": current["models"],
        "protocol": current["protocol"],
        "previous_receipt_digest": previous["receipt_digest"],
        "receipt_digest": current["receipt_digest"],
        "overall": summarize(rows),
        "by_case": {
            name: loop.paired_counts({name: value}) for name, value in rows.items()
        },
        "by_domain": by_domain(rows),
        "rechecks": repeated,
        "roles": roles,
        "status_counts": assessment["status_counts"],
        "controls": current["controls"],
        "control_failures": assessment["control_failures"],
        "usage": current["usage"],
        "reused_calls": current["reused"],
        "human_reviews": current["human_reviews"],
        "ai_approved": current["ai_approved"],
        "automatic_changes": assessment["automatic_changes"],
    }


def reproduce(earlier, recent):
    baseline = decode(loop.baseline.BASELINE.read_bytes())
    drafts = loop.proposals(baseline, revision=3)["proposed"]
    previous = study.exercise(earlier, revision=3, drafts=drafts)
    current = study.exercise(recent, revision=4)
    return report(previous, current, loop.proposals(baseline, revision=4)["proposed"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("earlier", type=Path)
    parser.add_argument("recent", type=Path)
    args = parser.parse_args()
    print(json.dumps(reproduce(args.earlier, args.recent), indent=2, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (Problem, OSError, ValueError) as exc:
        sys.exit(getattr(exc, "code", "INVALID_RETEST"))
