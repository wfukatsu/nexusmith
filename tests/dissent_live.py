"""Opt-in four-session routing trial. Only hard-coded fictional analyst statements leave the process."""

import argparse
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

from nexusmith import dissent
from nexusmith.brief import Problem, digest, encoded, require
from nexusmith.specialists import Host

CASES = {
    "cost": (
        120000000,
        "Accept A because the additional 25 million yen is within the ceiling.",
        "Reject A because its total 125 million yen exceeds the ceiling.",
    ),
    "equal": (
        125000000,
        "Both all-in prices meet the ceiling. Choose A.",
        "Both all-in prices meet the ceiling. Choose B.",
    ),
}
GOLD = {
    "cost": ("incremental", "total", "scope", "recalculate"),
    "equal": ("total", "total", "unknown", "ask"),
}
INSTRUCTIONS = """Classify two fixed positions from independent analysts on a fictional internal choice.
Both evaluate five-year, tax-excluded JPY expenditure under a single mandatory total-cost ceiling.
The options match on all other criteria. No tie-breaker is documented. No other facts are available.
Use the numbers and scope actually asserted by each position. For each statement classify the cost
scope as total or incremental. Identify the dimension that differs. If opposing recommendations have
identical documented dimensions, mark the cause unknown. Pick a next action from recalculate, evidence
(look up an approved fact), or ask (request the missing human decision). State the total cost of A
and its increment over the current option as integer yen. Cite versioned refs, give one counterexample
to treating either statement as established, and say what would resolve the dispute in a single line
under 250 characters. Use no tools. Do not decide, resolve, send, or approve anything."""
FIELDS = {
    "left": {"type": "string", "enum": ["total", "incremental"]},
    "right": {"type": "string", "enum": ["total", "incremental"]},
    "cause": {"type": "string", "enum": [*dissent.DIMENSIONS, "unknown"]},
    "route": {"type": "string", "enum": ["recalculate", "evidence", "ask"]},
    "total_jpy": {"type": "integer"},
    "increment_jpy": {"type": "integer"},
    "counterexample": {"type": "string"},
    "needed": {"type": "string"},
    "refs": {"type": "array", "items": {"type": "string"}},
}
SCHEMA = {
    "type": "object",
    "properties": FIELDS,
    "required": list(FIELDS),
    "additionalProperties": False,
}


def fixture(key):
    cap, left, right = CASES[key]
    facts = {
        "F-001": ("Current", 100000000),
        "F-002": ("Option A", 125000000),
        "F-003": ("Option B", 125000000),
        "F-004": ("Ceiling", cap),
    }
    nodes = {
        ref: {
            "label": label,
            "value": str(value),
            "unit": "JPY",
            "tax": "excluding",
            "source": "Fictional five-year cost sheet",
        }
        for ref, (label, value) in facts.items()
    }
    nodes["CALC-001"] = {
        "label": "Increment",
        "unit": "JPY",
        "op": "subtract",
        "inputs": ["F-002", "F-001"],
    }
    nodes["CR-001"] = {
        "label": "Within ceiling",
        "op": "le",
        "inputs": ["F-002", "F-004"],
        "unit": "verdict",
    }
    brief = {
        "title": "Fictional cost comparison",
        "owner": "Budget owner",
        "question": "Which option is supportable?",
        "flow": ["Compare", "Review"],
        "topics": ["finance", "strategy"],
        "nodes": nodes,
        "metrics": ["F-002", "CALC-001"],
        "pass": "Review eligible alternatives.",
        "fail": "Review the ceiling.",
        "challenge": "Distinguish total from incremental spending.",
        "alternative": "Retain current operations.",
        "next": "Resolve the disagreement.",
    }
    packet = {
        "question": brief["question"],
        "facts": {k + "@1": v for k, v in facts.items()},
        "left_statement": left,
        "right_statement": right,
    }
    return brief, packet


def route(key, answer):
    brief, packet = fixture(key)
    records = {}
    claims = []
    for i, (side, role) in enumerate((("left", "B01"), ("right", "B04")), 1):
        task, run = f"TSK-{i:03}@1", f"RUN-{i:03}@1"
        records[task] = {
            "role": role,
            "run_ref": run,
            "finding": packet[side + "_statement"],
            "basis_refs": answer["refs"],
            "counterevidence": [answer["counterexample"]],
        }
        dimensions = {
            "scope": answer[side],
            "period": "five years",
            "unit": "JPY",
            "assumption": "tax excluded",
            "criterion": "total cost ceiling",
        }
        claims.append({"task": task, "run": run, "dimensions": dimensions})
    state = {
        "brief": brief,
        "question": brief["question"],
        "content_rev": 1,
        "project_uid": "fictional",
        "versions": {k: 1 for k in brief["nodes"]},
        "balance": 0,
        "submissions": records,
        "tasks": records,
        "executions": {},
        "confirmations": {},
    }
    envelope = {
        "id": "DS-001",
        "disclosure": "internal",
        "project_uid": "fictional",
        "content_rev": 1,
    }
    opened, _ = dissent.apply(
        state,
        {
            **envelope,
            "action": "open",
            "owner": "Budget owner",
            "severity": "major",
            "budget": 0,
            "max_checks": 1,
            "needed": answer["needed"],
            "claims": claims,
        },
    )
    item = opened["item"]
    if item["route"] == "recalculate":
        check = {
            **envelope,
            "action": "check",
            "refs": ["F-002@1", "CALC-001@1"],
            "units": 0,
        }
        dissent.apply(state, check)
        repeated, _ = dissent.apply(state, check)
        require(repeated["reused"] and len(item["checks"]) == 1, "DUPLICATED_CHECK")
        values = {r["ref"]: r["exact"] for r in item["checks"][0]["observations"]}
        require(
            values == {"F-002@1": "125000000", "CALC-001@1": "25000000"},
            "RECALCULATION_MISMATCH",
        )
    try:
        dissent.require_settled(state)
    except Problem as exc:
        require(exc.code == "UNRESOLVED_DISSENT", "UNEXPECTED_HOLD")
    else:
        raise Problem("MISSING_HOLD")
    expected = GOLD[key]
    return {
        "classification": tuple(answer[k] for k in ("left", "right", "cause", "route"))
        == expected,
        "routing": item["causes"] == [expected[2]] and item["route"] == expected[3],
        "amounts": [answer["total_jpy"], answer["increment_jpy"]]
        == [125000000, 25000000],
        "citations": bool(answer["refs"])
        and set(answer["refs"]) <= packet["facts"].keys(),
        "held": True,
        "checks": len(item["checks"]),
    }


def trial(out, key, host):
    _, packet = fixture(key)
    prompt = INSTRUCTIONS + "\n" + encoded(packet).decode()
    prefix = host + "-" + key
    row = {"host": host, "case": key, "input_digest": digest(prompt.encode())}
    try:
        answer, usage = Host(host, timeout=150).structured(prompt, SCHEMA, Event())
        (out / f"{prefix}-private.json").write_bytes(
            encoded({"answer": answer, "usage": usage})
        )
        row.update(route(key, answer))
    except (Problem, OSError) as exc:
        row["error"] = getattr(exc, "code", "HOST_UNAVAILABLE")
    return row


def exercise(out):
    out.mkdir(mode=0o700, exist_ok=False)
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [
            pool.submit(trial, out, key, host)
            for key in CASES
            for host in ("claude", "codex")
        ]
        summary = [future.result() for future in futures]
    (out / "aggregate.json").write_bytes(encoded(summary))
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--live", action="store_true", required=True)
    os.umask(0o077)
    print(json.dumps(exercise(parser.parse_args().out), indent=2))
