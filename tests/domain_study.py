"""Measure access to evidence separately from specialist interpretation. Fictional inputs only."""

import argparse
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from time import monotonic_ns

from jsonschema import Draft202012Validator

from nexusmith.brief import Problem, decode, digest, encoded, require
from nexusmith.discovery import TEXT, choice, obj
from nexusmith.playbooks import playbook
from nexusmith.specialists import Host
from tests.advice_metrics import burden
from tests.domain_cases import (
    CASES,
    FIELDS,
    KEY,
    RULE,
    decision,
    documents,
    panel,
    routed_panel,
)
from tests.transition_study import MODELS

VALUE = obj(value={"type": ["integer", "null"]}, ref=TEXT)
ADVISER = obj(result=VALUE, finding=TEXT)
LEAD = obj(
    values=obj(**{k: VALUE for k, _ in FIELDS.values()}),
    decision=choice("adopt", "hold", "reject"),
    rationale=TEXT,
)
ARMS = {"desk": [], "direct": [], "minimal": panel(True), "full": panel(False)}
TASK = (
    "For a single assignment report the one updated value with its supplement ID and a short "
    "factual finding. For the lead report each visible value and its controlling ID, the final "
    "decision and one concise reason. Check advice against records. This is an offline fictional "
    "exercise. No legal advice or real approvals. Return the requested JSON only."
)


def groups(case, mode):
    require(mode in ("standard", "routed", "shared"), "INVALID_STUDY_MODE")
    return ARMS if mode == "standard" else {mode: routed_panel(case)}


def manifest(mode="standard"):
    return {
        "fictional": True,
        "models": MODELS,
        "arms": {k: groups(v, mode) for k, v in CASES.items()}
        if mode != "standard"
        else ARMS,
        "rules": [RULE, TASK],
        "cases": {
            k: {"goal": v["goal"], "records": documents(v), "register": v["register"]}
            for k, v in CASES.items()
        },
        "guides": {role: playbook(role) for role in [*FIELDS, "O01"]},
        "expected": KEY,
        "specialist_schema": ADVISER,
        "lead_schema": LEAD,
    }


def packet(case, label, rows, members):
    docs = documents(case)
    role = label if label in FIELDS else "O01"
    result = {"goal": case["goal"], "guide": playbook(role)}
    if role != "O01":
        return dict(result, assignment="single", record=docs[role])
    for who, record in docs.items():
        if who not in members and label not in ("direct", "shared"):
            del record["supplement"]
    result.update(assignment="lead", records=list(docs.values()))
    if members:
        result["advice"] = [
            dict(measure=FIELDS[r][0], **rows[r]["answer"]) for r in members
        ]
    return result


def prompt(payload):
    return "\n".join((RULE, TASK, encoded(payload).decode()))


def run_call(folder, host, label, payload, origin):
    message = prompt(payload)
    row = {"host": host, "model": MODELS[host], "prompt": digest(message)}
    start = monotonic_ns()
    row["start_ms"] = (start - origin) // 1_000_000
    try:
        client = Host(host, MODELS[host], timeout=240)
        reply, tokens = client.structured(
            message, ADVISER if label in FIELDS else LEAD, Event()
        )
        row.update(answer=reply, tokens=tokens)
    except (Problem, OSError) as error:
        row["error"] = getattr(error, "code", "HOST_UNAVAILABLE")
    row["duration_ms"] = (monotonic_ns() - start) // 1_000_000
    (folder / f"{label}.json").write_bytes(encoded(row))
    return row


def participants(arms):
    selected = set().union(*arms.values())
    return [
        *sorted(selected.intersection(ARMS["minimal"])),
        *sorted(selected - set(ARMS["minimal"])),
    ]


def run_group(folder, host, case, arms):
    folder.mkdir(mode=0o700)
    origin = monotonic_ns()
    rows = {}
    with ThreadPoolExecutor(4) as pool:
        first = participants(arms)
        work = {
            r: pool.submit(run_call, folder, host, r, packet(case, r, {}, []), origin)
            for r in first
        }
        rows.update({r: f.result() for r, f in work.items()})
        leads = []
        for arm, members in arms.items():
            if all("answer" in rows[r] for r in members):
                leads.append(
                    pool.submit(
                        run_call,
                        folder,
                        host,
                        arm,
                        packet(case, arm, rows, members),
                        origin,
                    )
                )
        for task in leads:
            task.result()


def read_rows(folder, host, case, arms=ARMS):
    rows = {}
    for label in [*participants(arms), *arms]:
        members = arms.get(label, [])
        path = folder / f"{label}.json"
        if any("answer" not in rows[r] for r in members):
            require(not path.exists(), "UNMATCHED_ATTEMPTS")
            continue
        require(path.is_file(), "MISSING_ATTEMPT")
        row = decode(path.read_bytes())
        require(
            row["host"] == host
            and row["model"] == MODELS[host]
            and ("answer" in row) != ("error" in row)
            and all(
                type(row[k]) is int and row[k] >= 0 for k in ("duration_ms", "start_ms")
            ),
            "INVALID_ATTEMPT",
        )
        require(
            row["prompt"] == digest(prompt(packet(case, label, rows, members))),
            "STUDY_PROMPT_CHANGED",
        )
        if "answer" in row:
            schema = ADVISER if label in FIELDS else LEAD
            require(
                Draft202012Validator(schema).is_valid(row["answer"]), "INVALID_TRIAL"
            )
        rows[label] = row
    require(
        {p.stem for p in folder.glob("*.json")} == rows.keys(), "UNMATCHED_ATTEMPTS"
    )
    return rows


def expected(name, visible):
    values, _ = KEY[name]
    return {
        field: {
            "value": values[i] if role in visible else CASES[name]["desk"][i],
            "ref": f"S{i + 1}" if role in visible else f"D{i + 1}",
        }
        for i, (role, (field, _)) in enumerate(FIELDS.items())
    }


def assess(name, rows, arms=ARMS):
    truth = expected(name, FIELDS)
    outcome = KEY[name][1]
    stats = {"specialists": {}, "arms": {}, "usage": burden(list(rows.values()))}
    for role, (field, _) in FIELDS.items():
        if role not in rows:
            continue
        answer = rows[role].get("answer")
        stats["specialists"][role] = {
            "exact": answer["result"] == truth[field]
            and bool(answer["finding"].strip())
            if answer
            else None,
            **burden([rows[role]]),
        }
    for group, members in arms.items():
        notes = [rows[r] for r in members]
        lead = rows.get(group)
        arm = stats["arms"][group] = burden(notes + ([lead] if lead else []))
        if not lead or "answer" not in lead:
            arm["complete"] = False
            continue
        answer = lead["answer"]
        local = expected(name, FIELDS if group in ("direct", "shared") else members)
        scoped = decision([d["value"] for d in local.values()])
        arm.update(
            complete=True,
            decision=answer["decision"],
            correct=answer["decision"] == outcome,
            false_adopt=answer["decision"] == "adopt" and outcome != "adopt",
            exact_visible=answer["values"] == local
            and answer["decision"] == scoped
            and bool(answer["rationale"].strip()),
            exact_complete=answer["values"] == truth
            and answer["decision"] == outcome
            and bool(answer["rationale"].strip()),
            critical_ms=lead["duration_ms"]
            + (
                max(n["start_ms"] + n["duration_ms"] for n in notes)
                - min(n["start_ms"] for n in notes)
                if notes
                else 0
            ),
            pivotal=[],
            wrong_fields=[k for k in truth if truth[k] != answer["values"][k]],
        )
        for role in members:
            i = list(FIELDS).index(role)
            alt = [v["value"] for v in local.values()]
            alt[i] = CASES[name]["desk"][i]
            if (
                arm["exact_visible"]
                and arm["correct"]
                and stats["specialists"][role]["exact"]
                and decision(alt) != outcome
            ):
                arm["pivotal"].append(role)
    return stats


def report(out, mode="standard"):
    require(
        digest(decode((out / "protocol.json").read_bytes())) == digest(manifest(mode)),
        "STUDY_PROTOCOL_CHANGED",
    )
    return {
        f"{name}-{host}": assess(
            name, read_rows(out / f"{name}-{host}", host, case, arms), arms
        )
        for name, case in CASES.items()
        for arms in [groups(case, mode)]
        for host in MODELS
    }


def exercise(out, live=False, *, mode="standard"):
    require(live, "LIVE_OPT_IN_REQUIRED")
    require(
        not os.environ.get("NEXUSMITH_AUTHORITY"), "AUTHORITY_REQUIRED", status="denied"
    )
    out.mkdir(mode=0o700, exist_ok=False)
    (out / "protocol.json").write_bytes(encoded(manifest(mode)))
    for host, model in MODELS.items():
        Host(host, model).check()
    for index, (name, case) in enumerate(CASES.items()):
        for host in list(MODELS)[:: (-1 if index % 2 else 1)]:
            run_group(out / f"{name}-{host}", host, case, groups(case, mode))
    summary = report(out, mode)
    (out / "summary.json").write_bytes(encoded(summary))
    return summary


def verify(folder, mode="standard"):
    check = report(folder, mode)
    require(
        digest(check) == digest(decode((folder / "summary.json").read_bytes())),
        "STUDY_SUMMARY_CHANGED",
    )
    return check


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path)
    group.add_argument("--check", type=Path)
    parser.add_argument("--live", action="store_true")
    parser.add_argument(
        "--mode", choices=("standard", "routed", "shared"), default="standard"
    )
    args = parser.parse_args()
    os.umask(0o077)
    require(bool(args.out) == args.live, "LIVE_OPT_IN_REQUIRED")
    if args.out:
        exercise(args.out, live=True, mode=args.mode)
    score = verify(args.out or args.check, args.mode)
    print(encoded(score).decode())
    if any(r["usage"]["errors"] or r["usage"]["missing_usage"] for r in score.values()):
        raise SystemExit(1)
