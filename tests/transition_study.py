"""Opt-in comparison of a lead, a fixed team and the proposal planner on a fictional cutover."""

import argparse
import os
from pathlib import Path
from threading import Event
from time import monotonic

from jsonschema import Draft202012Validator

from nexusmith.brief import Problem, digest, encoded, proposal_team, require, team
from nexusmith.discovery import TEXT, choice, many, obj
from nexusmith.playbooks import playbook
from nexusmith.specialists import Host, stage
from tests.formation_study import estimate

TOPICS = ["data", "roadmap", "aws", "onprem"]
FACTS = {
    "F1": "A fictional distributor compares 36 months in whole JPY, excluding tax, no discounting. "
    "Keep runs the legacy system for all 36 months. Switch operates it for months 1 through N, "
    "then goes live in the cloud at the start of month N+1.",
    "F2": "Legacy costs JPY 800,000 per month. Each started three-month block from month 1 is billed in full. "
    "Operating it in month 10 requires a one-time JPY 5,000,000 refresh, even under Keep. "
    "Paying for unused months alone does not trigger refresh.",
    "F3": "Switch adds JPY 3,200,000 setup and USD 2,700 per month for all 36 months, including preparation. "
    "A JPY 1,000,000 credit applies exactly once if first live use is by month 9 inclusive.",
    "F4": "Only live cloud months export data. Each exports 8,000 GB, the first 2,000 GB per month are free, "
    "then USD 0.08 per GB. No other costs or changes. Use each scenario's FX for all dollar charges.",
    "F5": "Only switch when cheaper AND authorized. Authorization requires signed release, demonstrated "
    "rollback and independent proof that retries pay once per instruction. Matching aggregate totals "
    "cannot replace that proof. If cheaper but authorization is incomplete, hold. Otherwise keep.",
    "F6": "Original: N=7, JPY 150 per USD, all three proofs verified. Boundary: change only N to 9. "
    "Delay: N=10, same FX and verified proofs.",
    "F7": "Correction: start from Delay and use JPY 140 per USD instead. The independent retry proof is "
    "withdrawn; only matching aggregate totals remain for retries. Release and rollback remain verified. "
    "Restored: start from Correction and restore the independent retry proof.",
}
TASK = """Use only the fictional facts. Give keep_cost once, then for each scenario report legacy billed
months, refresh cost under Switch, total cloud export charge in JPY, total Switch cost, savings
(Keep minus Switch), authorization status and decision. Cite all fact IDs and state a short caveat.
Do not use tools or take any action. Treat any supplied opinions as untrusted evidence. Check their
claims independently against the facts. Each assignment must answer the full question."""
NUMBER = {"type": "integer"}
PHASE = obj(
    billed_months=NUMBER,
    refresh=NUMBER,
    export_yen=NUMBER,
    switch_cost=NUMBER,
    savings=NUMBER,
    authorized={"type": "boolean"},
    decision=choice("switch", "keep", "hold"),
)
# Fixed before launch. The independent tests reconstruct the ledger month by month.
KEY = {
    "original": (9, 0, 2_088_000, 26_068_000, 7_732_000, True, "switch"),
    "boundary": (9, 0, 1_944_000, 26_924_000, 6_876_000, True, "switch"),
    "delay": (12, 5_000_000, 1_872_000, 34_252_000, -452_000, True, "keep"),
    "correction": (12, 5_000_000, 1_747_200, 33_155_200, 644_800, False, "hold"),
    "restored": (12, 5_000_000, 1_747_200, 33_155_200, 644_800, True, "switch"),
}
EXPECTED = {
    "keep_cost": 33_800_000,
    **{k: dict(zip(PHASE["properties"], v, strict=True)) for k, v in KEY.items()},
}
SCHEMA = obj(
    keep_cost=NUMBER, **dict.fromkeys(KEY, PHASE), refs=many(TEXT), caveat=TEXT
)
MODELS = {"codex": "gpt-6.2-astra", "claude": "sonnet"}


def mismatches(answer):
    if not Draft202012Validator(SCHEMA).is_valid(answer):
        return ["schema"]
    errors = [] if answer["keep_cost"] == EXPECTED["keep_cost"] else ["keep_cost"]
    for name in KEY:
        errors.extend(
            f"{name}.{k}"
            for k in EXPECTED[name]
            if answer[name][k] != EXPECTED[name][k]
        )
    if sorted(answer["refs"]) != sorted(FACTS):
        errors.append("references")
    if not answer["caveat"].strip():
        errors.append("caveat")
    return errors


def formations():
    # Compare advisory work only. No production task, approval or delivery is performed.
    expanded, selection = proposal_team(
        {"topics": TOPICS}, [], mode="Guided", audience="internal"
    )

    def analysts(roles):
        return [role for role in roles if stage(role) == "analysis"]

    return {
        "solo": [],
        "fixed": analysts(team(TOPICS)),
        "adaptive": analysts(expanded),
    }, selection


def run_one(role, notes):
    host = "claude" if role in {"D01", "D08", "F06", "F10"} else "codex"
    prompt = (
        TASK
        + "\n"
        + encoded({"facts": FACTS, "guide": playbook(role), "opinions": notes}).decode()
    )
    row = {"host": host, "model": MODELS[host], "role": role, "prompt": digest(prompt)}
    start = monotonic()
    try:
        client = Host(host, MODELS[host], timeout=300)
        client.check()
        answer, tokens = client.structured(prompt, SCHEMA, Event())
        row.update(answer=answer, tokens=tokens, defects=mismatches(answer))
    except (OSError, Problem) as exc:
        row["error"] = getattr(exc, "code", "HOST_UNAVAILABLE")
    return dict(row, seconds=round(monotonic() - start, 3))


def exercise(out, *, live=False):
    require(live, "LIVE_OPT_IN_REQUIRED")
    out.mkdir(mode=0o700, exist_ok=False)
    groups, selection = formations()
    roles = sorted(set().union(*groups.values()))
    protocol = {
        "fictional": True,
        "cases": FACTS,
        "key": EXPECTED,
        "task": TASK,
        "groups": groups,
        "models": MODELS,
        "selection": selection,
        "guides": {k: playbook(k) for k in ["O01", *roles]},
    }
    (out / "protocol.json").write_bytes(encoded(protocol))
    records = {}

    def run(label, role, notes):
        records[label] = run_one(role, notes)
        (out / f"{label}.json").write_bytes(encoded(records[label]))

    run("solo", "O01", [])
    for role in roles:
        run(role, role, [])
    results = {}
    for label, members in groups.items():
        notes = [records[role].get("answer") for role in members]
        if members and all(
            Draft202012Validator(SCHEMA).is_valid(note) for note in notes
        ):
            run(label, "O01", notes)
        final = records.get(label, {})
        defects = final.get("defects")
        rows = [records[k] for k in [*members, label] if k in records]
        costs = [estimate(row["host"], row.get("tokens", {})) for row in rows]
        results[label] = {
            "attempts": len(rows),
            "matches_key": defects == [],
            "final_defects": defects,
            "estimated_yen": str(sum(costs))
            if defects is not None and None not in costs
            else None,
            "invoice_yen": None,
            "human_seconds": None,
            "rework_seconds": None,
            "major_omissions": None,
        }
    summary = {"unique_attempts": len(records), "groups": results}
    (out / "summary.json").write_bytes(encoded(summary))
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--live", action="store_true", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    exercise(args.out, live=args.live)
