"""Compare fictional specialist measurements offline or refresh with a call budget."""

import argparse
import json
import os
import re
import subprocess
from pathlib import Path

from checks.specialist_report import markdown
from nexusmith.brief import Problem, decode, digest, require
from nexusmith.evaluation import RUBRIC
from nexusmith.playbooks import catalogue
from tests.specialist_matrix import MODELS, cases, exercise, protocol

BASELINE = Path("checks/specialist-baseline.json")
HIGHER = ("anchored_correct", "review_passes", "candidate", *RUBRIC)
LOWER = (
    "false_support",
    "overheld",
    "missing_quotes",
    "review_missing_quotes",
    "critical",
)
METRICS = HIGHER + LOWER
CHECKSUM = re.compile(r"v1:sha256:[0-9a-f]{64}")


def aggregate(rows):
    """Release only sums across both authors. Retain no texts, IDs of trials or individual marks."""
    require(rows.keys() == MODELS.keys(), "MISSING_HOST")
    return {
        k: sum(
            row["axis_points"][k] if k in RUBRIC else row[k] for row in rows.values()
        )
        for k in METRICS
    }


def export(run):
    return snapshot(exercise(run))


def snapshot(results):
    plan = protocol(cases(), catalogue())
    require(results["protocol"] == digest(plan), "STUDY_PROTOCOL_CHANGED")
    return {
        "schema": 1,
        "protocol": plan,
        "receipts": results["receipt_digest"],
        "scores": {role: aggregate(rows) for role, rows in results["by_role"].items()},
    }


def validate(report, plan, supported):
    """The comparison permits different guide versions and fixes all other conditions."""
    require(
        isinstance(report, dict)
        and report.keys() == {"schema", "protocol", "scores", "receipts"}
        and type(report["schema"]) is int
        and report["schema"] == 1
        and CHECKSUM.fullmatch(str(report["receipts"])),
        "INVALID_BASELINE",
    )
    source = report["protocol"]
    require(
        isinstance(source, dict)
        and isinstance(source.get("guides"), dict)
        and source["guides"].keys() == plan["guides"].keys()
        and all(CHECKSUM.fullmatch(str(x)) for x in source["guides"].values())
        and digest(dict(source, guides=plan["guides"])) == digest(plan),
        "INCOMPARABLE_PROTOCOL",
    )
    require(
        isinstance(report["scores"], dict)
        and report["scores"].keys() == plan["guides"].keys(),
        "INVALID_COVERAGE",
    )
    for role, row in report["scores"].items():
        require(
            isinstance(row, dict)
            and row.keys() == set(METRICS)
            and all(
                type(v) is int and 0 <= v <= (16 if k in RUBRIC else 8)
                for k, v in row.items()
            ),
            "INVALID_SCORE",
        )
        eligible = row["candidate"]
        correct = row["anchored_correct"]
        passed = row["review_passes"]
        require(
            eligible <= 2
            and row["critical"] <= 2
            and row["critical"] <= 8 - passed
            and row["false_support"] <= 8 - supported[role]
            and row["overheld"] <= supported[role]
            and max(row["false_support"] + row["overheld"], row["missing_quotes"])
            <= 8 - correct
            and row["review_missing_quotes"] <= 8 - passed
            and max(0, correct + passed - 14) <= eligible <= min(correct, passed) // 4
            and sum(row[k] for k in RUBRIC) >= 7 * passed
            and min(row[k] for k in RUBRIC) >= passed,
            "INCONSISTENT_SCORE",
        )


def compare(current, previous=None):
    data = cases()
    plan = protocol(data, catalogue())
    supported = {
        r: 2 * sum(x["expected"] == "supported" for x in case["claims"])
        for case in data.values()
        for r in case["roles"]
    }
    validate(current, plan, supported)
    expected = plan["guides"]
    stale = sorted(
        k for k, v in expected.items() if current["protocol"]["guides"][k] != v
    )
    result = {
        "roles": len(expected),
        "stale": stale,
        "updated": [],
        "declines": {},
        "comparison": previous is not None,
    }
    if previous is not None:
        validate(previous, plan, supported)
        if previous["receipts"] == current["receipts"]:
            require(digest(previous) == digest(current), "REUSED_RECEIPTS")
        result["updated"] = sorted(
            k for k, v in expected.items() if previous["protocol"]["guides"][k] != v
        )
        for role, row in current["scores"].items():
            before = previous["scores"][role]
            losses = {
                k: [before[k], row[k]]
                for k in METRICS
                if (row[k] < before[k] if k in HIGHER else row[k] > before[k])
            }
            if losses:
                result["declines"][role] = losses
    result["status"] = "review" if stale or result["declines"] else "ok"
    return result


def prior_revision(sha):
    require(re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", sha), "INVALID_BASE_REVISION")
    if not sha.strip("0"):
        # A newly created branch has no push predecessor. A PR compares to its base.
        return None

    def git(*args):
        return subprocess.run(["git", *args], check=True, capture_output=True).stdout

    if not git("ls-tree", "--name-only", sha, "--", BASELINE.as_posix()).strip():
        return None
    return decode(git("show", f"{sha}:{BASELINE.as_posix()}"))


def affected(previous, *, all_roles=False):
    stale = set(compare(previous)["stale"])
    # Peer answers share blind review batches. Rebuild whole affected batches.
    groups = {
        k: v for k, v in cases().items() if all_roles or stale.intersection(v["roles"])
    }
    roles = sorted(r for case in groups.values() for r in case["roles"])
    return {
        "cases": sorted(groups),
        "roles": roles,
        "changed": sorted(stale),
        "calls": 2 * len(roles) + 8 * len(groups),
    }


def refresh(previous, run, *, limit=0, resume=False, all_roles=False):
    selection = affected(previous, all_roles=all_roles)
    if not selection["cases"]:
        return previous
    results = exercise(
        run, selected=selection["cases"], live=limit > 0, limit=limit, resume=resume
    )
    data, guides = cases(), catalogue()
    expected = protocol(
        {k: data[k] for k in selection["cases"]},
        {k: guides[k] for k in selection["roles"]},
    )
    require(
        results["protocol"] == digest(expected)
        and results["by_role"].keys() == set(selection["roles"]),
        "STUDY_PROTOCOL_CHANGED",
    )
    scores = {role: aggregate(rows) for role, rows in results["by_role"].items()}
    receipts = results["receipt_digest"]
    if not all_roles:
        receipts = digest([previous["receipts"], receipts, selection])
    return {
        "schema": 1,
        "protocol": protocol(data, guides),
        "receipts": receipts,
        "scores": {**previous["scores"], **scores},
    }


def main(argv=None):
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--current", type=Path, default=BASELINE)
    source.add_argument("--export", type=Path, metavar="PRIVATE_RUN")
    source.add_argument(
        "--plan",
        action="store_true",
        help="List affected cases and required calls offline",
    )
    source.add_argument(
        "--refresh",
        type=Path,
        metavar="PRIVATE_RUN",
        help="Replay affected cases offline, or run them with an explicit call budget",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Include unchanged roles in --plan or --refresh",
    )
    parser.add_argument(
        "--markdown", action="store_true", help="Print a quality report instead of JSON"
    )
    parser.add_argument(
        "--max-calls", type=int, default=0, help="Opt into live calls for --refresh"
    )
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--out", type=Path)
    ref = parser.add_mutually_exclusive_group()
    ref.add_argument("--previous", type=Path)
    ref.add_argument("--base-sha")
    args = parser.parse_args(argv)
    if args.all and not (args.plan or args.refresh):
        parser.error("--all requires --plan or --refresh")
    if args.plan and args.markdown:
        parser.error("--plan only produces JSON")
    if bool(args.export or args.refresh) != bool(args.out):
        parser.error("--export or --refresh requires --out")
    if (
        args.max_calls < 0
        or (args.max_calls and not args.refresh)
        or (args.resume and not args.max_calls)
    ):
        parser.error("Live options require --refresh and a positive --max-calls")
    if args.out and (args.out.exists() or args.out.is_symlink()):
        parser.error("The output must be a new file")
    previous = None
    if args.base_sha:
        previous = prior_revision(args.base_sha)
    elif (
        args.previous
        or args.refresh
        or args.plan
        or (args.export and BASELINE.is_file())
    ):
        previous = decode((args.previous or BASELINE).read_bytes())
    if args.plan or args.refresh:
        require(previous is not None, "BASELINE_REQUIRED")
        if args.plan:
            print(json.dumps(affected(previous, all_roles=args.all), sort_keys=True))
            return 0
        current = refresh(
            previous,
            args.refresh,
            limit=args.max_calls,
            resume=args.resume,
            all_roles=args.all,
        )
    else:
        current = (
            export(args.export) if args.export else decode(args.current.read_bytes())
        )
    report = compare(current, previous)
    if args.out:
        with args.out.open("x", encoding="utf-8") as stream:
            json.dump(current, stream, indent=2, sort_keys=True)
            stream.write("\n")
    if args.markdown:
        origin = "Saved scores only"
        if args.refresh:
            count = len(affected(previous, all_roles=args.all)["roles"])
            if count:
                mode = "Live study" if args.max_calls else "Offline replay"
                origin = (
                    f"{mode} for {count} roles, {report['roles'] - count} carried over"
                )
        elif args.export:
            origin = "Offline replay for all roles"
        print(markdown(current["scores"], report, origin))
    else:
        print(json.dumps(report, sort_keys=True))
    return int(report["status"] != "ok")


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (Problem, OSError, ValueError, subprocess.CalledProcessError) as exc:
        raise SystemExit(getattr(exc, "code", "INVALID_BASELINE_OR_REVISION")) from None
