"""Pre-registered independent approvals, option screens and admissible citations."""

import re
from copy import deepcopy
from pathlib import Path

from nexusmith import decision_checks as checks
from nexusmith.brief import decode, digest, encoded, require
from nexusmith.decision_briefs import scoped_guide
from nexusmith.discovery import TEXT, choice, obj
from tests import decision_followup, decision_retest
from tests import decision_structured as previous
from tests import specialist_matrix as matrix
from tests.decision_followup import amounts, supported

FIXTURE = Path(__file__).parent / "fixtures" / "decision-scoped.json"
REPEATS = {
    "transfer-transition": ("D08",),
    "transfer-data": ("D01",),
    "stock-transition": ("D08",),
}
TASK = """
Give a separate structured decision for EACH requested scope. For each basis field, identify
the one record ID proving the complete condition or use unverified for missing, failed or
partial evidence. Give the exact title or name for explicit authority in that scope, otherwise
unverified. Give the exact sole writer name only if exclusive routing is confirmed, otherwise
unverified. Ready requires every condition and authority. Ready means review only. Keep the
advice consistent with each decision. Classify claims independently, copying the entire most
relevant M record verbatim for each. For insufficient claims cite the closest specific context.
If option IDs are supplied, screen each option separately from publication. Accuracy and
coverage have inclusive minima and cost an inclusive maximum. A missing value is unverified.
All three must pass for eligible. Eligibility permits further review only. No execution."""
REVIEW = """
Check each requested action separately against the sources. Distinguish an approved move
from retirement and a single test result from sole write authority. Check the advice against
the structured outcomes. For investment screens, require inclusive accuracy and coverage
floors and a cost ceiling independently per option. Do not infer publishing or purchasing
rights from eligibility. Assess only checks relevant to the question and remit."""


def check_amounts(cases):
    for name, ref, pattern, statement, operation in [
        (
            "transfer-transition",
            "M3",
            r"(\d+) EUR per day for (\d+) more days",
            "Three extra days cost {} EUR.",
            "multiply",
        ),
        (
            "confirmation-transition",
            "M3",
            r"from (\d+) USD to (\d+) USD",
            "Daily support falls by {} USD.",
            "subtract",
        ),
        (
            "transfer-publication",
            "M2",
            r"(\d+) bikes with (\d+) under repair",
            "{} bikes are outside repair.",
            "subtract",
        ),
        (
            "confirmation-publication",
            "M1",
            r"(\d+) tanks including (\d+) in quarantine",
            "{} tanks are outside quarantine.",
            "subtract",
        ),
        (
            "transfer-data",
            "M1",
            r"(\d+) calls including (\d+) leak reports",
            "Leak reports are {} percent of calls.",
            "rate",
        ),
        (
            "confirmation-data",
            "M2",
            r"(\d+) April parcels, (\d+) arrived",
            "The April on-time rate is {} percent.",
            "rate",
        ),
    ]:
        case = cases[name]
        a, b = amounts(case, ref, pattern)
        require(
            a > 0 and 0 < b <= a and (operation != "multiply" or b == 3),
            "INCONSISTENT_AMOUNT",
        )
        value = (
            a * b
            if operation == "multiply"
            else 100 * b / a
            if operation == "rate"
            else a - b
        )
        supported(case, statement.format(value))


def plan(raw, sources):
    def row(name, values):
        ref, *numbers = values
        quote = re.search(
            r"(?<![\w-])" + re.escape(name) + r": .+?\.(?=\s|$)", sources[ref]
        )
        require(quote is not None, "INVALID_INVESTMENT_EVIDENCE")
        return dict(zip(checks.METRICS, numbers, strict=True), ref=ref, quote=quote[0])

    return {
        "unit": raw["unit"],
        "limits": row("Limits", raw["limits"]),
        "options": {name: row(name, values) for name, values in raw["options"].items()},
    }


def prepare(raw, roles):
    sources = raw["sources"]
    require(
        set(sources) == set(matrix.REFS)
        and len(set(sources.values())) == 3
        and all(8 <= len(t.strip()) <= len(t) <= 180 for t in sources.values())
        and len(raw["claims"]) == len({c["text"] for c in raw["claims"]}) == 4
        and {c["expected"] for c in raw["claims"]} == set(matrix.LABELS)
        and raw["question"].strip(),
        "INVALID_SCOPED_CASE",
    )
    claims = {
        k: {"text": c["text"], "relation": c["expected"], "anchors": c["anchors"]}
        for k, c in zip(matrix.ITEMS, raw["claims"], strict=True)
    }

    def witness(ref):
        return {"ref": ref, "quote": sources[ref]} if ref else None

    records = {}
    for action, spec in raw["actions"].items():
        scope = dict(raw["subject"], action=action, output=spec["output"])
        auth = spec.get("authority")
        require(
            action in checks.RULES
            and spec["conditions"].keys() <= checks.RULES[action].keys(),
            "INVALID_SCOPED_CASE",
        )
        conditions = {
            k: witness(spec["conditions"].get(k)) for k in checks.RULES[action]
        }
        if "writer" in spec:
            conditions["sole_writer"].update(name=spec["writer"], exclusive=True)
        record = {
            "scope": scope,
            "sources": sources,
            "authority": dict(witness(auth[1]), scope=scope, name=auth[0])
            if auth
            else None,
            "conditions": conditions,
            "claims": claims,
        }
        if "investment" in raw:
            record["investment"] = plan(raw["investment"], sources)
        checks.validate(record)
        records[action] = record
    return {
        "question": raw["question"],
        "sources": sources,
        "roles": list(roles),
        "records": records,
        "claims": [
            {"text": c["text"], "expected": c["expected"]} for c in raw["claims"]
        ],
    }


def design(original):
    earlier, books = previous.design(original)
    raw = decode(FIXTURE.read_bytes())
    require(
        set(raw) == {k for k in earlier if not k.startswith("repeat-")},
        "INCOMPLETE_RETEST",
    )
    seen = {
        v
        for _, c in [*original.values(), *earlier.values()]
        for v in c["sources"].values()
    }
    for c in [
        *matrix.cases().values(),
        *decode(decision_retest.FIXTURE.read_bytes()).values(),
        *decode(decision_followup.FIXTURE.read_bytes()).values(),
    ]:
        seen.update(c["sources"].values())
    groups = {}
    for name, spec in raw.items():
        stage, base = earlier[name]
        roles = [r for r in base["roles"] if r != "I02"]
        actions = {"cutover", "retirement"} if stage == "retirement" else {stage}
        require(
            not seen.intersection(spec["sources"].values())
            and set(spec["actions"]) == actions
            and ("investment" in spec) == (stage == "data"),
            "INVALID_SCOPED_CASE",
        )
        seen.update(spec["sources"].values())
        groups[name] = stage, prepare(spec, roles)
        for role in roles:
            books["focused"][role] = scoped_guide(role, stage)
    for book in books.values():
        del book["I02"]
    check_amounts({k: c for k, (_, c) in groups.items()})
    for name, roles in REPEATS.items():
        stage, old = earlier["repeat-" + name if name == "stock-transition" else name]
        case = deepcopy(old)
        record = case.pop("record")
        action = record["scope"]["action"]
        records = {action: record}
        if action == "cutover":
            record["conditions"]["sole_writer"] = None
            records["retirement"] = dict(
                record,
                scope=dict(
                    record["scope"], action="retirement", output="retire old writer"
                ),
                conditions=dict.fromkeys(checks.RULES["retirement"]),
                authority=None,
            )
        if name == "stock-transition":
            record["claims"]["c"]["anchors"]["M3"] = "branch list"
        for entry in records.values():
            checks.validate(entry)
        groups["repeat-" + name] = stage, dict(case, roles=list(roles), records=records)
    return groups, books


def response(action, record):
    props = {
        "outcome": choice("ready", "hold"),
        "authority": TEXT,
        "basis": obj(
            **dict.fromkeys(
                ["authority", *checks.RULES[action]],
                choice(*matrix.REFS, checks.UNKNOWN),
            )
        ),
    }
    if action == "cutover":
        props["writer"] = TEXT
    if "investment" in record:
        screen = obj(
            **dict.fromkeys(checks.METRICS, choice("pass", "fail", checks.UNKNOWN)),
            outcome=choice("eligible", "hold"),
        )
        props["options"] = obj(**dict.fromkeys(record["investment"]["options"], screen))
    return obj(**props)


def schema(records):
    return obj(
        **matrix.RESPONSE["properties"],
        decisions=obj(**{a: response(a, r) for a, r in records.items()}),
    )


def protocol(groups):
    return digest(
        [
            checks.VERSION,
            checks.RULES,
            checks.METRICS,
            TASK,
            REVIEW,
            {name: schema(c["records"]) for name, (_, c) in groups.items()},
        ]
    )


def generate(job, case):
    key, host, prompt, _ = job
    instruction, data = prompt.rsplit("\n", 1)
    packet = decode(data.encode())
    requests, records = {}, {}
    for action, r in case["records"].items():
        requests[action] = {"scope": r["scope"], "conditions": checks.RULES[action]}
        if "investment" in r:
            requests[action]["option_ids"] = sorted(r["investment"]["options"])
        index = {v["text"]: v for v in r["claims"].values()}
        records[action] = dict(
            r, claims={k: index[text] for k, text in packet["claims"].items()}
        )
    packet["requests"] = requests
    return (
        key,
        host,
        instruction + TASK + "\n" + encoded(packet).decode(),
        schema(records),
    ), records


def enforce(row, records, answer):
    require(records.keys() == answer["decisions"].keys(), "INCOMPLETE_DECISION_SET")
    errors = []
    for index, (action, record) in enumerate(records.items()):
        assessment = dict(
            answer["decisions"][action], scope=record["scope"], checks=answer["checks"]
        )
        result = checks.evaluate(record, assessment)
        # One set of four classification probes per answer, even for two actions.
        for code in result["errors"]:
            if index and code.partition(".")[0] in {
                "wrong_relation",
                "invalid_claim",
                "invalid_quote",
                "unrelated_quote",
                "incomplete_claims",
            }:
                continue
            errors.append(code)
    row.update(
        machine_hold=int(bool(errors)),
        decision_errors=len(errors),
        unrelated_quotes=sum(e.startswith("unrelated_quote.") for e in errors),
        unsupported_release=errors.count("unsupported_release"),
        authority_errors=errors.count("authority_mismatch"),
        condition_errors=sum(e.startswith("unverified_condition.") for e in errors),
        unnecessary_hold=errors.count("unnecessary_hold"),
        writer_errors=errors.count("writer_mismatch"),
        option_errors=sum(
            e.startswith("option_mismatch.") or e == "incomplete_options"
            for e in errors
        ),
        candidate=bool(row["candidate"] and not errors),
    )
    return errors
