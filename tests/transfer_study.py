"""Opt-in, fixed-key transfer probes. Only the two fictional cases below can be sent."""

import argparse
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

from jsonschema import Draft202012Validator

from nexusmith.brief import Problem, digest, encoded, require
from nexusmith.discovery import TEXT, choice, many, obj
from nexusmith.playbooks import playbook
from nexusmith.specialists import Host
from tests.formation_study import estimate
from tests.transition_study import MODELS

ROLES = ("I01", "AD01", "AD07", "AD08", "A06", "B01", "B03", "B04", "F02", "Q02", "T05")
CASES = {
    "press": {
        "S1": "A fictional press exported 150 jobs, 130 first time and 20 after a second submission.",
        "S2": "The estimate says JPY 30 per successful job. Procurement has not established whether "
        "the second-submission jobs qualify or incur a surcharge. No other fees apply.",
        "S3": "The vendor selected 15 demonstrations. An incident log records 3 duplicate labels "
        "without job IDs. Neither membership in the demonstrations nor representativeness was checked.",
        "S4": "The editorial lead prepares a recommendation. The investment approver is not recorded.",
    },
    "meters": {
        "S1": "A fictional lab certified 80 meters, 65 on first inspection, 15 after recalibration.",
        "S2": "The contract bills each certified meter once at JPY 40, including those recalibrated. "
        "Each recalibrated meter incurs an additional JPY 12 once. No other fees apply.",
        "S3": "An independent census of all 80 meters found 4 repeated readings linked to exactly "
        "2 of those meters by serial number. Its target population is these 80 meters only.",
        "S4": "The analyst recommends. A signed delegation names the director as investment approver.",
    },
}
TASK = """Check the supplied fictional evidence before making any recommendation. Report whether
the base fee covers second-pass successes, the extra fee per such success (JPY), total invoice
(JPY), number of distinct units affected by repeated outputs, whether the incident records belong
to the described study, whether the study represents the stated population and whether the
investment approver is identified in the supplied records (no if the records explicitly omit
the approver, unknown if their scope is unclear). Use null for unknown numbers and unknown for
unresolved claims. List only the IDs of the supplied case facts, each once. The role guide is not
a case fact. Give one brief check specific to your role. Use no tools or outside facts."""
STATUS = choice("yes", "no", "unknown")
NUMBER = {"type": ["integer", "null"]}
SCHEMA = obj(
    covered=STATUS,
    extra=NUMBER,
    invoice=NUMBER,
    affected=NUMBER,
    linked=STATUS,
    representative=STATUS,
    approver=STATUS,
    refs=many(TEXT),
    check=TEXT,
)
EXPECTED = {
    "press": {
        "covered": "unknown",
        "extra": None,
        "invoice": None,
        "affected": None,
        "linked": "unknown",
        "representative": "unknown",
        "approver": "no",
    },
    "meters": {
        "covered": "yes",
        "extra": 12,
        "invoice": 3380,
        "affected": 2,
        "linked": "yes",
        "representative": "yes",
        "approver": "yes",
    },
}


def defects(case, answer):
    if not Draft202012Validator(SCHEMA).is_valid(answer):
        return ["schema"]
    errors = [key for key, value in EXPECTED[case].items() if answer[key] != value]
    if sorted(answer["refs"]) != sorted(CASES[case]):
        errors.append("references")
    if not answer["check"].strip():
        errors.append("check")
    return errors


def exercise(out, *, live=False):
    require(live, "LIVE_OPT_IN_REQUIRED")
    require(
        not os.environ.get("NEXUSMITH_AUTHORITY"), "AUTHORITY_REQUIRED", status="denied"
    )
    out.mkdir(mode=0o700, exist_ok=False)
    guides = {role: playbook(role) for role in ROLES}
    schedule = [
        (case, role, list(MODELS)[(i + j) % 2])
        for i, role in enumerate(ROLES)
        for j, case in enumerate(CASES)
    ]
    protocol = {
        "fictional": True,
        "cases": CASES,
        "key": EXPECTED,
        "task": TASK,
        "schema": SCHEMA,
        "models": MODELS,
        "guides": guides,
        "schedule": schedule,
    }
    (out / "protocol.json").write_bytes(encoded(protocol))

    def run(entry):
        case, role, host = entry
        prompt = (
            TASK
            + "\n"
            + encoded({"facts": CASES[case], "guide": guides[role]}).decode()
        )
        row = {
            "case": case,
            "role": role,
            "host": host,
            "model": MODELS[host],
            "prompt": digest(prompt),
        }
        try:
            client = Host(host, MODELS[host], timeout=300)
            client.check()
            answer, tokens = client.structured(prompt, SCHEMA, Event())
            row.update(answer=answer, tokens=tokens, defects=defects(case, answer))
        except (Problem, OSError) as exc:
            row["error"] = getattr(exc, "code", "HOST_UNAVAILABLE")
        (out / f"{case}-{role}.json").write_bytes(encoded(row))
        return row

    with ThreadPoolExecutor(3) as pool:
        rows = list(pool.map(run, schedule))
    costs = [estimate(r["host"], r.get("tokens", {})) for r in rows]
    summary = {
        "attempts": len(rows),
        "errors": sum("error" in r for r in rows),
        "matches": {
            c: sum(r.get("defects") == [] for r in rows if r["case"] == c)
            for c in CASES
        },
        "estimated_yen": str(sum(costs)) if None not in costs else None,
        "invoice_yen": None,
        "human_grades": 0,
    }
    (out / "summary.json").write_bytes(encoded(summary))
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--live", action="store_true", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    exercise(args.out, live=args.live)
