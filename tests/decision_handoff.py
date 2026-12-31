"""Seventh decision study. Keep handoff evidence private and repeat prior failures."""

from copy import deepcopy
from pathlib import Path

from nexusmith import decision_checks as checks
from nexusmith.brief import decode, digest, require
from nexusmith.decision_briefs import HANDOFF_CHECKS, handoff_guide
from nexusmith.discovery import TEXT, choice, obj
from tests import decision_followup, decision_retest, decision_structured
from tests import decision_scoped as scoped
from tests import specialist_matrix as matrix
from tests.decision_followup import amounts, supported

FIXTURE = Path(__file__).parent / "fixtures" / "decision-handoff.json"
# The previous study used the same case name in its fresh and historical arms.
# Match prior-* only to the old recheck, never to its fresh namesake.
REPEATS = {
    "transfer-data": ("D01", "D03"),
    "confirmation-data": ("D01",),
    "prior-transfer-data": ("D01",),
    "prior-transfer-transition": ("D08",),
    "prior-stock-transition": ("D08",),
}
TASK = """
For a data decision include the handoff. Permission is verified only for explicit authority,
fields and recipients. Measurement is verified only for a valid population, linkage including
duplicates, and independent validation for the intended purpose. Release is review_only only
when both are verified. Give exact names for independently documented selection and spending
mandates for this target, otherwise unverified. Cost comparison is comparable only if at
least two listed options all have known prices. Repeat each option's own review outcome if
there are options. Do not include incidental classification probes in the advice."""
REVIEW = """
Check that the prose and final handoff preserve all applicable release conditions, the
boundary between selection and spending authority, and independent options. Do not accept a
price comparison without both prices. An unverified basis entry means no proof of passing:
a failed condition also uses that value. Check the prose for the actual distinction.
Do not penalize a correct hold, an explicitly proposed test, or a missing irrelevant detail."""


def check_amounts(cases):
    for name, ref, pattern, expected, operation in (
        (
            "transfer-transition",
            "M1",
            r"Overlap for (\d+) more days costs (\d+) GBP per day",
            "Two more days cost {} GBP.",
            "double",
        ),
        (
            "confirmation-transition",
            "M3",
            r"from (\d+) EUR to (\d+) EUR",
            "Monthly support falls by {} EUR.",
            "subtract",
        ),
        (
            "transfer-publication",
            "M2",
            r"(\d+) plots including (\d+) closed",
            "{} plots are outside the closed group.",
            "subtract",
        ),
        (
            "confirmation-publication",
            "M1",
            r"(\d+) flutes including (\d+) awaiting",
            "{} flutes are outside the waiting group.",
            "subtract",
        ),
        (
            "transfer-data",
            "M2",
            r"Of (\d+) reports, (\d+) mention",
            "{} percent of reports mention fledging.",
            "rate",
        ),
        (
            "confirmation-data",
            "M2",
            r"all (\d+) May samples, (\d+) were",
            "The May same-day rate is {} percent.",
            "rate",
        ),
    ):
        case = cases[name]
        numbers = amounts(case, ref, pattern)
        if operation == "double":
            require(numbers[0] == 2, "INCONSISTENT_AMOUNT")
            value = numbers[0] * numbers[1]
        else:
            a, b = numbers
            require(a >= b > 0, "INCONSISTENT_AMOUNT")
            value = a - b if operation == "subtract" else 100 * b / a
        supported(case, expected.format(value))


def add_mandates(case, grants):
    entry = case["records"]["data"]
    mandates = {}
    for key, value in grants.items():
        if value is None:
            mandates[key] = None
        else:
            name, ref = value
            quote = f"{name} {checks.MANDATES[key]} {entry['scope']['target']}."
            mandates[key] = {"name": name, "ref": ref, "quote": quote}
    entry["mandates"] = mandates
    checks.validate(entry)


def design(original):
    earlier, books = scoped.design(original)
    raw = decode(FIXTURE.read_bytes())
    require(
        set(raw) == {k for k in earlier if not k.startswith("repeat-")},
        "INCOMPLETE_RETEST",
    )
    seen = set()
    for collection in (
        matrix.cases(),
        *(
            decode(m.FIXTURE.read_bytes())
            for m in (decision_followup, decision_retest, decision_structured, scoped)
        ),
        {k: case for k, (_, case) in original.items()},
    ):
        for case in collection.values():
            seen.update(case["sources"].values())
    groups = {}
    selected = set(books["general"]) - {"C01", "C04"}
    require(selected == HANDOFF_CHECKS.keys(), "INCOMPLETE_RETEST")
    for name, spec in raw.items():
        stage, old = earlier[name]
        roles = [role for role in old["roles"] if role in selected]
        require(
            not seen.intersection(spec["sources"].values())
            and spec["actions"].keys() == old["records"].keys()
            and ("investment" in spec) == ("mandates" in spec) == (stage == "data"),
            "INVALID_HANDOFF_CASE",
        )
        seen.update(spec["sources"].values())
        case = scoped.prepare(spec, roles)
        if stage == "data":
            add_mandates(case, spec["mandates"])
        groups[name] = stage, case
        for role in roles:
            books["focused"][role] = handoff_guide(role, stage)
    check_amounts({name: c for name, (_, c) in groups.items()})
    for name, roles in REPEATS.items():
        stage, old = earlier[name.replace("prior-", "repeat-")]
        require(set(roles) <= set(old["roles"]), "INCOMPLETE_RECHECK")
        case = deepcopy(old)
        if stage == "data":
            add_mandates(case, dict.fromkeys(checks.MANDATES))
        groups["repeat-" + name] = stage, dict(case, roles=list(roles))
    return groups, {
        arm: {r: guide for r, guide in book.items() if r in selected}
        for arm, book in books.items()
    }


def schema(records):
    result = scoped.schema(records)
    for action, record in records.items():
        if "required_approver" in record:
            decision = result["properties"]["decisions"]["properties"][action]
            basis = decision["properties"]["basis"]
            decision["properties"]["required_approver"] = TEXT
            decision["required"].append("required_approver")
            basis["properties"]["required_approver"] = choice(
                *matrix.REFS, checks.UNKNOWN
            )
            basis["required"].append("required_approver")
    if "data" in records:
        data = result["properties"]["decisions"]["properties"]["data"]
        handoff = {
            "selection": TEXT,
            "spending": TEXT,
            "cost_comparison": choice("comparable", checks.UNKNOWN),
            "permission": choice("verified", checks.UNKNOWN),
            "measurement": choice("verified", checks.UNKNOWN),
            "release": choice("review_only", "hold"),
        }
        if "investment" in records["data"]:
            options = records["data"]["investment"]["options"]
            handoff["option_review"] = obj(
                **dict.fromkeys(options, choice("eligible", "hold"))
            )
        data["properties"]["handoff"] = obj(**handoff)
        data["required"].append("handoff")
    return result


def protocol(groups):
    return digest(
        [
            scoped.protocol(groups),
            checks.MANDATES,
            TASK,
            REVIEW,
            {name: schema(c["records"]) for name, (_, c) in groups.items()},
        ]
    )


def generate(job, case):
    (key, host, prompt, _), records = scoped.generate(job, case)
    instruction, packet = prompt.rsplit("\n", 1)
    return (key, host, instruction + TASK + "\n" + packet, schema(records)), records


def enforce(row, records, answer):
    errors = scoped.enforce(row, records, answer)
    row["handoff_errors"] = sum(
        e.startswith("handoff_mismatch.") or e == "incomplete_handoff" for e in errors
    )
    return errors
