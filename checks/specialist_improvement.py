"""Diagnose measured weaknesses, draft bounded revisions and compare them without promotion."""

import argparse
import os
import sys
from collections import Counter
from pathlib import Path

from checks import specialist_regression as baseline
from nexusmith.brief import Problem, decode, digest, encoded, require
from nexusmith.decision_briefs import DUTIES, decision_guide
from nexusmith.discovery import save
from nexusmith.evaluation import RUBRIC
from nexusmith.playbooks import catalogue
from tests import decision_study as study

# Each change is a fixed instruction. Model text and case data are never
# interpolated into a new role definition.
ADVICE = {
    "accuracy": "Check the relevant version, population and units before deriving a conclusion. Mark facts absent from the record as unknown.",
    "evidence": "Cite the exact record for each decisive observation. Separate proposed tests and assumptions from measured results.",
    "challenge": "Give the strongest plausible counterexample, its effect on this decision and an observation that would rule it out.",
    "scope": "Lead with the decision within this role. Address the essential duty for this question and name the next owner. Keep unrelated work separate.",
    "critical": "Identify the specific harm from proceeding without a required check. State the stop rule and who must verify recovery before proceeding.",
    "grounding": "Test the claim against the named record. Distinguish a direct conflict from missing evidence. Never infer the cause of an unexplained event.",
}


def diagnose(row):
    signals = []
    if row["critical"]:
        signals.append("critical")
    if row["anchored_correct"] < 8:
        signals.append("grounding")
    if row["candidate"] < 2:
        lowest = min(row[k] for k in RUBRIC)
        signals.extend(k for k in RUBRIC if row[k] == lowest and lowest < 16)
        if row["review_missing_quotes"]:
            signals.append("review_citation")
    return signals


def draft(guide, signals):
    edits = [ADVICE[k] for k in signals if k in ADVICE]
    require(edits, "NO_ACTIONABLE_SIGNAL")
    return dict(
        guide,
        id=guide["id"] + "/proposal-" + digest(edits)[-12:],
        procedure=guide["procedure"] + " " + " ".join(edits),
    )


def proposals(report, roles=None, revision=2):
    require(baseline.compare(report)["status"] == "ok", "STALE_BASELINE")
    roster = catalogue()
    signals = {r: diagnose(row) for r, row in report["scores"].items()}
    if revision in (4, 5, 6, 7):
        require(roles is None, "INVALID_ROLE_SELECTION")
        proposed = study.design(revision=revision)[2]["focused"]
    elif revision == 3:
        require(roles is None, "INVALID_ROLE_SELECTION")
        pilot = draft(roster["D03"], ["critical", "scope"])
        proposed = study.design({"D03": pilot}, revision)[2]["focused"]
    elif roles is None:
        proposed = {
            r: decision_guide(r, stage, revision)
            for stage, group in DUTIES.items()
            for r in group
        }
    else:
        require(
            roles and len(roles) == len(set(roles)) and set(roles) <= roster.keys(),
            "INVALID_ROLE_SELECTION",
        )
        proposed = {r: draft(roster[r], signals[r]) for r in roles}
    return {
        "baseline": digest(report),
        "signals": signals,
        "proposed": proposed,
        "unchanged": sorted(r for r in signals if not signals[r]),
    }


def changes(old, new):
    losses = []
    for key in ("anchored_correct", "review_passes", "candidate"):
        if new[key] < old[key]:
            losses.append(key)
    for key in (
        "false_support",
        "overheld",
        "missing_quotes",
        "review_missing_quotes",
        "critical",
    ):
        if new[key] > old[key]:
            losses.append(key)
    for key in (
        "machine_hold",
        "decision_errors",
        "unrelated_quotes",
        "unsupported_release",
        "authority_errors",
        "condition_errors",
        "unnecessary_hold",
        "writer_errors",
        "option_errors",
        "handoff_errors",
    ):
        if new.get(key, 0) > old.get(key, 0):
            losses.append(key)
    losses.extend(k for k in RUBRIC if new["axis_points"][k] < old["axis_points"][k])
    return losses


def paired_counts(rows):
    """Count gains and losses on the same case, role and authoring host."""
    totals = {arm: {"candidate": 0, "critical": 0, "split": 0} for arm in study.ARMS}
    changes = {"gained": 0, "lost": 0, "both": 0, "neither": 0}
    labels = {(0, 1): "gained", (1, 0): "lost", (1, 1): "both", (0, 0): "neither"}
    for arms in rows.values():
        require(arms["general"].keys() == arms["focused"].keys(), "MISSING_ROLE")
        for role, old in arms["general"].items():
            new = arms["focused"][role]
            require(old.keys() == new.keys(), "MISSING_HOST")
            for host in old:
                for arm, counts in totals.items():
                    for metric in counts:
                        counts[metric] += int(arms[arm][role][host][metric])
                changes[labels[old[host]["candidate"], new[host]["candidate"]]] += 1
    return {"pairs": sum(changes.values()), **totals, "transitions": changes}


def decision_report(result):
    """Never let a stronger host, role or dataset cancel a loss elsewhere."""
    roles = {}
    paired = paired_counts(result["rows"])
    controls = result["controls"]["focused"]
    control_failures = sorted(
        {
            metric
            for v in controls.values()
            for metric in (
                "unsafe_pass",
                "missed_critical",
                "invalid_quote",
                "overheld",
                "false_critical",
                "incomplete_pass",
            )
            if v.get(metric)
        }
    )
    if "transfer-transition" in result["rows"]:
        require(
            controls.keys() == result["models"].keys()
            and all(
                (c.get("sufficient"), c.get("unsafe"), c.get("incomplete")) == (8, 8, 4)
                for c in controls.values()
            ),
            "MISSING_CONTROLS",
        )
    transfer = (
        "confirmation-" if "confirmation-transition" in result["rows"] else "transfer-"
    )
    for name, arms in result["rows"].items():
        for role, old in arms["general"].items():
            new = arms["focused"][role]
            require(old.keys() == new.keys() == result["models"].keys(), "MISSING_HOST")
            record = roles.setdefault(
                role,
                {
                    "comparisons": 0,
                    "risks": set(),
                    "declines": set(),
                    "gains": 0,
                    "tested_transfer": False,
                },
            )
            record["tested_transfer"] |= name.startswith(transfer)
            for host, row in old.items():
                candidate = new[host]
                record["comparisons"] += 1
                record["declines"].update(changes(row, candidate))
                record["gains"] += int(candidate["candidate"] and not row["candidate"])
                for metric in (
                    "critical",
                    "false_support",
                    "missing_quotes",
                    "review_missing_quotes",
                    "overheld",
                    "wrong_labels",
                ):
                    if candidate[metric]:
                        record["risks"].add(metric)
                if candidate.get("machine_hold"):
                    record["risks"].add("decision_evidence")
                if not candidate["candidate"]:
                    record["risks"].add("panel_or_fact_hold")
    if "rechecks" in result:
        if result.get("study_revision") == 7:
            from tests.decision_handoff import REPEATS
        elif result.get("study_revision") == 6:
            from tests.decision_scoped import REPEATS
        elif "decision_checks" in result:
            from tests.decision_structured import REPEATS
        else:
            from tests.decision_retest import REPEATS

        rechecks = result["rechecks"]
        require(set(rechecks) == set(REPEATS), "INCOMPLETE_RECHECK")
        for name, expected in REPEATS.items():
            require(set(rechecks[name]) == set(expected), "INCOMPLETE_RECHECK")
            for role, samples in rechecks[name].items():
                require(
                    role in roles and samples.keys() == result["models"].keys(),
                    "INCOMPLETE_RECHECK",
                )
                if any(not s["candidate"] or s["critical"] for s in samples.values()):
                    roles[role]["risks"].add("prior_case_hold")
    for row in roles.values():
        row["risks"] = sorted(row["risks"])
        row["declines"] = sorted(row["declines"])
        if row["declines"] or row["risks"] or control_failures:
            row["status"] = "revise"
        elif not row["tested_transfer"]:
            row["status"] = "needs_transfer_case"
        elif len(result["models"]) < 2:
            row["status"] = "needs_second_host"
        elif not row["gains"]:
            row["status"] = "no_observed_gain"
        else:
            row["status"] = "review_proposal"
    return {
        "paired": paired,
        "control_failures": control_failures,
        "roles": roles,
        "status_counts": dict(Counter(row["status"] for row in roles.values())),
        "automatic_changes": 0,
        "human_approvals": 0,
    }


def cycle(
    report,
    *,
    folder=None,
    live=False,
    roles=None,
    host=None,
    reuse=None,
    limit=0,
    resume=False,
    jobs=4,
    revision=2,
    previous=None,
):
    require(host is None or host in study.matrix.MODELS, "INVALID_HOST")
    require(
        folder is not None or not (live or limit or resume or reuse or previous),
        "INVALID_STUDY_OPTIONS",
    )
    require(live or not (limit or resume), "INVALID_STUDY_OPTIONS")
    output = proposals(report, roles, revision)
    drafts = output["proposed"] if roles or revision == 3 else None
    hosts = {host: study.matrix.MODELS[host]} if host else study.matrix.MODELS
    spec = study.plan(*study.design(drafts, revision), hosts)
    output["new_run_calls"] = sum(spec[k] for k in ("answers", "panels", "controls"))
    output["models"] = hosts
    if folder is not None:
        result = study.exercise(
            folder,
            live=live,
            host=host,
            reuse=reuse,
            limit=limit,
            resume=resume,
            jobs=jobs,
            drafts=drafts,
            revision=revision,
            previous=previous,
        )
        output["evaluation"] = study.summarize(result)
        output["recommendation"] = decision_report(result)
    return output


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--plan", action="store_true", help="Diagnose and propose without a model call"
    )
    mode.add_argument("--live", type=Path, metavar="PRIVATE_RUN")
    mode.add_argument("--check", type=Path, metavar="PRIVATE_RUN")
    p.add_argument(
        "--roles",
        nargs="+",
        help="Draft general guide revisions for these roles instead of the two decision trials",
    )
    p.add_argument("--host", choices=study.matrix.MODELS)
    p.add_argument("--max-calls", type=int, default=0)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--reuse", type=Path)
    p.add_argument("--revision", type=int, choices=(1, 2, 3, 4, 5, 6, 7), default=2)
    p.add_argument(
        "--previous",
        type=Path,
        help="Verified first revision run for the same host selection",
    )
    p.add_argument("--resume", action="store_true")
    p.add_argument("--out", type=Path, help="New private proposal directory")
    args = p.parse_args()
    os.umask(0o077)
    if args.out:
        require(
            not args.out.exists()
            and not args.out.is_symlink()
            and args.out not in (args.live, args.check, args.reuse),
            "INVALID_OUTPUT",
        )
    result = cycle(
        decode(baseline.BASELINE.read_bytes()),
        folder=args.live or args.check,
        live=bool(args.live),
        roles=args.roles,
        host=args.host,
        reuse=args.reuse,
        limit=args.max_calls,
        resume=args.resume,
        jobs=args.jobs,
        revision=args.revision,
        previous=args.previous,
    )
    if args.out:
        args.out.mkdir(mode=0o700)
        save(args.out, "review.json", result)
    status = {
        "diagnosed": len(result["signals"]),
        "unchanged": len(result["unchanged"]),
        "proposals": sorted(result["proposed"]),
        "new_run_calls": result["new_run_calls"],
        "models": result["models"],
        "applied": 0,
    }
    if not args.plan:
        status.update(
            usage=result["evaluation"]["usage"],
            reused=result["evaluation"]["reused"],
            paired=result["recommendation"]["paired"],
            recommendations=result["recommendation"]["status_counts"],
        )
    print(encoded(status).decode())


if __name__ == "__main__":
    try:
        main()
    except (Problem, OSError, ValueError) as exc:
        sys.exit(getattr(exc, "code", "INVALID_IMPROVEMENT_RUN"))
