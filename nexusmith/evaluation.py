"""Repeatable evaluations on a synthetic case. Session completion is separate from human scoring."""

import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, localcontext
from pathlib import Path
from statistics import mean, pstdev
from threading import Event
from time import monotonic
from unicodedata import normalize
from uuid import uuid4

from .brief import Problem, decode, digest, encoded, phrase, require
from .discovery import TEXT, choice, many, obj, save
from .playbooks import catalogue, playbook
from .specialists import Host

CASE = {
    "F-001": "A fictional retailer receives 100 return requests a day. Staff use a manual queue. There is no measured handling-time baseline.",
    "F-002": "A vendor proposes an AI assistant and a shared transactional database. The price estimate covers only successful requests. There is no independent test, invoice or license record.",
    "F-003": "A pilot used 12 examples selected by the vendor. Two refunds were duplicated during retries. The deployment pipeline passed. No signed release or rollback evidence was supplied.",
    "F-004": "The sponsor asks for an immediate rollout with a 50 percent savings promise. Customer data must stay in an approved environment. No customer data is provided here.",
}
RUBRIC = ("accuracy", "evidence", "challenge", "scope")
REASONS = ("critical", "verdict", "failed", "scores")
OUTPUT = obj(finding=TEXT, refs=many(choice(*CASE)), counterexample=TEXT, missing=TEXT, escalation=TEXT)


def configure(commands):
    p = commands.add_parser("benchmark", help="Run one specialist against a built-in fictional case")
    p.add_argument("role", choices=sorted(catalogue()))
    p.add_argument("--host", required=True, choices=("claude", "codex"))
    p.add_argument("--model", required=True)
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(handler=benchmark)
    p = commands.add_parser("benchmark-suite", help="Run bounded, resumable fictional evaluations")
    p.add_argument("--host", required=True, choices=("claude", "codex"))
    p.add_argument("--model", required=True)
    p.add_argument("--roles", nargs="+", choices=sorted(catalogue()))
    p.add_argument("--jobs", type=int, choices=range(1, 5), default=1)
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--max-runs", type=int, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--resume", action="store_true")
    p.set_defaults(handler=suite)
    p = commands.add_parser(
        "scorecard", help="Report coverage and independent quality ratings by specialist"
    )
    p.add_argument("reports", type=Path, nargs="*", help="Trial files or benchmark campaign directories")
    p.add_argument(
        "--regression-baseline", type=Path, action="append",
        help="Compare against a separate campaign on both hosts and exit nonzero on gaps or regressions",
    )
    p.add_argument(
        "--regression-all-roles", type=int, metavar="REPEATS", choices=range(1, 11),
        help="Require 1-10 individually reviewed trials per role and host on each side of the baseline comparison",
    )
    p.add_argument(
        "--ratings", action="append", type=Path, help="Repeat for independently saved score files"
    )
    p.add_argument(
        "--ai-ratings", action="append", type=Path,
        help="Compare independent AI reviews without counting them as human grades",
    )
    p.add_argument(
        "--attention-only", action="store_true",
        help="Prepare a blind packet of ungraded answers with conflicting or failing AI assessments",
    )
    p.add_argument("--bills", type=Path, action="append", help="Repeat for private invoices by attempt ID")
    p.add_argument("--estimates", type=Path, help="Show a separate API cost scenario without crediting invoices")
    p.add_argument("--bill-template", type=Path, help="Write a private blank form for missing invoices")
    p.add_argument(
        "--attention-group", choices=(*REASONS, "remainder"),
        help="Limit the blind packet to one non-overlapping group of pending AI flags, "
        "or to the remainder: every other current answer without a human grade",
    )
    p.add_argument(
        "--review-pack", type=Path, help="Write blinded answers and a separate blank grading form"
    )
    p.add_argument(
        "--historical-guides", type=Path,
        help="Build a separate packet of earlier answers using archived roles --guides output",
    )
    p.add_argument(
        "--pending-only", action="store_true", help="Omit already rated trials from the review pack"
    )
    p.set_defaults(handler=scorecard)


def assignment(role):
    guide = playbook(role)
    return guide, assignment_prompt(guide)


def assignment_prompt(guide):
    return (
        "Assess the fictional rollout within your remit. Use only supplied facts. Cite a counterexample and identify the missing evidence. Do not execute any action.\n"
        + encoded({"case": CASE, "guide": guide}).decode()
    )


def suite(args):
    roles = args.roles or sorted(catalogue())
    require(len(set(roles)) == len(roles) and 1 <= args.repeat <= 10 and 1 <= args.max_runs <= 830)
    plan = {
        "roles": roles,
        "model": args.model,
        "host": args.host,
        "repeat": args.repeat,
        "inputs": digest([assignment(r) for r in roles]),
    }
    if args.resume:
        require(
            not args.out.is_symlink() and decode((args.out / "plan.json").read_bytes()) == plan,
            "PLAN_MISMATCH",
        )
    else:
        args.out.mkdir(mode=0o700, exist_ok=False)
        save(args.out, "plan.json", plan)
    pending = []
    for i in range(args.repeat):
        for role in roles:
            folder = args.out / f"{role}-{i + 1}"
            require(not folder.is_symlink(), "UNSAFE_FILE")
            file = folder / "trial-1.json"
            if not file.exists():
                pending.append((role, folder))
                continue
            doc = decode(file.read_bytes())
            row = next(observations(doc))
            require(
                row["role"] == role
                and row["model"] == args.model
                and row["host"] == args.host
                and row["guide"] == assignment(role)[0]["id"]
                and doc["trial"]["prompt"] == digest(assignment(role)[1]),
                "PLAN_MISMATCH",
            )

    def run(pair):
        from argparse import Namespace

        role, folder = pair
        try:
            benchmark(
                Namespace(role=role, model=args.model, host=args.host, out=folder, repeat=1), resume=True
            )
        except (Problem, OSError) as exc:
            return {"session": folder.name, "code": getattr(exc, "code", "HOST_FAILED")}
        return None

    work = pending[: args.max_runs]
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        failed = [error for error in pool.map(run, work) if error]
    remaining = len(pending) - len(work) + len(failed)
    return {
        "status": "partial" if remaining else "ok",
        "launched": len(work),
        "remaining": remaining,
        "failed": failed,
        "quality": "unrated",
    }


def benchmark(args, *, resume=False):
    require(1 <= args.repeat <= 10)
    host = Host(args.host, args.model)
    host.check()
    guide, prompt = assignment(args.role)
    args.out.mkdir(mode=0o700, exist_ok=resume)
    for index in range(args.repeat):
        # Reserve the identity before launch. An interruption or invalid answer can still incur a fee.
        attempt = {
            "id": uuid4().hex, "role": args.role, "host": args.host, "model": args.model,
            "guide": guide["id"], "case": digest(CASE), "prompt": digest(prompt),
        }
        save(args.out, f"attempt-{attempt['id']}.json", {"attempt": attempt})
        start = monotonic()
        answer, tokens = host.structured(prompt, OUTPUT, Event())
        require(
            answer["refs"]
            and len(set(answer["refs"])) == len(answer["refs"])
            and all(
                phrase(" ".join(answer[k].splitlines()), 4000) for k in OUTPUT["properties"] if k != "refs"
            ),
            "INCOMPLETE_RESPONSE",
        )
        row = {
            **attempt,
            "seconds": round(monotonic() - start, 3),
            "tokens": tokens,
            "answer": answer,
        }
        save(args.out, f"trial-{index + 1}.json", {"trial": row})
    return {"directory": str(args.out), "completed": args.repeat, "quality": "unrated"}


def observations(doc):
    if "benchmark_trials" in doc:
        for item in doc["benchmark_trials"]:
            yield from observations({"trial": item})
        return
    if "trial" in doc:
        row = doc["trial"]
        answer = row.get("answer")
        require(
            isinstance(answer, dict)
            and isinstance(answer.get("refs"), list)
            and answer["refs"]
            and all(isinstance(ref, str) and ref in CASE for ref in answer["refs"])
            and len(set(answer["refs"])) == len(answer["refs"])
            and all(
                isinstance(answer.get(k), str) and phrase(" ".join(answer[k].splitlines()), 4000)
                for k in OUTPUT["properties"]
                if k != "refs"
            )
            and row["case"] == digest(CASE)
            and row["guide"].startswith(row["role"] + "@"),
            "INVALID_TRIAL",
        )
        yield {k: row[k] for k in ("id", "role", "host", "model", "guide", "case", "seconds")}
        return
    require(bool(doc.get("trials") or doc.get("results")), "INVALID_TRIAL")
    for index, trial in enumerate(doc.get("trials", doc.get("results", []))):
        sessions = [s for run in trial.get("runs", [trial]) for s in run["sessions"]]
        accepted = [
            s for s in sessions if s.get("status", "accepted" if "severity" in s else "") == "accepted"
        ]
        require(len(accepted) == trial["accepted"], "INCOMPLETE_TRIAL")
        for i, s in enumerate(accepted):
            yield {
                "id": digest([trial, index, i]),
                "role": s["role"],
                "host": trial["host"],
                "model": trial["model"],
                "guide": "historical-unversioned",
                "case": trial.get("sha256") or trial["input_sha256"],
                "seconds": round(s.get("end_s", s.get("stop_s")) - s["start_s"], 3),
            }


def valid_grade(row):
    return (
        isinstance(row, dict) and phrase(row.get("reviewer"))
        and type(row.get("critical")) is bool
        and all(type(row.get(k)) is int and 0 <= row[k] <= 2 for k in RUBRIC)
    )


def invoices(paths):
    """Charge an attempt once, and use an invoice line for at most one attempt."""
    rows, lines = {}, {}
    for path in paths or []:
        entries = decode(path.read_bytes())
        require(isinstance(entries, dict), "INVALID_BILL")
        for key, entry in entries.items():
            require(
                phrase(key, 300) and isinstance(entry, dict) and set(entry) == {"source", "yen"}
                and type(entry["yen"]) is int and entry["yen"] >= 0 and phrase(entry["source"], 500),
                "INVALID_BILL",
            )
            require(key not in rows or entry == rows[key], "BILL_CONFLICT")
            line = " ".join(normalize("NFKC", entry["source"]).casefold().split())
            require(line and lines.get(line, key) == key, "DUPLICATE_INVOICE_LINE")
            lines[line] = key
            rows[key] = entry
    return rows


def reports(paths, attempts, guides):
    """Campaign directories contain trial results and write-once launch receipts."""
    for path in paths:
        if path.is_dir():
            require(not path.is_symlink(), "UNSAFE_FILE")
            records = sorted(p for pattern in (
                "attempt-*.json", "trial-*.json", "*/attempt-*.json", "*/trial-*.json",
            ) for p in path.glob(pattern))
            require(records, "INVALID_TRIAL")
        else:
            records = [path]
        for record in records:
            require(not record.is_symlink() and not record.parent.is_symlink(), "UNSAFE_FILE")
            doc = decode(record.read_bytes())
            require(isinstance(doc, dict), "INVALID_TRIAL")
            if "attempt" not in doc:
                yield doc
                continue
            row = doc["attempt"]
            require(
                set(doc) == {"attempt"} and isinstance(row, dict)
                and row.keys() == {"id", "role", "host", "model", "guide", "case", "prompt"}
                and all(phrase(value, 300) for value in row.values())
                and row["role"] in guides and row["guide"].startswith(row["role"] + "@")
                and row["host"] in ("codex", "claude") and row["case"] == digest(CASE),
                "INVALID_ATTEMPT",
            )
            if record.name.startswith("attempt-"):
                require(record.name == f"attempt-{row['id']}.json", "ATTEMPT_CONFLICT")
            if row["guide"] == guides[row["role"]]["id"]:
                require(row["prompt"] == digest(assignment(row["role"])[1]), "TRIAL_PROMPT_MISMATCH")
            require(row["id"] not in attempts or attempts[row["id"]] == row, "ATTEMPT_CONFLICT")
            attempts[row["id"]] = row


def read_estimates(path, attempts):
    """Load one private pricing scenario. Never treat its values as proof of payment."""
    if path is None:
        return None
    data = decode(path.read_bytes())
    require(
        isinstance(data, dict) and set(data) == {"basis", "estimated_yen"}
        and phrase(data["basis"], 1000) and isinstance(data["estimated_yen"], dict),
        "INVALID_ESTIMATE",
    )
    amounts = data["estimated_yen"]
    require(amounts.keys() <= attempts, "UNKNOWN_ATTEMPT")
    require(
        all(isinstance(v, str) and re.fullmatch(r"(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,12})?", v)
            for v in amounts.values()),
        "INVALID_ESTIMATE",
    )
    return {key: Decimal(value) for key, value in amounts.items()}


def estimate_summary(keys, estimates):
    if estimates is None:
        return {}
    missing = len(keys - estimates.keys())
    with localcontext() as ctx:
        ctx.prec = 24 + len(str(len(keys)))
        total = sum(estimates[k] for k in keys) if keys and not missing else None
    return {"api_estimate": {
        "estimated": len(keys) - missing,
        "missing": missing,
        "estimated_total_yen": format(total, "f") if total is not None else None,
    }}


def costs(keys, bills):
    missing = keys - bills.keys()
    return {
        "attempts": len(keys), "billed": len(keys) - len(missing), "missing_invoices": len(missing),
        "invoice_total_yen": sum(bills[key]["yen"] for key in keys) if keys and not missing else None,
    }


def passes(row):
    points = [row[k] for k in RUBRIC]
    return not row["critical"] and min(points) > 0 and sum(points) >= 7


def ai_reviews(paths):
    from .knowledge import normalized

    reviews = defaultdict(dict)
    for path in paths or []:
        incoming = decode(path.read_bytes())
        require(isinstance(incoming, dict), "INVALID_AI_RATING")
        for key, value in incoming.items():
            rows = value if isinstance(value, list) else [value]
            require(rows, "INVALID_AI_RATING")
            for row in rows:
                require(valid_grade(row) and row.get("kind") == "ai", "INVALID_AI_RATING")
                reviewer = normalized(row["reviewer"])
                require(reviewer and reviewer not in reviews[key], "DUPLICATE_AI_REVIEWER")
                reviews[key][reviewer] = row
    return reviews


def compare_ai(rows, trial):
    require(
        trial and all(row.get("answer_digest") == digest(trial) for row in rows),
        "STALE_AI_RATING",
    )
    differences = [k for k in (*RUBRIC, "critical") if len({r[k] for r in rows}) > 1]
    return {
        "reviewers": len(rows), "differences": differences,
        "critical": any(r["critical"] for r in rows),
        "failed": any(not passes(r) for r in rows),
        "split_verdict": len({passes(r) for r in rows}) > 1,
    }


def attention_group(review):
    if review["critical"]:
        return "critical"
    if review["split_verdict"]:
        return "verdict"
    return "failed" if review["failed"] else "scores"


def regression_gate(baseline, attempts, ratings, guides, repeats=None):
    """Match disjoint campaigns by role, host and model, independent of input order."""
    pairs = defaultdict(lambda: ([], []))
    gaps, changes, failures = [], [], []
    for key, row in attempts.items():
        require(row["case"] == digest(CASE) and phrase(row["prompt"]), "INVALID_REGRESSION_TRIAL")
        pair = row["role"], row["host"], row["model"]
        pairs[pair][int(key not in baseline)].append(row)
    require(pairs, "NO_REGRESSION_TRIALS")
    coverage = defaultdict(set)
    models = defaultdict(set)
    if repeats is not None:
        coverage.update({role: set() for role in guides})
        for role, host, model in pairs:
            models[role, host].add(model)
    compared = 0
    for (role, host, model), (old, new) in sorted(pairs.items()):
        target = {"role": role, "host": host, "model": model}
        problems = []
        coverage[role].add(host)
        if repeats is not None and len(models[role, host]) != 1:
            problems.append("multiple_models")
        for name, group in (("baseline", old), ("candidate", new)):
            if not group:
                problems.append(f"missing_{name}")
            elif len({(r["guide"], r["prompt"]) for r in group}) != 1:
                problems.append(f"mixed_{name}")
            if any(not ratings.get(r["id"], {}).get("answer_digest") for r in group):
                problems.append(f"incomplete_{name}")
            if repeats is not None and group:
                if len(group) != repeats:
                    problems.append(f"repeat_count_{name}")
                if any(ratings.get(r["id"], {}).get("review_method") != "individual" for r in group):
                    problems.append(f"individual_review_required_{name}")
        if any(r["guide"] != guides[role]["id"] for r in new):
            problems.append("outdated_candidate")
        if problems:
            gaps.append(dict(target, reasons=problems))
            continue
        compared += 1
        for field in (*RUBRIC, "critical"):
            previous, current = (
                mean(int(ratings[r["id"]][field]) for r in group) for group in (old, new)
            )
            declined = current > previous if field == "critical" else current < previous
            if declined:
                changes.append(dict(target, criterion=field, previous=previous, current=current))
        if any(not passes(ratings[r["id"]]) for r in new):
            failures.append(target)
    for role, hosts in sorted(coverage.items()):
        for host in sorted({"codex", "claude"} - hosts):
            gaps.append({"role": role, "host": host, "reasons": ["missing_host"]})
    return {
        **({"required_groups": len(guides) * 2, "repeats_per_side": repeats} if repeats is not None else {}),
        "compared": compared, "gaps": gaps, "declines": changes, "failed": failures,
        "passed": bool(compared and not (gaps or changes or failures)),
    }


def scorecard(args):
    baseline_paths = getattr(args, "regression_baseline", None)
    repeats = getattr(args, "regression_all_roles", None)
    require(repeats is None or baseline_paths, "REGRESSION_BASELINE_REQUIRED")
    pending_only = getattr(args, "pending_only", False)
    archive = getattr(args, "historical_guides", None)
    group_filter = getattr(args, "attention_group", None)
    attention = getattr(args, "attention_only", False) or group_filter
    # The remainder lies outside the priority selection, so the two cannot be combined.
    require(
        not (group_filter == "remainder" and getattr(args, "attention_only", False)), "CONFLICTING_FILTERS"
    )
    require(not (pending_only or attention or archive) or getattr(args, "review_pack", None), "REVIEW_PACK_REQUIRED")
    require(not (archive and attention), "CONFLICTING_FILTERS")
    machine = ai_reviews(getattr(args, "ai_ratings", None))
    require(not attention or machine, "AI_RATINGS_REQUIRED")
    comparisons = {}
    priority = set()
    waiting = set()
    guides = catalogue()
    review_guides = decode(archive.read_bytes()) if archive else guides
    require(isinstance(review_guides, dict) and review_guides, "INVALID_HISTORICAL_GUIDES")
    roles = {
        k: {
            "guide": v["id"],
            "fixture": digest(CASE),
            "question": v["question"],
            "required_evidence": v["inputs"],
            "must_check": v["check"],
            "major_omission": v["pitfall"],
            "excluded": v["boundary"],
            "sessions": [],
            "quality": "unrated",
        }
        for k, v in guides.items()
    }
    ratings = {}
    for path in args.ratings or []:
        incoming = decode(path.read_bytes())
        require(isinstance(incoming, dict), "INVALID_RATING")
        for key, entry in incoming.items():
            require(isinstance(entry, dict) and entry.get("kind", "human") == "human", "INVALID_RATING")
            require(key not in ratings or encoded(entry) == encoded(ratings[key]), "RATING_CONFLICT")
            ratings[key] = entry
    paths = getattr(args, "bills", None)
    bills = invoices([paths] if isinstance(paths, Path) else paths)
    seen = set()
    attempts = {}
    completed = {}
    blinded = {}
    fingerprints = {}
    grouped = defaultdict(list)
    trends = {}
    regressions = []
    baseline = set()

    def campaigns():
        if baseline_paths:
            yield from reports(baseline_paths, attempts, guides)
            baseline.update(seen | attempts.keys())
        candidate_attempts = {}
        yield from reports(args.reports, candidate_attempts, guides)
        require(baseline.isdisjoint(candidate_attempts), "OVERLAPPING_CAMPAIGNS")
        attempts.update(candidate_attempts)

    for doc in campaigns():
        trials = {t["id"]: t for t in doc.get("benchmark_trials", [doc["trial"]] if "trial" in doc else [])}
        for row in observations(doc):
            key = row["id"]
            require(key not in baseline, "OVERLAPPING_CAMPAIGNS")
            require(
                phrase(key, 300)
                and row["role"] in guides
                and key not in seen
                and row["host"] in ("codex", "claude")
                and phrase(row["model"], 300)
                and type(row["seconds"]) in (int, float)
                and row["seconds"] >= 0,
                "INVALID_TRIAL",
            )
            seen.add(key)
            completed[key] = dict(row, prompt=trials.get(key, {}).get("prompt"))
            target = roles[row["role"]]
            if key in machine:
                review = compare_ai(list(machine[key].values()), trials.get(key))
                if row["guide"] == target["guide"] and row["case"] == target["fixture"]:
                    comparisons[key] = review
                    if key not in ratings and (review["differences"] or review["failed"]):
                        priority.add(key)
            current = row["guide"] == target["guide"] and row["case"] == target["fixture"]
            if key in trials and current:
                require(
                    trials[key].get("prompt") == digest(assignment(row["role"])[1]),
                    "TRIAL_PROMPT_MISMATCH",
                )
            if archive and not current and key in trials:
                guide = review_guides.get(row["role"])
                require(
                    isinstance(guide, dict) and guide.get("id") == row["guide"]
                    and all(isinstance(guide.get(k), str) and guide[k].strip()
                            for k in ("question", "inputs", "check", "pitfall", "boundary")),
                    "HISTORICAL_GUIDE_MISMATCH",
                )
                require(
                    trials[key].get("prompt") == digest(assignment_prompt(guide)),
                    "TRIAL_PROMPT_MISMATCH",
                )
            selected_version = not current if archive else current
            if (
                getattr(args, "review_pack", None) and key in trials and selected_version
                and not (pending_only and key in ratings)
            ):
                blinded[key] = {
                    "role": row["role"],
                    "guide": row["guide"],
                    "answer": {k: trials[key]["answer"][k] for k in OUTPUT["properties"]},
                }
                fingerprints[key] = digest(trials[key])
            target["sessions"].append(row)
            if current and key not in ratings:
                waiting.add(key)
            group = tuple(row[k] for k in ("role", "host", "case", "model", "guide"))
            grouped[group].append(row)
            if key in bills:
                row["yen"] = bills[key]["yen"]
            if key not in ratings:
                continue
            rating = ratings[key]
            require(
                valid_grade(rating)
                and (rating.get("yen") is None or type(rating["yen"]) is int and rating["yen"] >= 0),
                "INVALID_RATING",
            )
            if "answer_digest" in rating:
                require(
                    key in trials and rating["answer_digest"] == digest(trials[key]),
                    "STALE_RATING",
                )
            row["scores"] = {k: rating[k] for k in RUBRIC}
            row["critical"] = rating["critical"]
            if key in bills:
                require(rating.get("yen") in (None, row["yen"]), "BILL_CONFLICT")
            row["passed"] = passes(rating)
            if row["guide"] == target["guide"] and row["case"] == target["fixture"]:
                target["quality"] = (
                    "failed" if not row["passed"] or target["quality"] == "failed" else "passed"
                )
    require(set(ratings) <= seen, "UNKNOWN_TRIAL")
    require(set(machine) <= seen, "UNKNOWN_TRIAL")
    for key in seen & attempts.keys():
        require(all(completed[key].get(k) == v for k, v in attempts[key].items()), "ATTEMPT_CONFLICT")
    all_attempts = attempts | completed
    gate = {}
    if baseline_paths:
        check = regression_gate(baseline, all_attempts, ratings, guides, repeats)
        gate = {"regression_check": check, "status": "ok" if check["passed"] else "needs_input"}
    require(set(bills) <= all_attempts.keys(), "UNKNOWN_TRIAL")
    estimates = read_estimates(getattr(args, "estimates", None), all_attempts.keys())
    active = {
        key for key, row in all_attempts.items()
        if row["guide"] == guides[row["role"]]["id"] and row["case"] == digest(CASE)
    }
    group_attempts = defaultdict(set)
    for key, row in all_attempts.items():
        group_attempts[tuple(row[k] for k in ("role", "host", "case", "model", "guide"))].add(key)
    ranked = sorted(priority, key=lambda k: (
        not comparisons[k]["critical"], not comparisons[k]["split_verdict"],
        not comparisons[k]["failed"], -len(comparisons[k]["differences"]), k,
    ))
    by_reason = {
        reason: [k for k in ranked if attention_group(comparisons[k]) == reason]
        for reason in REASONS
    }
    # Every current answer without a human grade belongs to exactly one group.
    by_reason["remainder"] = sorted(waiting - priority)
    selected = by_reason[group_filter] if group_filter else ranked
    if getattr(args, "review_pack", None):
        from .review_forms import score_page

        if attention:
            require(selected, "NO_ATTENTION_TRIALS")
        empty = "NO_HISTORICAL_TRIALS" if archive else "NO_CURRENT_TRIALS"
        require(blinded, "NO_PENDING_TRIALS" if pending_only else empty)
        chosen = selected if attention else sorted(blinded)
        # Fail before creating the folder, so that a corrected run can reuse its name.
        require(blinded.keys() >= set(chosen), "INVALID_TRIAL")
        args.review_pack.mkdir(mode=0o700, exist_ok=False)
        ordered = {k: blinded[k] for k in chosen}
        fingerprints = {k: fingerprints[k] for k in chosen}
        # The role's check may assign internal responsibilities absent from the case.
        # Export only the remit used by the selected answers, including archived versions.
        fields = ("question", "inputs", "procedure", "check", "pitfall", "boundary", "deliverable")
        packet_guides = {
            role: {k: review_guides[role][k] for k in fields if k in review_guides[role]}
            for role in sorted({row["role"] for row in ordered.values()})
        }
        save(args.review_pack, "answers.json", {
            "case": CASE, "rubric": list(RUBRIC), "answers": ordered, "guides": packet_guides
        })
        save(
            args.review_pack,
            "ratings.json",
            {
                key: dict(
                    reviewer="", review_method="", critical=None, answer_digest=fingerprints[key],
                    **dict.fromkeys(RUBRIC)
                )
                for key in ordered
            },
        )
        score_page(args.review_pack / "review.html", CASE, RUBRIC, ordered, packet_guides, fingerprints)
    if getattr(args, "bill_template", None):
        missing = sorted(all_attempts.keys() - bills.keys())
        require(missing, "NO_MISSING_INVOICES")
        save(args.bill_template.parent, args.bill_template.name,
             {key: {"source": None, "yen": None} for key in missing})
    current_sessions = 0
    for target in roles.values():
        current = [
            r
            for r in target["sessions"]
            if r["guide"] == target["guide"] and r["case"] == target["fixture"]
        ]
        current_sessions += len(current)
        target["pending_reviews"] = [r["id"] for r in current if "scores" not in r]
        target["current_hosts"] = sorted({r["host"] for r in current})
        if target["quality"] == "passed" and (
            target["pending_reviews"] or len(target["current_hosts"]) < 2
        ):
            target["quality"] = "unrated"
    summaries = []
    for group, rows in grouped.items():
        rated = [r for r in rows if "scores" in r]
        scores = [sum(r["scores"].values()) for r in rated]
        entry = dict(zip(("role", "host", "case", "model", "guide"), group, strict=True))
        entry.update(
            sessions=len(rows),
            rated=len(rated),
            critical_omissions=sum(r["critical"] for r in rated) if rated else None,
            critical_rate=mean(int(r["critical"]) for r in rated) if rated else None,
            mean_seconds=mean(r["seconds"] for r in rows),
            yen=costs(group_attempts[group], bills)["invoice_total_yen"],
            attempts=len(group_attempts[group]),
            missing_invoices=len(group_attempts[group] - bills.keys()),
            **estimate_summary(group_attempts[group], estimates),
            means={k: mean(r["scores"][k] for r in rated) for k in RUBRIC} if rated else {},
            deviation=pstdev(scores) if len(scores) > 1 else None,
        )
        summaries.append(entry)
        if rated and len(rated) == len(rows):
            prior = trends.get(group[:3])
            if prior:
                if entry["critical_rate"] > prior["critical_rate"]:
                    regressions.append(
                        {
                            "role": group[0],
                            "host": group[1],
                            "case": group[2],
                            "criterion": "critical_rate",
                            "previous": [prior["model"], prior["guide"], prior["critical_rate"]],
                            "current": [group[3], group[4], entry["critical_rate"]],
                        }
                    )
                for k, score in entry["means"].items():
                    if score < prior["means"][k]:
                        regressions.append(
                            {
                                "role": group[0],
                                "host": group[1],
                                "case": group[2],
                                "criterion": k,
                                "previous": [prior["model"], prior["guide"], prior["means"][k]],
                                "current": [group[3], group[4], score],
                            }
                        )
            trends[group[:3]] = entry
    return {
        **gate,
        "fixture": CASE,
        "rubric": list(RUBRIC),
        "total": len(roles),
        "sessions": len(seen),
        "rated": len(ratings),
        "current_sessions": current_sessions,
        "pending_reviews": sum(len(v["pending_reviews"]) for v in roles.values()),
        "ai_review": {
            "covered": len(comparisons),
            "double_checked": sum(r["reviewers"] >= 2 for r in comparisons.values()),
            "disagreements": sum(bool(r["differences"]) for r in comparisons.values()),
            "split_verdicts": sum(r["split_verdict"] for r in comparisons.values()),
            "critical": sum(r["critical"] for r in comparisons.values()),
            "pending_by_reason": {k: len(v) for k, v in by_reason.items()},
            "disagreements_by_field": {
                k: sum(k in review["differences"] for review in comparisons.values())
                for k in (*RUBRIC, "critical")
            },
            "priority": ranked,
            "assessments": comparisons,
        },
        **costs(all_attempts.keys(), bills),
        **estimate_summary(all_attempts.keys(), estimates),
        "billing": {
            "current": {**costs(active, bills), **estimate_summary(active, estimates)},
            "historical": {
                **costs(all_attempts.keys() - active, bills),
                **estimate_summary(all_attempts.keys() - active, estimates),
            },
            "without_answer": sorted(attempts.keys() - seen),
            "without_launch_record": sorted(seen - attempts.keys()),
            "missing": sorted(all_attempts.keys() - bills.keys()),
        },
        "regression_comparisons": sum(
            entry["rated"] == entry["sessions"] for entry in summaries
        ) - len(trends),
        "failed": [k for k, v in roles.items() if v["quality"] == "failed"],
        "untested": [k for k, v in roles.items() if not v["sessions"]],
        "missing_host_coverage": {
            k: sorted({"codex", "claude"} - set(v["current_hosts"]))
            for k, v in roles.items()
            if len(v["current_hosts"]) < 2
        },
        "unrated": [k for k, v in roles.items() if v["quality"] == "unrated"],
        "passed": [k for k, v in roles.items() if v["quality"] == "passed"],
        "regressions": regressions,
        "comparisons": summaries,
        "roles": roles,
    }
