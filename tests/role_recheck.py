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
    assignment_prompt,
    compare_ai,
    observations,
    passes,
    valid_grade,
)
from nexusmith.knowledge import normalized
from nexusmith.playbooks import catalogue
from tests.transition_study import MODELS


def check_archive(archive, current):
    """An archived guide must be unchanged or strictly older than its successor."""
    require(
        isinstance(archive, dict) and archive.keys() == current.keys(),
        "INVALID_HISTORICAL_GUIDES",
    )
    for role, guide in archive.items():
        require(
            isinstance(guide, dict)
            and isinstance(guide.get("id"), str)
            and re.fullmatch(rf"{role}@[1-9][0-9]{{0,5}}", guide["id"])
            and all(
                isinstance(guide.get(f), str) and guide[f].strip()
                for f in (
                    "question",
                    "inputs",
                    "procedure",
                    "check",
                    "pitfall",
                    "boundary",
                    "deliverable",
                )
            )
            and (
                guide == current[role]
                or int(guide["id"].split("@")[1])
                < int(current[role]["id"].split("@")[1])
            ),
            "INVALID_HISTORICAL_GUIDES",
        )


def align(
    baseline, candidate, *, baseline_guides=None, candidate_guides=None, roles=None
):
    """Require both hosts and verify each prompt against the selected revision."""
    current = catalogue()
    if candidate_guides is not None:
        check_archive(candidate_guides, current)
        current = candidate_guides
    if baseline_guides is None:
        baseline_guides = current
    else:
        check_archive(baseline_guides, current)
    selected = list(current) if roles is None else roles
    require(
        isinstance(selected, list)
        and selected
        and all(isinstance(r, str) and r in current for r in selected)
        and len(set(selected)) == len(selected),
        "INVALID_ROLE_SELECTION",
    )
    expected = {(role, host) for role in selected for host in MODELS}
    records = {}
    sides = []
    for trials, guides in ((baseline, baseline_guides), (candidate, current)):
        index = {}
        for trial in trials:
            next(observations({"trial": trial}))
            key = trial["role"], trial["host"]
            require(key in expected and key not in index, "INVALID_PAIR")
            guide = guides[key[0]]
            prompt = assignment_prompt(guide)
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


def batches(records, reviewer, size=10, *, remits=None):
    """Randomize aliases deterministically. Keep all versions of a role in separate batches."""
    guides = catalogue() if remits is None else remits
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


def panel_breakdown(records, matches, ratings, marks, reviewer_hosts):
    """Compare paired outcomes by revision. Keep the other host's vote visible."""
    require(
        isinstance(reviewer_hosts, dict)
        and reviewer_hosts.keys() == MODELS.keys()
        and all(phrase(name) for name in reviewer_hosts.values()),
        "INVALID_REVIEWER_HOSTS",
    )
    identities = {host: normalized(name) for host, name in reviewer_hosts.items()}
    require(len(set(identities.values())) == 2, "INVALID_REVIEWER_HOSTS")

    def votes(uid):
        reviews = {normalized(r["reviewer"]): r for r in ratings[uid].values()}
        require(reviews.keys() == set(identities.values()), "INVALID_REVIEWER_HOSTS")
        own = identities[records[uid]["host"]]
        (other,) = reviews.keys() - {own}
        return passes(reviews[own]), passes(reviews[other])

    def group(pairs):
        result = {"pairs": len(pairs)}
        for i, version in enumerate(("baseline", "candidate")):
            ids = [pair[i] for pair in pairs]
            counts = Counter(votes(uid) for uid in ids)
            result[version] = {
                "both_pass": counts[True, True],
                "same_host_only": counts[True, False],
                "other_host_only": counts[False, True],
                "both_fail": counts[False, False],
                "critical": sum(marks[uid]["critical"] for uid in ids),
            }
        transitions = Counter((votes(a)[1], votes(b)[1]) for a, b in pairs)
        result["other_host_gains"] = transitions[False, True]
        result["other_host_losses"] = transitions[True, False]
        return result

    groups = {"revised": [], "unchanged": []}
    for a, b in matches.values():
        bucket = (
            "revised" if records[a]["guide"] != records[b]["guide"] else "unchanged"
        )
        groups[bucket].append((a, b))
    return {name: group(pairs) for name, pairs in groups.items()}


def repeat_grading(baseline, ratings, previous, remits, prior_remits, reviewer_hosts):
    """Compare two grading rounds for identical answers and visible role instructions."""
    require(
        isinstance(prior_remits, dict)
        and prior_remits.keys() == remits.keys()
        and all(isinstance(row, dict) for row in prior_remits.values())
        and previous.keys() == {t["id"] for t in baseline},
        "UNMATCHED_REPEAT",
    )
    result = {"answers": 0, "changed_remit": 0}
    for host in reviewer_hosts:
        result[host] = {"pass_changed": 0, "critical_changed": 0}
    for trial in baseline:
        uid, role = trial["id"], trial["role"]
        rows = list(previous[uid].values())
        require(
            len(rows) == 2
            and all(valid_grade(r) and r.get("kind") == "ai" for r in rows),
            "INVALID_PANEL",
        )
        compare_ai(rows, trial)
        before = {normalized(r["reviewer"]): r for r in rows}
        after = {normalized(r["reviewer"]): r for r in ratings[uid].values()}
        require(before.keys() == after.keys(), "PANEL_CHANGED")
        if prior_remits[role] != remits[role]:
            result["changed_remit"] += 1
            continue
        result["answers"] += 1
        for host, name in reviewer_hosts.items():
            a, b = before[normalized(name)], after[normalized(name)]
            result[host]["pass_changed"] += passes(a) != passes(b)
            result[host]["critical_changed"] += a["critical"] != b["critical"]
    return result


def summarize(
    baseline,
    candidate,
    ratings,
    *,
    baseline_guides=None,
    candidate_guides=None,
    roles=None,
    reviewer_hosts=None,
    previous_ratings=None,
    previous_remits=None,
):
    """Return role and host counts only. Never promote a machine judgment to a human grade."""
    records, matches = align(
        baseline,
        candidate,
        baseline_guides=baseline_guides,
        candidate_guides=candidate_guides,
        roles=roles,
    )
    selected = {role for role, _ in matches}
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
                for role in selected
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
    result = {
        "fictional": True,
        "evaluated_roles": len(selected),
        "all_roles": selected == catalogue().keys(),
        "human_reviews": 0,
        "human_regression": "unrated",
        "pairs": len(matches),
        "revised_pairs": sum(
            records[a]["guide"] != records[b]["guide"] for a, b in matches.values()
        ),
        "assessments": len(records) * 2,
        **outcomes,
        "transitions": dict(transitions),
        "counts": dict(reasons),
        "review_roles": len(attention),
        "review_pairs": sum(map(len, attention.values())),
        "review": attention,
    }
    if reviewer_hosts is not None:
        result["panel"] = panel_breakdown(
            records, matches, ratings, marks, reviewer_hosts
        )
    if previous_ratings is not None or previous_remits is not None:
        require(
            reviewer_hosts is not None
            and previous_ratings is not None
            and previous_remits is not None,
            "INCOMPLETE_REPEAT",
        )
        result["same_answer_same_remit"] = repeat_grading(
            baseline,
            ratings,
            previous_ratings,
            baseline_guides or candidate_guides or catalogue(),
            previous_remits,
            reviewer_hosts,
        )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument(
        "--baseline-guides",
        type=Path,
        help="Frozen catalogue for a revision comparison",
    )
    parser.add_argument(
        "--candidate-guides",
        type=Path,
        help="Replay an archived candidate after the installed guides have advanced",
    )
    parser.add_argument("--ai-ratings", type=Path, action="append", required=True)
    parser.add_argument(
        "--reviewer-hosts",
        nargs=2,
        metavar=("CODEX_REVIEWER", "CLAUDE_REVIEWER"),
        help="Declare the two reviewer identities to measure same-host and cross-host agreement",
    )
    parser.add_argument(
        "--previous-ratings",
        type=Path,
        action="append",
        help="Previous grades for precisely the baseline answers",
    )
    parser.add_argument(
        "--previous-remits", type=Path, help="Catalogue used to grade those answers"
    )
    parser.add_argument(
        "--roles",
        nargs="+",
        help="Exact subset to require on both hosts for a focused review",
    )
    args = parser.parse_args()

    def read_guides(path):
        if path is None:
            return None
        archive = decode(path.read_bytes())
        require(isinstance(archive, dict), "INVALID_HISTORICAL_GUIDES")
        return archive

    result = summarize(
        decode(args.baseline.read_bytes())["benchmark_trials"],
        decode(args.candidate.read_bytes())["benchmark_trials"],
        ai_reviews(args.ai_ratings),
        baseline_guides=read_guides(args.baseline_guides),
        candidate_guides=read_guides(args.candidate_guides),
        roles=args.roles,
        reviewer_hosts=(
            dict(zip(("codex", "claude"), args.reviewer_hosts, strict=True))
            if args.reviewer_hosts
            else None
        ),
        previous_ratings=ai_reviews(args.previous_ratings)
        if args.previous_ratings
        else None,
        previous_remits=decode(args.previous_remits.read_bytes())
        if args.previous_remits
        else None,
    )
    print(encoded(result).decode())


if __name__ == "__main__":
    main()
