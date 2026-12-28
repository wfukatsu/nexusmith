"""Public counts from checked private records. No model text or source material is exported."""

import argparse
from collections import Counter
from pathlib import Path

from nexusmith.brief import encoded, require
from tests.domain_study import ARMS, FIELDS, verify


def usage(rows):
    return {
        "attempts": sum(row["attempts"] for row in rows),
        "tokens": sum(row["tokens"] for row in rows)
        if rows and all(row["tokens"] is not None for row in rows)
        else None,
        "worker_ms": sum(row["worker_ms"] for row in rows),
        "errors": sum(row["errors"] for row in rows),
        "missing_usage": sum(row["missing_usage"] for row in rows),
        "invoice_yen": None,
    }


def summarize(groups, arms):
    paired = [g for g in groups if all(g["arms"][arm]["complete"] for arm in arms)]
    totals = {}
    for arm in arms:
        matched = [g["arms"][arm] for g in paired]
        pivotal = Counter(role for a in matched for role in a["pivotal"])
        totals[arm] = {
            **usage([g["arms"][arm] for g in groups]),
            "correct": sum(row["correct"] for row in matched),
            "false_adopt": sum(row["false_adopt"] for row in matched),
            "exact_visible": sum(row["exact_visible"] for row in matched),
            "exact_complete": sum(row["exact_complete"] for row in matched),
            "pivotal": dict(pivotal),
            "critical_ms": sum(row["critical_ms"] for row in matched)
            if matched
            else None,
        }
    advisers = {}
    for role in FIELDS:
        records = [r["specialists"][role] for r in groups if role in r["specialists"]]
        advisers[role] = dict(
            usage(records), exact=sum(r["exact"] is True for r in records)
        )
    return {
        "planned": len(groups),
        "matched": len(paired),
        "arms": totals,
        "advisers": advisers,
        "unique": usage([g["usage"] for g in groups]),
    }


def summary(records, arms=ARMS):
    require(records, "NO_TRIALS")
    return {
        "fictional": True,
        "human_reviews": 0,
        "all": summarize(list(records.values()), arms),
        "by_host": {
            host: summarize(
                [g for k, g in records.items() if k.endswith("-" + host)], arms
            )
            for host in ("codex", "claude")
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument(
        "--mode", choices=("standard", "routed", "shared"), default="standard"
    )
    args = parser.parse_args()
    outcome = summary(
        verify(args.folder, args.mode), ARMS if args.mode == "standard" else [args.mode]
    )
    print(encoded(outcome).decode())
    all_results = outcome["all"]
    if (
        all_results["matched"] != all_results["planned"]
        or all_results["unique"]["missing_usage"]
    ):
        raise SystemExit(1)
