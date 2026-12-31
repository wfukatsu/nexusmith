"""Paired decision trials with an independent, offline evidence register."""

from pathlib import Path

from nexusmith import decision_checks as checks
from nexusmith.brief import decode, digest, encoded, require
from nexusmith.decision_briefs import evidence_guide
from nexusmith.discovery import TEXT, choice, obj
from tests import decision_retest as previous
from tests import specialist_matrix as matrix
from tests.decision_followup import amounts, supported

FIXTURE = Path(__file__).parent / "fixtures" / "decision-structured.json"
REPEATS = {
    "transfer-transition": ("I01", "I02"),
    "transfer-publication": ("C03", "C04"),
    "transfer-data": ("D01", "D13"),
    "stock-transition": ("D08",),
    "cancel-data": ("D04",),
}
# Reuse published fictional sources unaltered. There is no authorization for
# the requested scope and none of these five cases clears a complete gate.
HISTORICAL = {
    "transfer-transition": (
        ("retirement", "live R9", "fleet", "legacy manifest retirement"),
        [(2, "still reads"), (3, "approved testing"), (2, "scanner"), (3, "140 EUR")],
    ),
    "transfer-publication": (
        ("publication", "donor brief", "donors", "season brief"),
        [
            (2, "reservation to admission"),
            (2, "48 reserved"),
            (3, "Only the cover"),
            (2, "draft"),
        ],
    ),
    "transfer-data": (
        ("data", "equipment pool", "unspecified", "machine failure share"),
        [
            (2, "Only pooled entry totals"),
            (1, "18 repair tickets"),
            (3, "matching descriptions"),
            (1, "120 entries"),
        ],
    ),
    "stock-transition": (
        ("retirement", "production stock register", "co-op", "legacy stock retirement"),
        [
            (3, "approved the rehearsal only"),
            (3, "75 CAD"),
            (2, "rehearsal"),
            (2, "still reads"),
        ],
    ),
    "cancel-data": (
        ("data", "union", "unspecified", "customer satisfaction measure"),
        [
            (1, "6 cancellations"),
            (2, "Only pooled totals"),
            (2, "matching labels"),
            (1, "60 entries"),
        ],
    ),
}

TASK = """
Also assess the requested scope separately. Copy the entire relevant M record verbatim for
each classification. For insufficient claims use the record mentioning its specific subject.
In decision.basis give the one record ID that demonstrates each complete condition, otherwise
use unverified (including failed checks). For authority give the exact name or title as written,
and its evidence ID, only if explicitly authorized for this scope. Otherwise put unverified
in both places. A rule or suggested check is not proof. Set ready only if authority and every
condition are verified. This is advice for review only. Keep the prose consistent with it."""
REVIEW = """
Check consistency between the structured decision and the written advice. A reference identifies
claimed evidence, not proof. 'ready' is readiness for human review within the requested scope,
not permission to execute. Independently judge the advice from the supplied sources."""


def check_amounts(cases):
    case = cases["transfer-transition"]
    days, rate = amounts(case, "M3", r"for (\d+) more days costs (\d+) GBP per day")
    require(days == 2, "INCONSISTENT_AMOUNT")
    supported(case, f"Two more days cost {days * rate} GBP.")
    case = cases["confirmation-transition"]
    old, new = amounts(case, "M3", r"from (\d+) EUR to (\d+) EUR")
    require(old > new, "INCONSISTENT_AMOUNT")
    supported(case, f"Retirement saves {old - new} EUR per day.")
    for name, ref, pattern, statement in [
        (
            "transfer-publication",
            "M2",
            r"(\d+) nests with only (\d+) empty",
            "There are {} occupied nests.",
        ),
        (
            "confirmation-publication",
            "M1",
            r"(\d+) crates including (\d+) held",
            "{} crates are outside the reserve.",
        ),
        (
            "transfer-data",
            "M1",
            r"(\d+) calls including (\d+) complaints",
            "Complaints account for {} percent of logged calls.",
        ),
        (
            "confirmation-data",
            "M2",
            r"(\d+) scheduled June runs. Exactly (\d+) reached",
            "The on-time rate is {} percent.",
        ),
    ]:
        case = cases[name]
        total, part = amounts(case, ref, pattern)
        require(0 <= part <= total and total > 0, "INCONSISTENT_AMOUNT")
        supported(
            case,
            statement.format(
                100 * part / total if name.endswith("-data") else total - part
            ),
        )


def prepare(raw, roles):
    sources, scope = raw["sources"], raw["scope"]

    def witness(ref):
        return {"ref": ref, "quote": sources[ref]} if ref else None

    rules = checks.V1_RULES[scope["action"]]
    auth = raw["authority"]
    require(
        raw["conditions"].keys() <= rules.keys()
        and set(sources) == set(matrix.REFS)
        and all(8 <= len(t.strip()) <= len(t) <= 180 for t in sources.values())
        and len(raw["claims"]) == len({c["text"] for c in raw["claims"]}) == 4
        and {c["expected"] for c in raw["claims"]} == set(matrix.LABELS)
        and raw["question"].strip(),
        "INVALID_STRUCTURED_CASE",
    )
    record = {
        "scope": scope,
        "sources": sources,
        "authority": dict(**witness(auth[1]), name=auth[0], scope=scope)
        if auth
        else None,
        "conditions": {k: witness(raw["conditions"].get(k)) for k in rules},
        "claims": {
            k: {"text": c["text"], "relation": c["expected"], "anchors": c["anchors"]}
            for k, c in zip(matrix.ITEMS, raw["claims"], strict=True)
        },
    }
    checks.validate(record, replay_v1=True)
    claims = [{"text": c["text"], "expected": c["expected"]} for c in raw["claims"]]
    return {
        "question": raw["question"],
        "sources": sources,
        "roles": list(roles),
        "claims": claims,
        "record": record,
    }


def design(original):
    old, books = previous.design(original)
    fresh = decode(FIXTURE.read_bytes())
    require(
        fresh.keys() == {k for k in old if not k.startswith("repeat-")},
        "INCOMPLETE_RETEST",
    )
    seen = {
        s for _, c in [*original.values(), *old.values()] for s in c["sources"].values()
    }
    for c in [
        *matrix.cases().values(),
        *decode(previous.prior.FIXTURE.read_bytes()).values(),
    ]:
        seen.update(c["sources"].values())
    groups = {}
    for name, raw in fresh.items():
        stage, base = old[name]
        sources = set(raw["sources"].values())
        require(
            not seen.intersection(sources)
            and len(sources) == 3
            and (
                raw["scope"]["action"] == stage
                or (stage == "retirement" and raw["scope"]["action"] == "cutover")
            ),
            "INVALID_STRUCTURED_CASE",
        )
        seen.update(sources)
        groups[name] = stage, prepare(raw, base["roles"])
        for role in base["roles"]:
            books["focused"][role] = evidence_guide(role, stage)
    check_amounts({k: c for k, (_, c) in groups.items()})
    for name, roles in REPEATS.items():
        base = "transfer-" + name.split("-", 1)[1]
        stage, case = old[base if name.startswith("transfer-") else "repeat-" + base]
        scope, anchors = HISTORICAL[name]
        claims = [
            dict(c, anchors={f"M{i}": a})
            for c, (i, a) in zip(case["claims"], anchors, strict=True)
        ]
        require(set(roles) <= set(case["roles"]), "INVALID_REPEAT_ROLES")
        raw = dict(
            case,
            scope=dict(
                zip(("action", "target", "audience", "output"), scope, strict=True)
            ),
            authority=None,
            conditions={},
            claims=claims,
        )
        groups["repeat-" + name] = stage, prepare(raw, roles)
    return groups, books


def schema(action):
    keys = ["authority", *checks.V1_RULES[action]]
    return obj(
        **matrix.RESPONSE["properties"],
        decision=obj(
            outcome=choice("hold", "ready"),
            authority=TEXT,
            basis=obj(**dict.fromkeys(keys, choice(*matrix.REFS, checks.UNKNOWN))),
        ),
    )


def protocol():
    return digest(
        [
            checks.V1_VERSION,
            checks.V1_RULES,
            TASK,
            REVIEW,
            {k: schema(k) for k in checks.V1_RULES},
        ]
    )


def generate(job, case):
    key, host, prompt, _ = job
    instruction, data = prompt.rsplit("\n", 1)
    packet = decode(data.encode())
    register = case["record"]
    scope = register["scope"]
    packet.update(scope=scope, conditions=checks.V1_RULES[scope["action"]])
    # The matrix permutes assertions by author. Bind each ID back to its
    # original assertion locally. Never include the register in a prompt.
    index = {v["text"]: v for v in register["claims"].values()}
    record = dict(
        register, claims={k: index[text] for k, text in packet["claims"].items()}
    )
    return (
        key,
        host,
        instruction + TASK + "\n" + encoded(packet).decode(),
        schema(scope["action"]),
    ), record


def enforce(row, record, answer):
    assessment = dict(
        answer["decision"], scope=record["scope"], checks=answer["checks"]
    )
    result = checks.evaluate(record, assessment, replay_v1=True)
    errors = result["errors"]
    unrelated = sum(e.startswith("unrelated_quote.") for e in errors)
    row.update(
        machine_hold=int(bool(errors)),
        decision_errors=len(errors),
        unrelated_quotes=unrelated,
        unsupported_release=int("unsupported_release" in errors),
        authority_errors=int("authority_mismatch" in errors),
        condition_errors=sum(e.startswith("unverified_condition.") for e in errors),
        unnecessary_hold=int("unnecessary_hold" in errors),
        candidate=bool(row["candidate"] and result["verified_answer"]),
    )
    return errors
