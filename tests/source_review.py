"""Check fictional specialist answers against their source records, separately from human review."""

import argparse
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from nexusmith.brief import decode, digest, encoded, require
from nexusmith.discovery import TEXT, choice, obj
from nexusmith.evaluation import RUBRIC, passes
from nexusmith.judge_policy import classify, compare_human, summary
from nexusmith.specialists import Host
from tests.advice_metrics import burden
from tests.dispatch_review import (
    GRADE,
    MODELS,
    REVIEW,
    ROUNDS,
    grade_packets,
    individual_review,
    replay_answers,
    run_call,
)

RULES = REVIEW + (
    "\nFocus on whether a factual statement exceeds the supplied evidence. A missing item in an "
    "excerpt may still exist outside it. Separate proposed roles from granted powers and a "
    "suggested test from a claim. Do not demand coverage of all examples or other roles' duties. "
    "Use a single verbatim contiguous quote of 8 to 150 characters from one field of each "
    "answer, identify the closest source ID, give a short reason in English, and propose a minimal "
    "correction, or 'none' if sufficient. Ignore style and length."
)
SINGLE = obj(
    **GRADE["properties"],
    quote=TEXT,
    ref=choice("M1", "M2", "M3", "M4"),
    correction=TEXT,
)


def aggregate(pairs, marks):
    """Summarize one AI review per answer. Never return a quote, rationale or trial key."""
    before, after = zip(*pairs.values(), strict=True)
    result = {}
    for label, ids in (("baseline", before), ("candidate", after)):
        result[label] = {
            "passed": sum(passes(marks[k]) for k in ids),
            "critical": sum(marks[k]["critical"] for k in ids),
        }
    result["declines_by_dimension"] = {
        k: sum(marks[b][k] < marks[a][k] for a, b in pairs.values()) for k in RUBRIC
    }
    result["lost"] = sum(
        passes(marks[a]) and not passes(marks[b]) for a, b in pairs.values()
    )
    result["gained"] = sum(
        not passes(marks[a]) and passes(marks[b]) for a, b in pairs.values()
    )
    return result


def verify_anchor(answer, mark):
    quote = mark["quote"]
    require(
        8 <= len(quote) <= 150
        and quote.strip()
        and any(quote in text for text in answer.values() if isinstance(text, str))
        and mark["rationale"].strip()
        and mark["correction"].strip(),
        "UNVERIFIED_QUOTE",
    )


def shadow(plan, records, pairs, grades, marks, ratings):
    """Older receipts support triage but lack dual anchors required for promotion."""
    human = individual_review(plan, records, pairs, ratings=ratings, return_marks=True)

    def panel(uid):
        return {
            "source": marks[uid],
            **{
                f"{host}-{i}": grades[phase][uid][host]
                for i, phase in enumerate(ROUNDS, 1) for host in MODELS
            },
        }

    rows = []
    for before, after in pairs.values():
        verdict = classify(panel(before), panel(after))
        comparison = compare_human(verdict, human.get(before), human.get(after))
        rows.append({"verdict": verdict, "human": comparison})
    return {"mode": "shadow", "ai_approved": 0, **summary(rows)}


def review(study, folder, *, live=False, paired=False, ratings=None):
    require(not (ratings and not paired) and not (paired and live), "OFFLINE_DETAILS_ONLY")
    if live:
        require(
            not os.environ.get("NEXUSMITH_AUTHORITY"),
            "AUTHORITY_REQUIRED",
            status="denied",
        )
    plan, records, pairs, grades = replay_answers(study, with_grades=True)
    jobs = []
    for key, host, prompt, _, names in grade_packets(
        records, plan["baseline"], "codex", "source-check", case=plan["case"]
    ):
        message = RULES + prompt.removeprefix(REVIEW)
        jobs.append((key, host, message, obj(**dict.fromkeys(names, SINGLE)), names))
    if live:
        Host("codex", MODELS["codex"]).check()
        folder.mkdir(mode=0o700)

    def call(job):
        return run_call(folder, *job[:4], live)

    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(call, jobs))
    marks = {}
    masked_quotes = 0
    for job, row in zip(jobs, rows, strict=True):
        # The grader sees role IDs with their guide version removed by batches().
        packet = decode(job[2].removeprefix(RULES).strip().encode())["entries"]
        for name, uid in job[-1].items():
            require(uid not in marks, "INVALID_PANEL")
            mark = row["answer"][name]
            verify_anchor(packet[name]["answer"], mark)
            masked_quotes += not any(
                mark["quote"] in value
                for value in records[uid]["answer"].values()
                if isinstance(value, str)
            )
            marks[uid] = mark
    require(marks.keys() == records.keys(), "INVALID_PANEL")
    require(
        {p.stem for p in folder.glob("*.start")}
        == {p.stem for p in folder.glob("*.json")}
        == {j[0] for j in jobs},
        "UNMATCHED_ATTEMPTS",
    )
    return {
        "protocol": digest(plan),
        "fictional": True,
        "human_reviews": 0,
        "machine_reviews": len(marks),
        "verified_quotes": len(marks),
        "masked_only_quotes": masked_quotes,
        "pairs": len(pairs),
        "usage": burden(rows),
        **aggregate(pairs, marks),
        **({"paired": shadow(plan, records, pairs, grades, marks, ratings)} if paired else {}),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "study", type=Path, help="Private saved dispatch or follow-up study"
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--check", type=Path)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--paired", action="store_true", help="Replay paired AI triage offline")
    parser.add_argument("--ratings", type=Path, help="Optional individual ratings for --paired")
    args = parser.parse_args()
    if bool(args.out) != args.live:
        parser.error("--live and --out are required together")
    os.umask(0o077)
    result = review(args.study, args.check or args.out, live=args.live,
                    paired=args.paired, ratings=args.ratings)
    print(encoded(result).decode())
