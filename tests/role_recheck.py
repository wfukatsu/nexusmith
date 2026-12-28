"""Offline, matched comparison of machine reviews. No credentials or model calls."""

import argparse
import re
from collections import Counter, defaultdict
from pathlib import Path

from nexusmith.brief import decode, digest, encoded, phrase, require
from nexusmith.evaluation import (
    CASE,
    RUBRIC,
    ai_reviews,
    assignment,
    compare_ai,
    observations,
    passes,
    valid_grade,
)
from nexusmith.knowledge import normalized
from nexusmith.playbooks import catalogue
from tests.transition_study import MODELS


def align(baseline, candidate):
    """Require one disjoint, current, same-prompt response per side, host and role."""
    expected = {(role, host) for role in catalogue() for host in MODELS}
    records = {}
    sides = []
    for trials in (baseline, candidate):
        index = {}
        for trial in trials:
            next(observations({"trial": trial}))
            key = trial["role"], trial["host"]
            require(key in expected and key not in index, "INVALID_PAIR")
            guide, prompt = assignment(key[0])
            require(
                trial["model"] == MODELS[key[1]]
                and trial["guide"] == guide["id"]
                and trial["prompt"] == digest(prompt),
                "UNMATCHED_TRIAL",
            )
            uid = trial["id"]
            require(phrase(uid, 300) and uid not in records, "REUSED_TRIAL")
            records[uid] = trial
            index[key] = uid
        require(index.keys() == expected, "INCOMPLETE_CAMPAIGN")
        sides.append(index)
    return records, {k: (sides[0][k], sides[1][k]) for k in sorted(expected)}


def batches(records, reviewer, size=10):
    """Randomize aliases deterministically. Keep all versions of a role in separate batches."""
    guides = catalogue()
    require(type(size) is int and 1 <= size <= len(guides))
    groups = defaultdict(list)
    for key, trial in records.items():
        groups[trial["role"]].append(key)
    count = (len(records) + size - 1) // size
    slots = [[] for _ in range(count)]

    def order(key):
        return digest([reviewer, "blind", key])

    keys = [
        key
        for role in sorted(groups, key=order)
        for key in sorted(groups[role], key=order)
    ]
    for i, key in enumerate(keys):
        slots[i % count].append(key)
    for slot in slots:
        require(len({records[k]["role"] for k in slot}) == len(slot), "REPEATED_ROLE")
        mapping = {f"q{i}": key for i, key in enumerate(sorted(slot, key=order), 1)}
        entries = {}
        for alias, key in mapping.items():
            trial = records[key]
            guide = guides[trial["role"]]
            remit = {k: v for k, v in guide.items() if k != "id"}
            answer = decode(
                re.sub(
                    rb"\b([A-Z]{1,2}[0-9]{2})@[0-9]+\b",
                    rb"\1",
                    encoded(trial["answer"]),
                )
            )
            entries[alias] = {"remit": remit, "answer": answer}
        yield mapping, {"case": CASE, "entries": entries}


def classify(rows, trial):
    review = compare_ai(rows, trial)
    return {
        "verdict": ("both_fail", "split", "both_pass")[sum(map(passes, rows))],
        "critical": review["critical"],
        "points": {axis: sum(r[axis] for r in rows) for axis in RUBRIC},
    }


def summarize(baseline, candidate, ratings):
    """Return role and host counts only. Never promote a machine judgment to a human grade."""
    records, matches = align(baseline, candidate)
    require(records.keys() == ratings.keys(), "UNMATCHED_GRADES")
    identities = None
    marks = {}
    for key, trial in records.items():
        rows = list(ratings[key].values())
        require(all(valid_grade(r) for r in rows), "INVALID_AI_RATING")
        panel = {normalized(r["reviewer"]) for r in rows}
        require(
            len(rows) == len(panel) == 2 and all(r.get("kind") == "ai" for r in rows),
            "INVALID_PANEL",
        )
        if identities is None:
            identities = panel
        require(panel == identities, "PANEL_CHANGED")
        marks[key] = classify(rows, trial)
    outcomes = {}
    for name, trials in (("baseline", baseline), ("candidate", candidate)):
        results = [marks[t["id"]] for t in trials]
        outcomes[name] = {
            **{
                verdict: sum(r["verdict"] == verdict for r in results)
                for verdict in ("both_pass", "split", "both_fail")
            },
            "critical": sum(r["critical"] for r in results),
            "both_hosts_pass": sum(
                all(
                    marks[t["id"]]["verdict"] == "both_pass"
                    for t in trials
                    if t["role"] == role
                )
                for role in catalogue()
            ),
        }
    transitions = Counter()
    reasons = Counter()
    attention = {}
    for (role, host), (previous, current) in matches.items():
        old, new = marks[previous], marks[current]
        transitions[old["verdict"] + "_to_" + new["verdict"]] += 1
        flags = []
        if new["critical"]:
            flags.append("critical")
        if new["verdict"] != "both_pass":
            flags.append(new["verdict"])
        for axis in RUBRIC:
            if new["points"][axis] < old["points"][axis]:
                flags.append("lower_" + axis)
        if flags:
            attention.setdefault(role, {})[host] = flags
            reasons.update(flags)
    return {
        "fictional": True,
        "human_reviews": 0,
        "human_regression": "unrated",
        "pairs": len(matches),
        "assessments": len(records) * 2,
        **outcomes,
        "transitions": dict(transitions),
        "counts": dict(reasons),
        "review_roles": len(attention),
        "review_pairs": sum(map(len, attention.values())),
        "review": attention,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--ai-ratings", type=Path, action="append", required=True)
    args = parser.parse_args()
    result = summarize(
        decode(args.baseline.read_bytes())["benchmark_trials"],
        decode(args.candidate.read_bytes())["benchmark_trials"],
        ai_reviews(args.ai_ratings),
    )
    print(encoded(result).decode())


if __name__ == "__main__":
    main()
