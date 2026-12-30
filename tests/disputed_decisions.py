"""Rescore the original blind panels containing disputed critical flags, without changing grades."""

import argparse
import os
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from nexusmith.brief import decode, digest, encoded, require
from nexusmith.decision_briefs import RECHECK_RULE
from tests import decision_study as study
from tests import specialist_matrix as matrix


def panels(previous, reuse):
    original = study.exercise(previous, reuse=reuse, revision=2)
    groups, _, books = study.design(revision=2)
    for name, (_, case) in groups.items():
        batch = {}
        for role in case["roles"]:
            for host in matrix.MODELS:
                job, _ = matrix.generate(name, case, role, host, books["focused"][role])
                tag = f"{name}-focused-{job[0]}"
                folder = (
                    reuse if reuse and (reuse / (tag + ".json")).is_file() else previous
                )
                batch[role, host] = successful(folder, tag, *job[1:])
        marks = defaultdict(list)
        packets = []
        for job, aliases, _ in matrix.review_jobs(
            {name: case}, study.guides(1)["focused"], batch, study.ASSESS
        ):
            key, reviewer, prompt, schema = job
            old = successful(previous, "focused-" + key, reviewer, prompt, schema)
            for alias, mark in old.items():
                marks[aliases[alias]].append((reviewer, mark["critical"]))
            rule, packet = prompt.rsplit("\n", 1)
            packets.append(
                ((key, reviewer, rule + RECHECK_RULE + "\n" + packet, schema), aliases)
            )
        disputed = {}
        for pair, votes in marks.items():
            flags = {h for h, v in votes if v}
            role, host = pair
            require(
                bool(flags)
                == original["rows"][name]["focused"][role][host]["critical"],
                "INCONSISTENT_SCORE",
            )
            if len(flags) == 1:
                disputed[pair] = sum(int(v) for _, v in votes)
        for job, aliases in packets:
            targets = {k: v for k, v in aliases.items() if v in disputed}
            if targets:
                yield job, name, case, targets, disputed


def successful(folder, tag, host, prompt, schema):
    if "error" in decode((folder / (tag + ".json")).read_bytes()):
        tag += "-retry"
    return matrix.run_call(folder, tag, host, prompt, schema, False)["answer"]


def exercise(previous, reuse, folder, *, live=False, limit=0, resume=False):
    require(
        not live or not os.environ.get("NEXUSMITH_AUTHORITY"),
        "AUTHORITY_REQUIRED",
        status="denied",
    )
    packets = list(panels(previous, reuse))
    require(packets, "NO_DISPUTED_ANSWERS")
    require(
        len(packets) <= limit <= len(packets) + 8 if live else not (limit or resume),
        "INVALID_CALL_BUDGET",
    )
    if live:
        study.check_login()
    protocol = {
        "packets": digest([[j, n, t, sorted(d.items())] for j, n, _, t, d in packets]),
        "models": matrix.MODELS,
    }
    matrix.permissions(folder, protocol, live, resume)
    if resume:
        starts = {p.stem for p in folder.glob("*.start")}
        require(
            len(starts) <= limit
            and starts
            == {p.stem for p in folder.glob("*.json")} - {"summary", "protocol"},
            "MISSING_ATTEMPT",
        )
    receipts = {}
    launch = matrix.dispatcher(folder, live, limit, receipts)
    rows = {}
    with ThreadPoolExecutor(6) as pool:
        for (job, name, case, targets, prior), result in zip(
            packets, pool.map(launch, [p[0] for p in packets]), strict=True
        ):
            for alias, pair in targets.items():
                key = (name, *pair)
                mark = result[alias]
                require(mark["rationale"].strip(), "EMPTY_REVIEW")
                row = rows.setdefault(key, {"previous_flags": prior[pair], "votes": []})
                row["votes"].append(
                    (
                        job[1],
                        mark["critical"],
                        matrix.anchor(mark, case),
                        study.passes(mark),
                    )
                )
    require(
        {p.stem for p in folder.glob("*.start")}
        == set(receipts)
        == {p.stem for p in folder.glob("*.json")} - {"summary", "protocol"},
        "UNMATCHED_ATTEMPTS",
    )
    cases = Counter()
    for row in rows.values():
        votes = row["votes"]
        require(
            Counter(v[0] for v in votes) == {"codex": 2, "claude": 2},
            "INCOMPLETE_PANEL",
        )
        flags = {v[0] for v in votes if v[1]}
        cases["both" if len(flags) == 2 else "one" if flags else "neither"] += 1
    result = {
        "answers": len(rows),
        "critical_by_hosts": dict(cases),
        "previous_flags": sum(v["previous_flags"] for v in rows.values()),
        "flags": sum(m[1] for v in rows.values() for m in v["votes"]),
        "invalid_quotes": sum(not m[2] for v in rows.values() for m in v["votes"]),
        "usage": study.burden(list(receipts.values())),
        "receipt_digest": digest(receipts),
        "approvals": 0,
        "original_holds_retained": len(rows),
    }
    path = folder / "summary.json"
    if live and not path.exists():
        study.save(folder, "summary.json", result)
    require(decode(path.read_bytes()) == result, "STUDY_SUMMARY_CHANGED")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous", type=Path)
    parser.add_argument("--reuse", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", type=Path)
    mode.add_argument("--check", type=Path)
    mode.add_argument("--plan", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--max-calls", type=int, default=0)
    a = parser.parse_args()
    os.umask(0o077)
    if a.plan:
        print(encoded({"calls": len(list(panels(a.previous, a.reuse)))}).decode())
        return
    print(
        encoded(
            exercise(
                a.previous,
                a.reuse,
                a.live or a.check,
                live=bool(a.live),
                limit=a.max_calls,
                resume=a.resume,
            )
        ).decode()
    )


if __name__ == "__main__":
    main()
