"""Measure, revise and retest fictional specialists under one shared call budget."""

import argparse
import os
import subprocess
import sys
from pathlib import Path

from checks import specialist_improvement as improve
from checks import specialist_regression as gate
from checks.specialist_report import diagnose, markdown
from nexusmith.brief import Problem, decode, digest, encoded, require
from nexusmith.discovery import save
from nexusmith.playbooks import catalogue
from tests import decision_study as study
from tests import specialist_matrix as matrix


def selection(measured, maximum):
    """Select only weaknesses addressable by a fixed, local instruction."""
    require(gate.compare(measured)["status"] == "ok", "STALE_BASELINE")
    scores = measured["scores"]
    signals = {r: diagnose(row) for r, row in scores.items()}

    def priority(role):
        row = scores[role]
        return (
            -row["critical"],
            -row["false_support"],
            row["candidate"],
            row["anchored_correct"],
            row["review_passes"],
            role,
        )

    ranked = sorted(
        (r for r, keys in signals.items() if any(k in improve.ADVICE for k in keys)),
        key=priority,
    )
    guides = catalogue()
    drafts = {r: improve.draft(guides[r], signals[r]) for r in ranked[:maximum]}
    calls = 0
    if drafts:
        spec = study.plan(*study.design(drafts, "cycle"))
        calls = sum(spec[k] for k in ("answers", "panels", "controls"))
    return {
        "measurement": digest(measured),
        "signals": signals,
        "drafts": drafts,
        "deferred": ranked[maximum:],
        "retest_calls": calls,
    }


def plan(reference, maximum, prior=None):
    full = gate.affected(reference, all_roles=True)
    require(1 <= maximum <= len(full["roles"]), "INVALID_ROLE_LIMIT")
    # Validate all fixtures before any model work, even with a small role limit.
    groups, controls, books = study.design(catalogue(), "cycle")
    spec = study.plan(groups, controls, books)
    forecast = prior if prior is not None else reference
    predicted = (
        None if gate.compare(forecast)["stale"] else selection(forecast, maximum)
    )
    initial = 0 if prior is not None else full["calls"]
    # Two cases, two versions, two hosts. Each case/version has eight panel calls.
    bound = 8 * maximum + 32 * min(maximum, len(full["cases"])) + spec["controls"]
    if prior is not None:
        require(predicted is not None, "STALE_BASELINE")
        bound = predicted["retest_calls"]
    return {
        "schema": 1,
        "reference": digest(reference),
        "reused": digest(prior) if prior is not None else None,
        "protocol": digest([spec, improve.ADVICE, matrix.ASSESS]),
        "max_roles": maximum,
        "evaluation_calls": initial,
        "expected_roles": list(predicted["drafts"]) if predicted else None,
        "expected_calls": initial + predicted["retest_calls"] if predicted else None,
        "required_budget": initial + bound,
    }


def record(root, name, data, live):
    path = root / name
    if live and not path.exists():
        save(root, name, data)
    require(
        path.is_file()
        and not path.is_symlink()
        and digest(decode(path.read_bytes())) == digest(data),
        "CYCLE_RECORD_CHANGED",
    )


def stage(folder, runner, live, resume, limit, **options):
    # Completed work is always replayed. Never give replay access to live hosts.
    continuation = resume and folder.exists()
    if continuation and (folder / "summary.json").exists():
        live = False
    if live and runner is matrix.exercise:
        # The paired study also checks login before its own paid phase.
        study.check_login()
    return runner(
        folder,
        live=live,
        resume=live and continuation,
        limit=limit if live else 0,
        **options,
    )


def evaluate(root, *, live=False, resume=False, limit=0, maximum=83, from_run=None):
    require(live or not (limit or resume), "INVALID_STUDY_OPTIONS")
    require(not live or not os.getenv("NEXUSMITH_AUTHORITY"), "AUTHORITY_REQUIRED")
    reference = decode(gate.BASELINE.read_bytes())
    prior = gate.export(from_run) if from_run is not None else None
    spec = plan(reference, maximum, prior)
    budget = spec["required_budget"]
    require(not live or budget <= limit <= budget + 16, "INVALID_CALL_BUDGET")
    if live and not resume:
        root.mkdir(mode=0o700)
        save(root, "protocol.json", spec)
    require(
        root.is_dir()
        and not root.is_symlink()
        and root.stat().st_mode & 0o077 == 0
        and all(not f.is_symlink() for f in root.iterdir()),
        "PRIVATE_FOLDER_REQUIRED",
    )
    record(root, "protocol.json", spec, False)
    measured, spent = prior, 0
    if measured is None:
        run = root / "evaluation"
        require(run.exists() or not (root / "measured.json").exists(), "MISSING_STAGE")
        result = stage(
            run,
            matrix.exercise,
            live,
            resume,
            spec["evaluation_calls"] + limit - budget,
        )
        measured = gate.snapshot(result)
        spent = result["usage"]["attempts"]
    comparison = gate.compare(measured, reference)
    record(root, "measured.json", measured, live)
    proposal = selection(measured, maximum)
    record(root, "drafts.json", proposal, live)
    drafts = proposal["drafts"]
    outcome = None
    candidates = {}
    if drafts:
        run = root / "paired"
        require(run.exists() or not (root / "result.json").exists(), "MISSING_STAGE")
        calls = proposal["retest_calls"]
        trial = stage(
            run,
            study.exercise,
            live,
            resume,
            min(calls + 16, limit - spent),
            drafts=drafts,
            revision="cycle",
        )
        spent += trial["usage"]["attempts"]
        outcome = improve.decision_report(trial)
        require(
            outcome["roles"].keys() == drafts.keys()
            and all(
                v["comparisons"] == 4 and v["tested_transfer"]
                for v in outcome["roles"].values()
            ),
            "INCOMPLETE_RETEST",
        )
        outcome["receipt_digest"] = trial["receipt_digest"]
        outcome["by_case"] = study.summarize(trial)["cases"]
        candidates = {
            r: drafts[r]
            for r, v in outcome["roles"].items()
            if v["status"] == "review_proposal"
        }
    require(not live or spent <= limit, "CALL_LIMIT")
    report = {
        "protocol": digest(spec),
        "drafts": digest(proposal),
        "calls": spent,
        "initial": comparison,
        "retest": outcome,
        "shortlist": sorted(candidates),
        "deferred": proposal["deferred"],
        "automatic_changes": 0,
        "human_approvals": 0,
    }
    record(root, "result.json", report, live)
    record(root, "candidates.json", candidates, live)
    source = "Reused verified evaluation" if prior else "Full evaluation"
    text = markdown(measured["scores"], comparison, source) + "\n\n" + summary(report)
    path = root / "report.md"
    if live and not path.exists():
        with path.open("x", encoding="utf-8") as stream:
            stream.write(text)
    require(path.read_bytes() == text.encode(), "CYCLE_RECORD_CHANGED")
    return report


def summary(report):
    outcome = report["retest"]
    lines = [
        "## Automatic revision and paired retest",
        "",
        f"Recorded calls in this cycle: {report['calls']}. Deferred roles: {len(report['deferred'])}.",
        "Review candidates: " + (", ".join(report["shortlist"]) or "none") + ".",
        "Production guides and the reference scores are unchanged.",
    ]
    if not outcome:
        return "\n".join(lines + ["", "No actionable draft. No retest calls.", ""])
    pairs = outcome["paired"]
    before, after = pairs["general"], pairs["focused"]
    lines += [
        "",
        f"Original → revised across {pairs['pairs']} matched answers:",
        f"- Candidates: {before['candidate']} → {after['candidate']}",
        f"- Critical flags: {before['critical']} → {after['critical']}",
        "- Calibration failures: " + (", ".join(outcome["control_failures"]) or "none"),
        "",
        "| Role | Decision | Gains | Declines | Risks |",
        "|---|---|---:|---|---|",
    ]
    for role, row in sorted(outcome["roles"].items()):
        lines.append(
            f"| {role} | {row['status']} | {row['gains']} | "
            f"{', '.join(row['declines']) or '—'} | {', '.join(row['risks']) or '—'} |"
        )
    return "\n".join(lines) + "\n"


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan", action="store_true")
    mode.add_argument("--live", type=Path)
    mode.add_argument("--check", type=Path)
    parser.add_argument("--from-run", type=Path, help="Replay an existing full matrix")
    parser.add_argument(
        "--out", type=Path, help="New directory for offline draft previews"
    )
    parser.add_argument("--max-roles", type=int, default=83)
    parser.add_argument("--max-calls", type=int, default=0)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    if not args.live and (args.max_calls or args.resume):
        parser.error("Only --live accepts --resume or a call budget")
    if args.out and not args.plan:
        parser.error("--out requires --plan")
    if args.plan:
        prior = gate.export(args.from_run) if args.from_run else None
        reference = decode(gate.BASELINE.read_bytes())
        preview = plan(reference, args.max_roles, prior)
        if args.out:
            proposal = selection(prior or reference, args.max_roles)
            args.out.mkdir(mode=0o700)
            save(args.out, "plan.json", preview)
            save(args.out, "drafts.json", proposal)
        print(encoded(preview).decode())
        return
    result = evaluate(
        args.live or args.check,
        live=bool(args.live),
        resume=args.resume,
        limit=args.max_calls,
        maximum=args.max_roles,
        from_run=args.from_run,
    )
    print(summary(result))
    if result["initial"]["status"] == "review" or (
        result["retest"] and result["retest"]["control_failures"]
    ):
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except (Problem, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        sys.exit(getattr(exc, "code", "INVALID_SPECIALIST_CYCLE"))
