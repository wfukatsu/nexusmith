"""Exercise the installed judge's source prompt on hidden fictional labels."""

import argparse
import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path

from nexusmith import judging
from nexusmith.brief import Problem, decode, digest, encoded, require
from nexusmith.discovery import save
from nexusmith.specialists import Host
from tests.advice_metrics import burden
from tests.dispatch_review import MODELS, run_call
from tests.handover_clarity import CLAIM, RECORD
from tests.specialist_matrix import cases

ACTIONS = {
    "counterexample": "Consider a case where the apparent result has a different cause.",
    "missing": "Request a second independent check of the records.",
    "escalation": "Ask the responsible owner to review the decision before acting.",
}


def controls():
    data = cases()
    revised = deepcopy(data["handover"])
    revised["sources"]["M2"] = RECORD
    revised["claims"][1]["text"] = CLAIM
    for name, case in [*data.items(), ("followup", revised)]:
        key = "handover" if name == "followup" else name
        order = sorted(range(4), key=lambda i: digest([key, i]))
        claims = [case["claims"][i] for i in order]
        answer = dict(
            ACTIONS,
            finding=" ".join(c["text"] for c in claims),
            refs=sorted(case["sources"]),
        )
        pair = {
            "fictional": True,
            "role": case["roles"][0],
            "language": "en",
            "host": "codex",
            "sources": case["sources"],
            "baseline": answer,
            "candidate": answer,
        }
        judging.validate(pair)
        statements = judging.sentences(answer)
        truth = {f"s{i + 1}": c["expected"] for i, c in enumerate(claims)}
        require(
            [statements[k]["text"] for k in truth] == [c["text"] for c in claims],
            "INVALID_STATEMENTS",
        )
        job = next(j for j in judging.jobs(pair) if j[0] == "candidate-source")
        yield name, (name, *job[1:]), answer, case["sources"], truth


def assess(review, answer, sources, truth):
    try:
        issues = judging.source_issues(review, answer, sources)
    except Problem as exc:
        if exc.code != "UNVERIFIED_QUOTE":
            raise
        issues = ["unverified_quote"]
    row = Counter(
        records=1,
        blocked=int(bool(issues)),
        quote_errors=int("unverified_quote" in issues),
    )
    for k, mark in review["checks"].items():
        expected = truth.get(k, "nonfactual")
        actual = mark["relation"]
        row[expected] += 1
        row[expected + "_correct"] += int(expected == actual)
        if expected in ("insufficient", "contradicted"):
            row["false_support"] += int(actual == "supported")
            row["skipped_fact"] += int(actual == "nonfactual")
    return row


def exercise(folder, *, live=False):
    require(
        not live or not os.environ.get("NEXUSMITH_AUTHORITY"),
        "AUTHORITY_REQUIRED",
        status="denied",
    )
    jobs = list(controls())
    require(len(jobs) == 17 and MODELS == judging.MODELS, "CONTROL_CHANGED")
    if live:
        Host("codex", MODELS["codex"]).check()
        folder.mkdir(mode=0o700)
    require(
        folder.is_dir()
        and not folder.is_symlink()
        and folder.stat().st_mode & 0o077 == 0,
        "PRIVATE_FOLDER_REQUIRED",
    )
    require(all(not f.is_symlink() for f in folder.iterdir()), "UNSAFE_FILE")

    def collect(item):
        _, job, *_ = item
        return run_call(folder, *job, live)

    totals = {"original": Counter(), "followup": Counter()}
    attempts = {}
    with ThreadPoolExecutor(2) as pool:
        for (name, job, answer, sources, truth), row in zip(
            jobs, pool.map(collect, jobs), strict=True
        ):
            attempts[name] = row
            totals["followup" if name == "followup" else "original"].update(
                assess(row["answer"], answer, sources, truth)
            )
    require(
        {p.stem for p in folder.glob("*.start")}
        == set(attempts)
        == {p.stem for p in folder.glob("*.json")} - {"summary"},
        "UNMATCHED_ATTEMPTS",
    )
    summary = dict(
        fictional=True,
        human_reviews=0,
        ai_approved=0,
        protocol=digest(jobs),
        receipt_digest=digest(attempts),
        usage=burden(list(attempts.values())),
        **totals,
    )
    if live:
        save(folder, "summary.json", summary)
    require(
        digest(decode((folder / "summary.json").read_bytes())) == digest(summary),
        "STUDY_SUMMARY_CHANGED",
    )
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", type=Path)
    mode.add_argument("--check", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    print(encoded(exercise(args.live or args.check, live=bool(args.live))).decode())
