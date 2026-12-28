"""Compare matched fictional decisions. Live model calls require explicit opt-in."""

import argparse
import os
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from threading import Event
from time import monotonic_ns

from nexusmith import staffing
from nexusmith.brief import Problem, digest, encoded, proposal_team, require
from nexusmith.playbooks import playbook
from nexusmith.specialists import Host, stage
from tests.cross_domain_cases import (
    CASES,
    CLARIFICATIONS,
    KEY,
    SCHEMA,
    TASK,
    defects,
)
from tests.transition_study import MODELS

SETTINGS = {
    "refunds": (["ai", "data"], {"A02": 3, "D04": 5}),
    "cutover": (["roadmap", "aws", "data"], {"I02": 3, "F09": 5}),
    "kiosk": (["ux", "sales"], {"U01": 3, "U02": 5}),
}
GROUPS = ("solo", "standard", "full", "adaptive")
CLAUDE = {"A01", "D04", "F02", "F09", "I03", "U02", "U03"}
RETRYABLE = {"HOST_FAILED", "HOST_TIMEOUT", "INVALID_SPECIALIST_RESULT"}


def plans(case):
    topics, rates = SETTINGS[case]
    groups = {"solo": {"members": [], "selection": {}}}
    for name, limit in (
        ("standard", None),
        ("full", sum(rates.values())),
        ("adaptive", 3),
    ):
        spec = {"topics": topics}
        if limit is not None:
            spec["staffing"] = {
                "extended": True,
                "estimates": rates,
                "initial_limit": limit,
            }
        roles, selection = proposal_team(spec, [], mode="Guided", audience="internal")
        groups[name] = {
            "members": [r for r in roles if stage(r) == "analysis"],
            "selection": selection,
        }
    return groups


def token_count(row):
    usage = row.get("tokens") or {}
    fields = ["input_tokens", "output_tokens"]
    if row["host"] == "claude":
        fields.extend(["cache_creation_input_tokens", "cache_read_input_tokens"])
    else:
        require(row["host"] == "codex", "INVALID_HOST")
    if any(type(usage.get(k)) is not int or usage[k] < 0 for k in fields):
        return None
    if row["host"] == "codex" and "cached_input_tokens" in usage:
        cached = usage["cached_input_tokens"]
        if type(cached) is not int or not 0 <= cached <= usage["input_tokens"]:
            return None
    return sum(usage[k] for k in fields)


def usage(rows):
    """Rows are all attempts in a single formation, including failed retries."""
    seen = set()
    tokens = []
    for row in rows:
        key = row["role"], row["attempt"]
        require(
            key not in seen and type(key[1]) is int and key[1] >= 1, "INVALID_ATTEMPT"
        )
        if key[1] > 1:
            require((key[0], key[1] - 1) in seen, "INVALID_ATTEMPT")
        seen.add(key)
        tokens.append(token_count(row))
    return {
        "attempts": len(rows),
        "retries": sum(row["attempt"] > 1 for row in rows),
        "failed_attempts": sum("error" in row for row in rows),
        "missing_usage": tokens.count(None),
        "tokens": sum(tokens) if rows and None not in tokens else None,
        "worker_ms": sum(row["duration_ms"] for row in rows),
        "invoice_yen": None,
    }


def execute_role(folder, case, role, packet, retry):
    host = "claude" if role in CLAUDE else "codex"
    prompt = TASK + "\n" + encoded(packet).decode()
    client = Host(host, MODELS[host], timeout=300)
    attempts = []
    for index in range(1, 3 if retry else 2):
        record = {
            "role": role,
            "attempt": index,
            "host": host,
            "model": MODELS[host],
            "prompt": digest(prompt),
        }
        start = monotonic_ns()
        try:
            answer, tokens = client.structured(prompt, SCHEMA, Event())
            record.update(tokens=tokens, defects=defects(case, answer))
            require("schema" not in record["defects"], "INVALID_SPECIALIST_RESULT")
            cited = set(answer["after"]["refs"]) & CASES[case].keys()
            require(set(packet.get("focus_refs", [])) <= cited, "INVALID_REFERENCE")
            staffing.check_requests(
                packet.get("available_specialists", {}), dict(answer, basis_refs=cited)
            )
            record["answer"] = answer
        except (Problem, OSError) as error:
            record["error"] = getattr(error, "code", "HOST_UNAVAILABLE")
        record["duration_ms"] = (monotonic_ns() - start) // 1_000_000
        (folder / f"{role}-{index}.json").write_bytes(encoded(record))
        attempts.append(record)
        if record.get("error") not in RETRYABLE:
            break
    return attempts


def run_group(folder, case, facts, plan, guides, retry):
    folder.mkdir(mode=0o700)
    start = monotonic_ns()
    selection = deepcopy(plan["selection"])
    state = {
        "selection": selection,
        "workflow_count": 1,
        "confirmations": {},
        "tasks": {r: {"role": r} for r in plan["members"]},
        "submissions": {},
    }
    rows = []

    def analyst(role):
        packet = {"facts": facts, "guide": guides[role]}
        if options := staffing.candidates(state, role):
            packet["available_specialists"] = options
        if refs := staffing.focus_refs(state, role):
            packet["focus_refs"] = refs
        return execute_role(folder, case, role, packet, retry)

    with ThreadPoolExecutor(3) as pool:
        for wave in range(2):
            pending = staffing.pending_analysis(state)
            if not pending:
                break
            roles = [state["tasks"][key]["role"] for key in pending]
            for key, attempts in zip(pending, pool.map(analyst, roles), strict=True):
                rows.extend(attempts)
                if "answer" in attempts[-1]:
                    state["submissions"][key] = attempts[-1]["answer"]
            if staffing.pending_analysis(state):
                break
            if wave == 0:
                staffing.extend(state)
    final = {}
    if not staffing.pending_analysis(state):
        packet = {"facts": facts, "guide": guides["O01"]}
        if state["submissions"]:
            packet["opinions"] = [
                {k: v for k, v in note.items() if k != "specialist_requests"}
                for note in state["submissions"].values()
            ]
        attempts = execute_role(folder, case, "O01", packet, retry)
        rows.extend(attempts)
        final = attempts[-1]
    elapsed = (monotonic_ns() - start) // 1_000_000
    return {
        **usage(rows),
        "elapsed_ms": elapsed,
        "members": sorted(t["role"] for t in state["tasks"].values()),
        "activated": sorted(selection.get("activated", {})),
        "assigned_estimate": selection.get("assigned_estimate"),
        "matched": final["defects"] == [] if "answer" in final else None,
        "defects": final["defects"] if "answer" in final else None,
        "adviser_defects": {
            row["role"]: row["defects"]
            for row in rows
            if "answer" in row and row["role"] != "O01"
        },
    }


def compare(groups):
    """A corrected field is an association, never proof of a causal effect."""
    solo = groups["solo"]
    for name, group in groups.items():
        if name == "solo":
            continue
        delta = None
        if solo["matched"] is not None and group["matched"] is not None:
            fixed = sorted(set(solo["defects"]) - set(group["defects"]))
            delta = {
                "corrected": fixed,
                "also_correct_in_advice": {
                    field: sorted(
                        role
                        for role, misses in group["adviser_defects"].items()
                        if field not in misses
                    )
                    for field in fixed
                },
                "introduced": sorted(set(group["defects"]) - set(solo["defects"])),
                "extra_tokens": group["tokens"] - solo["tokens"]
                if None not in (group["tokens"], solo["tokens"])
                else None,
                "extra_ms": group["elapsed_ms"] - solo["elapsed_ms"],
                "extra_retries": group["retries"] - solo["retries"],
            }
        group["vs_solo"] = delta
    return groups


def totals(results):
    summary = {}
    for name in GROUPS:
        groups = [r[name] for r in results.values()]
        matches = sum(g["matched"] is True for g in groups)
        tokens = [g["tokens"] for g in groups]
        complete = all(g["matched"] is not None for g in groups)
        summary[name] = {
            "cases": len(groups),
            "matches": matches,
            "incomplete": sum(g["matched"] is None for g in groups),
            "tokens": sum(tokens) if None not in tokens else None,
            "tokens_per_match": round(sum(tokens) / matches, 2)
            if complete and matches and None not in tokens
            else None,
            **{
                k: sum(g[k] for g in groups)
                for k in (
                    "elapsed_ms",
                    "worker_ms",
                    "attempts",
                    "retries",
                    "failed_attempts",
                    "missing_usage",
                )
            },
            "invoice_yen": None,
        }
    return summary


def review_fields(results):
    """Flag disagreements with the key for review, without deciding by majority."""
    findings = []
    for case, groups in results.items():
        for name, group in groups.items():
            advice = group["adviser_defects"]
            for field in group["defects"] or []:
                findings.append(
                    {
                        "case": case,
                        "formation": name,
                        "field": field,
                        "all_advisers_matched_field": bool(advice)
                        and all(field not in errors for errors in advice.values()),
                    }
                )
    return findings


def exercise(out, *, live=False, retry=False, clarify=None):
    require(live, "LIVE_OPT_IN_REQUIRED")
    require(
        not os.environ.get("NEXUSMITH_AUTHORITY"), "AUTHORITY_REQUIRED", status="denied"
    )
    require(clarify is None or clarify in CLARIFICATIONS, "INVALID_CASE")
    out.mkdir(mode=0o700, exist_ok=False)
    cases = CASES
    if clarify:
        facts = CASES[clarify]
        cases = {clarify: dict(facts, F3=facts["F3"] + CLARIFICATIONS[clarify])}
    plans_by_case = {case: plans(case) for case in cases}
    roles = {"O01"} | {
        r for plan in plans_by_case.values() for r in plan["full"]["members"]
    }
    guides = {r: playbook(r) for r in sorted(roles)}
    protocol = {
        "fictional": True,
        "cases": cases,
        "key": {case: KEY[case] for case in cases},
        "schema": SCHEMA,
        "task": TASK,
        "plans": plans_by_case,
        "guides": guides,
        "models": MODELS,
        "retry_once": retry,
        "claude_roles": sorted(CLAUDE),
        "jobs": 3,
        "order": {case: GROUPS[i:] + GROUPS[:i] for i, case in enumerate(cases)},
    }
    (out / "protocol.json").write_bytes(encoded(protocol))
    for host, model in MODELS.items():
        Host(host, model).check()
    results = {}
    for case, order in protocol["order"].items():
        groups = {}
        for name in order:
            folder = out / f"{case}-{name}"
            result = run_group(
                folder, case, cases[case], plans_by_case[case][name], guides, retry
            )
            (folder / "metrics.json").write_bytes(encoded(result))
            groups[name] = result
        results[case] = compare(groups)
    summary = {
        "fictional": True,
        "protocol": digest(protocol),
        "results": results,
        "review_fields": review_fields(results),
        "totals": totals(results),
        "human_reviews": 0,
        "actual_approvals": 0,
    }
    (out / "summary.json").write_bytes(encoded(summary))
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--live", action="store_true", required=True)
    parser.add_argument("--retry-once", action="store_true")
    parser.add_argument(
        "--clarify",
        choices=sorted(CLARIFICATIONS),
        help="Retest one case separately after clarifying its scope",
    )
    args = parser.parse_args()
    os.umask(0o077)
    report = exercise(
        args.out,
        live=args.live,
        retry=args.retry_once,
        clarify=args.clarify,
    )
    print(encoded(report["totals"]).decode())
    if any(t["incomplete"] or t["missing_usage"] for t in report["totals"].values()):
        raise SystemExit(1)
    if any(t["matches"] < t["cases"] for t in report["totals"].values()):
        raise SystemExit(2)
