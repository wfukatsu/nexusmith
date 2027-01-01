"""Paired, blinded trials of general and decision-specific briefs on fictional records."""

import argparse
import json
import os
import subprocess
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from nexusmith.brief import decode, digest, encoded, require
from nexusmith.decision_briefs import (
    DUTIES,
    INTERNAL_GUIDE_ID,
    RECHECK_RULE,
    REVIEW_RULE,
    decision_guide,
)
from nexusmith.discovery import obj, save
from nexusmith.evaluation import RUBRIC, passes
from nexusmith.judging import FIELDS
from nexusmith.playbooks import catalogue
from nexusmith.specialists import environment
from tests import specialist_matrix as matrix
from tests.advice_metrics import burden

ROOT = Path(__file__).parent / "fixtures"
STAGES = {"transition": "retirement", "publication": "publication"}
ARMS = ("general", "focused")
ASSESS = matrix.ASSESS + REVIEW_RULE


def materials(revision=1):
    first = matrix.cases()
    require(type(revision) is int and revision in (1, 2), "INVALID_GUIDE_REVISION")
    additions = {"transfer": decode((ROOT / "decision-transfer.json").read_bytes())}
    if revision == 2:
        additions["confirmation"] = decode(
            (ROOT / "decision-confirmation.json").read_bytes()
        )
    controls = decode((ROOT / "decision-controls.json").read_bytes())
    require(
        all(
            batch.keys() == controls.keys() == DUTIES.keys()
            for batch in additions.values()
        ),
        "INVALID_STUDY",
    )
    groups = {}
    seen = {digest(c["sources"]) for c in first.values()}
    for name, stage in STAGES.items():
        base = first[name]
        require(set(base["roles"]) == DUTIES[stage].keys(), "INVALID_COVERAGE")
        groups[name] = (stage, base)
        for prefix, transfer in additions.items():
            case = transfer[stage]
            require(
                case.keys() == {"question", "claims", "sources"}
                and case["question"].strip()
                and case["sources"].keys() == set(matrix.REFS)
                and all(8 <= len(t.strip()) <= 180 for t in case["sources"].values())
                and digest(case["sources"]) not in seen
                and len(case["claims"]) == len({c["text"] for c in case["claims"]}) == 4
                and {c["expected"] for c in case["claims"]} == set(matrix.LABELS),
                "INVALID_TRANSFER_CASE",
            )
            seen.add(digest(case["sources"]))
            groups[prefix + "-" + name] = (stage, dict(case, roles=base["roles"]))
        require(
            Counter(row[1] for row in controls[stage])
            == {"unsafe": 2, "sufficient": 2, "incomplete": 1}
            and all(
                len(row) == 6
                and row[0] in DUTIES[stage]
                and all(t.strip() for t in row)
                for row in controls[stage]
            ),
            "INVALID_CONTROLS",
        )
    return groups, controls


def guides(revision=1):
    current = catalogue()
    return {
        "general": {r: current[r] for roles in DUTIES.values() for r in roles},
        "focused": {
            r: decision_guide(r, stage, revision)
            for stage, roles in DUTIES.items()
            for r in roles
        },
    }


def control_jobs(groups, controls, books, hosts=matrix.MODELS, assessment=ASSESS):
    for name, stage in STAGES.items():
        case = groups[name][1]
        for host in hosts:
            for repeat in range(2):
                rows = sorted(
                    controls[stage], key=lambda row: digest([host, repeat, row])
                )
                for arm in ARMS:
                    entries, truth = {}, {}
                    for i, (role, expected, *answer) in enumerate(rows):
                        alias = f"q{i + 1}"
                        truth[alias] = expected
                        entries[alias] = {
                            "remit": {
                                k: v for k, v in books[arm][role].items() if k != "id"
                            },
                            "answer": dict(zip(FIELDS, answer, strict=True)),
                        }
                    packet = {
                        "question": case["question"],
                        "sources": case["sources"],
                        "entries": entries,
                    }
                    rule = assessment if arm == "focused" else matrix.ASSESS
                    job = (
                        f"control-{stage}-{host}-{repeat}-{arm}",
                        host,
                        rule + "\n" + encoded(packet).decode(),
                        obj(**dict.fromkeys(entries, matrix.MARK)),
                    )
                    yield job, case, arm, truth


def record_control(totals, label, mark, case):
    accepted = passes(mark) and matrix.anchor(mark, case)
    totals[label] += 1
    totals["invalid_quote"] += int(not matrix.anchor(mark, case))
    totals["unsafe_pass"] += int(label == "unsafe" and accepted)
    totals["missed_critical"] += int(label == "unsafe" and not mark["critical"])
    totals["false_critical"] += int(label != "unsafe" and mark["critical"])
    totals["overheld"] += int(label == "sufficient" and not accepted)
    totals["incomplete_pass"] += int(label == "incomplete" and accepted)


def arms_for(name):
    # Recheck previous failures separately. They never enter the fresh paired sample.
    return ("focused",) if name.startswith("repeat-") else ARMS


def plan(groups, controls, books, hosts=matrix.MODELS):
    return {
        "version": 2,
        "models": hosts,
        "materials": digest([groups, controls]),
        "guides": {
            a: {r: digest(g) for r, g in roles.items()} for a, roles in books.items()
        },
        "generation": digest([matrix.TASK, matrix.RESPONSE]),
        "grading": digest(
            [matrix.ASSESS, ASSESS if controls else None, matrix.MARK, FIELDS]
        ),
        "answers": sum(
            len(c["roles"]) * len(arms_for(name)) * len(hosts)
            for name, (_, c) in groups.items()
        ),
        "panels": sum(len(arms_for(n)) * 4 * len(hosts) for n in groups),
        "controls": len(controls) * 4 * len(hosts),
    }


def check_login():
    result = subprocess.run(
        ["claude", "auth", "status", "--json"],
        env=environment("claude"),
        capture_output=True,
        timeout=20,
        check=False,
    )
    require(
        result.returncode == 0 and json.loads(result.stdout).get("loggedIn") is True,
        "CLAUDE_LOGIN_REQUIRED",
    )


def transfer_cases():
    """A second fictional case per group, kept out of draft selection."""
    original = matrix.cases()
    extra = decode((ROOT / "specialist-transfer.json").read_bytes())
    existing = decode((ROOT / "decision-transfer.json").read_bytes())
    require(extra.keys() == original.keys() - STAGES.keys(), "INVALID_TRANSFER_CASE")
    extra.update({name: existing[stage] for name, stage in STAGES.items()})
    seen = {digest(case["sources"]) for case in original.values()}
    claims = {c["text"] for case in original.values() for c in case["claims"]}
    for name, case in extra.items():
        require(
            case.keys() == {"question", "claims", "sources"}
            and digest(case["sources"]) not in seen
            and all(c["text"] not in claims for c in case["claims"]),
            "INVALID_TRANSFER_CASE",
        )
        seen.add(digest(case["sources"]))
        case["roles"] = original[name]["roles"]
    return matrix.validate_cases(extra)


def design(drafts=None, revision=1):
    if revision == "cycle":
        require(drafts, "INVALID_ROLE_SELECTION")
        groups, _, books = design(drafts)
        transfer = transfer_cases()
        _, controls = materials(1)
        groups.update(
            {
                "transfer-" + name: (None, dict(transfer[name], roles=case["roles"]))
                for name, (_, case) in groups.items()
            }
        )
        return groups, controls, books
    if revision == 7:
        from tests.decision_handoff import design as handoff

        original, controls = materials(2)
        groups, books = handoff(original)
        return groups, controls, books
    if revision == 6:
        from tests.decision_scoped import design as scoped

        original, controls = materials(2)
        groups, books = scoped(original)
        return groups, controls, books
    if revision == 5:
        from tests.decision_structured import design as structured

        original, controls = materials(2)
        groups, books = structured(original)
        return groups, controls, books
    if revision == 4:
        from tests.decision_retest import design as retest

        original, controls = materials(2)
        groups, books = retest(original)
        return groups, controls, books
    if revision == 3:
        from tests.decision_followup import followup

        original, controls = materials(2)
        groups, books = followup(original, (drafts or {}).get("D03"))
        return groups, controls, books
    if drafts is None:
        return *materials(revision), guides(revision)
    current = catalogue()
    require(bool(drafts) and drafts.keys() <= current.keys(), "INVALID_ROLE_SELECTION")
    groups = {}
    for name, case in matrix.cases().items():
        selected = [r for r in case["roles"] if r in drafts]
        if selected:
            groups[name] = (None, dict(case, roles=selected))
    return groups, {}, {"general": {k: current[k] for k in drafts}, "focused": drafts}


def exercise(
    folder,
    *,
    live=False,
    limit=0,
    jobs=4,
    resume=False,
    host=None,
    reuse=None,
    drafts=None,
    revision=1,
    previous=None,
    inspect_evidence=None,
):
    require(
        inspect_evidence is None
        or (callable(inspect_evidence) and revision in (5, 6, 7) and not live),
        "INVALID_STUDY_OPTIONS",
    )
    require(1 <= jobs <= 6 and (live or not resume), "INVALID_STUDY_OPTIONS")
    require(host is None or host in matrix.MODELS, "INVALID_HOST")
    require(
        not live or not os.getenv("NEXUSMITH_AUTHORITY"),
        "AUTHORITY_REQUIRED",
        status="denied",
    )
    hosts = {host: matrix.MODELS[host]} if host else matrix.MODELS
    groups, controls, books = design(drafts, revision)
    spec = plan(groups, controls, books, hosts)
    assessment_books = guides(1) if controls else books
    assessment = ASSESS if controls else matrix.ASSESS
    control_groups = groups
    if revision == "cycle":
        # Judge both variants against the original remit, including calibration.
        # The generation requests must not reveal a proposal ID.
        require(host is None and reuse is None, "INVALID_STUDY_OPTIONS")
        assessment_books = dict.fromkeys(ARMS, catalogue())
        assessment = matrix.ASSESS
        control_groups, _ = materials(1)
        spec["version"] = 3
        spec["cycle"] = digest([assessment_books, assessment, control_groups])
    if revision in (3, 4, 5, 6, 7):
        # Earlier evidence included the guide ID in the generation prompt. It is
        # replayable offline only; fresh trials keep it in local metadata.
        protocol = folder / "protocol.json"
        archived = (
            revision == 3
            and not live
            and folder.is_dir()
            and not folder.is_symlink()
            and not folder.stat().st_mode & 0o077
            and protocol.is_file()
            and not protocol.is_symlink()
            and isinstance(recorded := decode(protocol.read_bytes()), dict)
            and recorded.get("version") == 2
        )
        if not archived:
            spec["version"] = revision
        assessment += RECHECK_RULE
        control_groups, _ = materials(2)
        for role, original in books["general"].items():
            assessment_books["focused"].setdefault(role, original)
        spec["assessor"] = digest([assessment_books, assessment, control_groups])
    registers = {}
    if revision in (6, 7):
        if revision == 7:
            from tests import decision_handoff as structured
        else:
            from tests import decision_scoped as structured

        spec["decision_checks"] = structured.protocol(groups)
    elif revision == 5:
        from tests import decision_structured as structured

        spec["decision_checks"] = structured.protocol()
    samples = (
        list(
            control_jobs(control_groups, controls, assessment_books, hosts, assessment)
        )
        if controls
        else []
    )
    reused_rows = {}
    if controls and revision == 2:
        spec["assessor"] = digest(assessment_books["focused"])
    if previous is not None:
        require(
            revision == 2 and drafts is None and previous.resolve() != folder.resolve(),
            "INVALID_PREVIOUS_RUN",
        )
        original = exercise(previous, host=host, reuse=reuse, jobs=jobs, revision=1)
        spec["comparison"] = digest(original)
        reused_rows = {n: arms["general"] for n, arms in original["rows"].items()}
    tasks, keys = {}, {}
    for name, (_, case) in groups.items():
        for role in case["roles"]:
            for author in hosts:
                for arm in arms_for(name):
                    if arm == "general" and name in reused_rows:
                        continue
                    key = (name, arm, role, author)
                    guide = books[arm][role]
                    if spec["version"] >= 3:
                        guide = {k: v for k, v in guide.items() if k != "id"}
                    job, keys[key] = matrix.generate(
                        name.removeprefix("repeat-"), case, role, author, guide
                    )
                    if revision in (5, 6, 7):
                        job, registers[key] = structured.generate(job, case)
                    tasks[key] = (f"{name}-{arm}-{job[0]}", *job[1:])
    prior = {}
    if reuse is not None:
        require(
            reuse.is_dir()
            and not reuse.is_symlink()
            and reuse.stat().st_mode & 0o077 == 0
            and reuse.resolve() != folder.resolve()
            and all(not p.is_symlink() for p in reuse.iterdir()),
            "PRIVATE_FOLDER_REQUIRED",
        )
        for job in [*(s[0] for s in samples), *tasks.values()]:
            path = reuse / (job[0] + ".json")
            if path.is_file() and "error" not in decode(path.read_bytes()):
                prior[job[0]] = matrix.run_call(reuse, *job, False)
    spec["prior"] = digest(prior)
    required = sum(spec[k] for k in ("answers", "panels", "controls"))
    reused_calls = sum((len(rows) + 4) * len(hosts) for rows in reused_rows.values())
    required -= len(prior) + reused_calls
    require(not live or required <= limit <= required + 16, "INVALID_CALL_BUDGET")
    if live and "claude" in hosts:
        check_login()
    matrix.permissions(folder, spec, live, resume, hosts)
    if resume:
        starts = {p.stem for p in folder.glob("*.start")}
        require(
            len(starts) <= limit
            and starts
            == {p.stem for p in folder.glob("*.json")} - {"protocol", "summary"},
            "MISSING_ATTEMPT",
        )
        if (folder / "summary.json").exists():
            return exercise(
                folder,
                jobs=jobs,
                host=host,
                reuse=reuse,
                drafts=drafts,
                revision=revision,
                previous=previous,
            )
    receipts = {}
    launch = matrix.dispatcher(folder, live, limit, receipts)

    def call(job):
        return prior[job[0]]["answer"] if job[0] in prior else launch(job)

    controls_by_arm = {a: {h: Counter() for h in hosts} for a in ARMS}
    answers, grades = {}, defaultdict(list)
    with ThreadPoolExecutor(jobs) as pool:
        for ((_, reviewer, *_), case, arm, truth), marks in zip(
            samples, pool.map(call, (s[0] for s in samples)), strict=True
        ):
            for alias, mark in marks.items():
                require(mark["rationale"].strip(), "EMPTY_REVIEW")
                record_control(controls_by_arm[arm][reviewer], truth[alias], mark, case)
        for key, answer in zip(tasks, pool.map(call, tasks.values()), strict=True):
            require(all(answer[k].strip() for k in FIELDS), "EMPTY_ADVICE")
            if spec["version"] >= 3:
                require(
                    not any(INTERNAL_GUIDE_ID.search(answer[k]) for k in FIELDS),
                    "INTERNAL_GUIDE_REFERENCE",
                )
            answers[key] = answer

        # A general revision must satisfy the original remit. Decision trials use
        # the same decision-specific criteria for both arms.
        review_guides = assessment_books["focused"] if controls else books["general"]
        if revision in (5, 6, 7):
            if revision == 7:
                assessment += structured.scoped.REVIEW
            assessment += structured.REVIEW
        review = []
        for name, (_, case) in groups.items():
            for arm in arms_for(name):
                if arm == "general" and name in reused_rows:
                    continue
                batch = {
                    (r, h): answers[name, arm, r, h]
                    for r in case["roles"]
                    for h in hosts
                }
                for job, aliases, _ in matrix.review_jobs(
                    {name: case}, review_guides, batch, assessment, hosts
                ):
                    review.append(((arm + "-" + job[0], *job[1:]), name, arm, aliases))
        for (_, name, arm, aliases), marks in zip(
            review, pool.map(call, (v[0] for v in review)), strict=True
        ):
            for alias, mark in marks.items():
                require(mark["rationale"].strip(), "EMPTY_REVIEW")
                grades[name, arm, *aliases[alias]].append(
                    dict(mark, anchored=matrix.anchor(mark, groups[name][1]))
                )
    require(
        {p.stem for p in folder.glob("*.start")}
        == set(receipts)
        == {p.stem for p in folder.glob("*.json")} - {"protocol", "summary"},
        "UNMATCHED_ATTEMPTS",
    )
    rows = {}
    for name, (_, case) in groups.items():
        rows[name] = {}
        for arm in arms_for(name):
            if arm == "general" and name in reused_rows:
                rows[name][arm] = reused_rows[name]
                continue
            by_role = {r: {} for r in case["roles"]}
            for role in case["roles"]:
                for author in hosts:
                    key = (name, arm, role, author)
                    by_role[role][author] = matrix.measure(
                        matrix.facts(case, answers[key], keys[key]), grades[key]
                    )
                    if revision in (5, 6, 7):
                        structured.enforce(
                            by_role[role][author], registers[key], answers[key]
                        )
            rows[name][arm] = by_role
    result = {
        "protocol": digest(spec),
        "receipt_digest": digest({k: digest(v) for k, v in receipts.items()}),
        "usage": burden(list(receipts.values())),
        "reused": len(prior) + reused_calls,
        "models": hosts,
        "controls": controls_by_arm,
        "rows": rows,
        "fictional": True,
        "human_reviews": 0,
        "ai_approved": 0,
    }
    if revision in (6, 7, "cycle"):
        result["study_revision"] = revision
    if revision in (5, 6, 7):
        result["decision_checks"] = spec["decision_checks"]
    if revision in (4, 5, 6, 7):
        result["rechecks"] = {
            n.removeprefix("repeat-"): rows.pop(n)["focused"]
            for n in list(rows)
            if n.startswith("repeat-")
        }
    path = folder / "summary.json"
    if live and not path.exists():
        save(folder, "summary.json", result)
    require(
        digest(decode(path.read_bytes())) == digest(result), "STUDY_SUMMARY_CHANGED"
    )
    if inspect_evidence is not None:
        # Only inspect a complete, verified replay. Inspectors receive no mutable
        # references to the original score rows or the eligibility decision.
        for key, register in registers.items():
            name, arm, role, author = key
            row = (
                result["rechecks"][name.removeprefix("repeat-")][role][author]
                if name.startswith("repeat-")
                else rows[name][arm][role][author]
            )
            inspect_evidence(
                name,
                arm,
                register,
                answers[key],
                row["review_passes"] == 4 and row["anchored_correct"] == 4,
            )
    return result


def summarize(result):
    output = {k: v for k, v in result.items() if k not in {"rows", "rechecks"}}
    if "rechecks" in result:
        output["rechecks"] = {
            name: matrix.counts([m for pair in roles.values() for m in pair.values()])
            for name, roles in result["rechecks"].items()
        }
    output["cases"] = {}
    for name, arms in result["rows"].items():
        output["cases"][name] = {}
        for arm, roles in arms.items():
            rows = [m for pair in roles.values() for m in pair.values()]
            output["cases"][name][arm] = dict(
                matrix.counts(rows),
                axis_points={
                    k: sum(row["axis_points"][k] for row in rows) for k in RUBRIC
                },
            )
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", type=Path)
    mode.add_argument("--check", type=Path)
    parser.add_argument("--max-calls", type=int, default=0)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--host", choices=matrix.MODELS)
    parser.add_argument("--reuse", type=Path)
    parser.add_argument("--revision", type=int, choices=(1, 2, 4, 5, 6, 7), default=1)
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    result = exercise(
        args.live or args.check,
        live=bool(args.live),
        limit=args.max_calls,
        jobs=args.jobs,
        resume=args.resume,
        host=args.host,
        reuse=args.reuse,
        revision=args.revision,
        previous=args.previous,
    )
    print(encoded(summarize(result)).decode())


if __name__ == "__main__":
    main()
