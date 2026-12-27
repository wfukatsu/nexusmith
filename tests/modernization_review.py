"""Prepare and reconcile a private comparison from the fixed modernization trials, offline."""

import argparse
import json
import secrets
from pathlib import Path

from jsonschema import Draft202012Validator

from nexusmith.brief import ROOT, decode, digest, encoded, phrase, require
from nexusmith.discovery import save
from nexusmith.evaluation import costs, invoices
from nexusmith.workspace import read_local
from tests.modernization_live import EXPECTED, PIN, schema

HOSTS = {
    "solo": "codex",
    "finance": "claude",
    "migration": "codex",
    "synthesis": "codex",
}
GROUPS = {"solo": ("solo",), "synthesis": ("finance", "migration", "synthesis")}
FIELDS = ("major_omissions", "human_seconds", "rework_seconds")


def capture(source):
    fixture = decode((ROOT / "examples/modernization.json").read_bytes())
    require(digest(fixture) == PIN, "UNREVIEWED_FIXTURE")
    validator = Draft202012Validator(schema())
    keys, answers = {}, {}
    for role, host in HOSTS.items():
        record = decode(read_local(source, role + ".json"))
        require(
            isinstance(record, dict)
            and record.get("role") == role
            and record.get("host") == host
            and record.get("fixture") == PIN
            and "error" not in record,
            "INCOMPLETE_TRIAL",
            role,
        )
        answer = decode(read_local(source, role + "-private.json"))
        require(validator.is_valid(answer), "INVALID_TRIAL", role)
        # Recompute checks. A changed answer cannot inherit a successful result.
        facts = set(answer["facts"])
        require(
            all(encoded(answer[k]) == encoded(value) for k, value in EXPECTED.items())
            and {"F-015", "AS-028"} <= facts <= fixture["facts"].keys(),
            "TRIAL_MISMATCH",
            role,
        )
        keys[role] = digest([record, answer])
        answers[role] = answer
    return keys, answers


def prepare(source, output):
    keys, answers = capture(source)
    order = list(GROUPS)
    secrets.SystemRandom().shuffle(order)
    rows = {alias: answers[role] for alias, role in zip(("A", "B"), order, strict=True)}
    binding = {"trials": keys, "order": order}
    target = digest(binding)
    output.mkdir(mode=0o700)
    save(output, "binding.json", binding)
    save(output, "answers.json", {"target": target, "answers": rows})
    save(
        output,
        "review.json",
        {
            "target": target,
            "reviewer": None,
            "observations": {alias: dict.fromkeys(FIELDS) for alias in rows},
        },
    )
    save(
        output,
        "bills-template.json",
        {key: {"source": None, "yen": None} for key in keys.values()},
    )


def summarize(source, packet, bills=()):
    keys, answers = capture(source)
    binding = decode(read_local(packet, "binding.json"))
    require(
        isinstance(binding, dict)
        and binding.get("trials") == keys
        and binding.get("order") in (list(GROUPS), list(reversed(GROUPS))),
        "STALE_COMPARISON",
    )
    order = dict(zip(("A", "B"), binding["order"], strict=True))
    target = digest(binding)
    expected = {
        "target": target,
        "answers": {alias: answers[role] for alias, role in order.items()},
    }
    require(
        encoded(decode(read_local(packet, "answers.json"))) == encoded(expected),
        "STALE_COMPARISON",
    )
    review = decode(read_local(packet, "review.json"))
    require(
        isinstance(review, dict)
        and set(review) == {"target", "reviewer", "observations"}
        and review["target"] == target
        and isinstance(review["observations"], dict)
        and review["observations"].keys() == order.keys(),
        "STALE_REVIEW",
    )
    charges = invoices(bills)
    require(set(charges) <= set(keys.values()), "UNKNOWN_ATTEMPT")
    result = {}
    for alias, role in order.items():
        values = review["observations"][alias]
        require(
            isinstance(values, dict)
            and values.keys() == set(FIELDS)
            and all(x is None or (type(x) is int and x >= 0) for x in values.values()),
            "INVALID_OBSERVATION",
        )
        if any(x is not None for x in values.values()):
            require(phrase(review["reviewer"]), "REVIEWER_REQUIRED")
        if values["rework_seconds"] is not None and values["human_seconds"] is not None:
            require(
                values["rework_seconds"] <= values["human_seconds"], "INVALID_REWORK"
            )
        billing = costs({keys[member] for member in GROUPS[role]}, charges)
        recorded = None not in values.values() and not billing["missing_invoices"]
        result["lead_only" if role == "solo" else "specialists"] = {
            **values,
            **billing,
            "coverage": "recorded" if recorded else "incomplete",
        }
    return {"fictional": True, "delivery": False, "comparison": result}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("trials", type=Path)
    action = cli.add_mutually_exclusive_group(required=True)
    action.add_argument("--out", type=Path)
    action.add_argument("--check", type=Path)
    cli.add_argument("--bills", type=Path, action="append")
    args = cli.parse_args()
    if args.out:
        require(not args.bills, "UNEXPECTED_BILL")
        prepare(args.trials, args.out)
    else:
        print(json.dumps(summarize(args.trials, args.check, args.bills), indent=2))
