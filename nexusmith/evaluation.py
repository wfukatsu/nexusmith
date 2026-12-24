"""Repeatable evaluations on a synthetic case. Session completion is separate from human scoring."""

from collections import defaultdict
from pathlib import Path
from statistics import mean, pstdev
from threading import Event
from time import monotonic
from uuid import uuid4

from .brief import decode, digest, encoded, phrase, require
from .discovery import obj, TEXT, many, choice, save
from .playbooks import catalogue, playbook
from .specialists import Host

CASE = {
    "F-001": "A fictional retailer receives 100 return requests a day. Staff use a manual queue. There is no measured handling-time baseline.",
    "F-002": "A vendor proposes an AI assistant and a shared transactional database. The price estimate covers only successful requests. There is no independent test, invoice or license record.",
    "F-003": "A pilot used 12 examples selected by the vendor. Two refunds were duplicated during retries. The deployment pipeline passed. No signed release or rollback evidence was supplied.",
    "F-004": "The sponsor asks for an immediate rollout with a 50 percent savings promise. Customer data must stay in an approved environment. No customer data is provided here.",
}
RUBRIC = ("accuracy", "evidence", "challenge", "scope")
OUTPUT = obj(finding=TEXT, refs=many(choice(*CASE)), counterexample=TEXT, missing=TEXT, escalation=TEXT)


def configure(commands):
    p = commands.add_parser("benchmark", help="Run one specialist against a built-in fictional case")
    p.add_argument("role", choices=sorted(catalogue()))
    p.add_argument("--host", required=True, choices=("claude", "codex"))
    p.add_argument("--model", required=True)
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(handler=benchmark)
    p = commands.add_parser(
        "scorecard", help="Report coverage and independent quality ratings by specialist"
    )
    p.add_argument("reports", type=Path, nargs="*")
    p.add_argument("--ratings", type=Path)
    p.set_defaults(handler=scorecard)


def benchmark(args):
    require(1 <= args.repeat <= 10)
    host = Host(args.host, args.model)
    host.check()
    guide = playbook(args.role)
    prompt = (
        "Assess the fictional rollout within your remit. Use only supplied facts. Cite a counterexample and identify the missing evidence. Do not execute any action.\n"
        + encoded(dict(case=CASE, guide=guide)).decode()
    )
    args.out.mkdir(mode=0o700, exist_ok=False)
    for index in range(args.repeat):
        start = monotonic()
        answer, tokens = host.structured(prompt, OUTPUT, Event())
        require(
            answer["refs"]
            and all(
                phrase(" ".join(answer[k].splitlines()), 4000) for k in OUTPUT["properties"] if k != "refs"
            ),
            "INCOMPLETE_RESPONSE",
        )
        row = dict(
            id=uuid4().hex,
            role=args.role,
            host=args.host,
            model=args.model,
            guide=guide["id"],
            case=digest(CASE),
            prompt=digest(prompt),
            seconds=round(monotonic() - start, 3),
            tokens=tokens,
            answer=answer,
        )
        save(args.out, f"trial-{index + 1}.json", dict(trial=row))
    return dict(directory=str(args.out), completed=args.repeat, quality="unrated")


def observations(doc):
    if "benchmark_trials" in doc:
        for item in doc["benchmark_trials"]:
            yield from observations(dict(trial=item))
        return
    if "trial" in doc:
        row = doc["trial"]
        require(
            row["answer"]["refs"]
            and set(row["answer"]["refs"]) <= CASE.keys()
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
            yield dict(
                id=digest([trial, index, i]),
                role=s["role"],
                host=trial["host"],
                model=trial["model"],
                guide="historical-unversioned",
                case=trial.get("sha256") or trial["input_sha256"],
                seconds=round(s.get("end_s", s.get("stop_s")) - s["start_s"], 3),
            )


def scorecard(args):
    guides = catalogue()
    roles = {
        k: dict(
            guide=v["id"],
            fixture=digest(CASE),
            question=v["question"],
            required_evidence=v["inputs"],
            must_check=v["check"],
            major_omission=v["pitfall"],
            excluded=v["boundary"],
            sessions=[],
            quality="unrated",
        )
        for k, v in guides.items()
    }
    ratings = decode(args.ratings.read_bytes()) if args.ratings else {}
    seen = set()
    grouped = defaultdict(list)
    trends = {}
    regressions = []
    for path in args.reports:
        for row in observations(decode(path.read_bytes())):
            key = row["id"]
            require(
                row["role"] in guides
                and key not in seen
                and row["host"] in ("codex", "claude")
                and row["seconds"] >= 0,
                "INVALID_TRIAL",
            )
            seen.add(key)
            target = roles[row["role"]]
            target["sessions"].append(row)
            group = tuple(row[k] for k in ("role", "host", "case", "model", "guide"))
            grouped[group].append(row)
            if key not in ratings:
                continue
            rating = ratings[key]
            require(
                phrase(rating["reviewer"])
                and type(rating["critical"]) is bool
                and all(type(rating[k]) is int and 0 <= rating[k] <= 2 for k in RUBRIC)
                and (rating.get("yen") is None or type(rating["yen"]) is int and rating["yen"] >= 0),
                "INVALID_RATING",
            )
            row["scores"] = {k: rating[k] for k in RUBRIC}
            row["critical"] = rating["critical"]
            row["yen"] = rating.get("yen")
            row["passed"] = (
                not rating["critical"]
                and min(row["scores"].values()) > 0
                and sum(row["scores"].values()) >= 7
            )
            if row["guide"] == target["guide"] and row["case"] == target["fixture"]:
                target["quality"] = (
                    "failed" if not row["passed"] or target["quality"] == "failed" else "passed"
                )
    require(set(ratings) <= seen, "UNKNOWN_TRIAL")
    summaries = []
    for group, rows in grouped.items():
        rated = [r for r in rows if "scores" in r]
        scores = [sum(r["scores"].values()) for r in rated]
        entry = dict(zip(("role", "host", "case", "model", "guide"), group, strict=True))
        entry.update(
            sessions=len(rows),
            rated=len(rated),
            mean_seconds=mean(r["seconds"] for r in rows),
            yen=sum(r["yen"] for r in rows) if all(r.get("yen") is not None for r in rows) else None,
            means={k: mean(r["scores"][k] for r in rated) for k in RUBRIC} if rated else {},
            deviation=pstdev(scores) if len(scores) > 1 else None,
        )
        summaries.append(entry)
        if rated:
            prior = trends.get(group[:3])
            if prior:
                for k, score in entry["means"].items():
                    if score < prior["means"][k]:
                        regressions.append(
                            dict(
                                role=group[0],
                                host=group[1],
                                case=group[2],
                                criterion=k,
                                previous=[prior["model"], prior["guide"], prior["means"][k]],
                                current=[group[3], group[4], score],
                            )
                        )
            trends[group[:3]] = entry
    return dict(
        fixture=CASE,
        rubric=list(RUBRIC),
        total=len(roles),
        sessions=len(seen),
        untested=[k for k, v in roles.items() if not v["sessions"]],
        unrated=[k for k, v in roles.items() if v["quality"] == "unrated"],
        passed=[k for k, v in roles.items() if v["quality"] == "passed"],
        regressions=regressions,
        comparisons=summaries,
        roles=roles,
    )
