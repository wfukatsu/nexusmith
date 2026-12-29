"""Report which uses a checked candidate supports. This module grants and sends nothing."""

from argparse import Namespace
from datetime import date
from hashlib import sha256
from itertools import product
from pathlib import Path

from .brief import Problem, decode, phrase, require
from .distribution import assemble, candidate, verification_inputs
from .release import assess
from .workspace import read_local

OFFLINE = [
    "demo", "example", "evaluate", "run", "status", "resume", "history", "preview", "revise",
    "confirm", "apply", "build", "verify", "review", "package", "plan", "task", "refresh",
    "pilot", "parallel --dry-run", "retention-audit", "candidate", "readiness",
]
SEALED = ["run --sealed", "run --authority", "access-check", "ingest", "extract", "export", "source-check"]
LIVE = ["discover", "parallel", "benchmark", "judge --live"]

# Terms shown with every report. docs/readiness.md explains them for first-time users.
TIERS = {
    "fictional": {
        "label": "Individual fictional case",
        "features": OFFLINE,
        "information": ["fictional", "public"],
        "owner": "The person running the exercise",
        "approvals": [],
        "retention": "Keep in a private local directory. Delete the directory when the exercise ends.",
        "contact": "Plugin maintainer",
        "stop": [
            "Any real customer, employee or internal detail is about to be entered",
            "A step asks for an organization sign-in, a connector or an external destination",
            "The candidate no longer matches its sources",
        ],
    },
    "internal": {
        "label": "Approved internal case",
        "features": [*OFFLINE, *SEALED, *LIVE],
        "information": ["fictional", "public", "internal"],
        "owner": "Named case owner in the approving department",
        "approvals": ["owner", "information_classes", "model_destination", "retention"],
        "retention": "Until the approved retention deadline. Inventory, delete and recheck with retention-audit.",
        "contact": "Case owner, then the information security contact",
        "stop": [
            "A release hold reappears or an approval passes its recheck date",
            "Information outside the approved classes is found in the case",
            "A grant is revoked, the owner changes or the model destination changes",
            "A suspected leak, a wrong recipient or an unexplained file",
        ],
    },
    "customer_trial": {
        "label": "Limited trial in a customer environment",
        "features": [*OFFLINE, *SEALED, *LIVE],
        "information": ["fictional", "public", "customer"],
        "owner": "Named trial owner, with a named customer counterpart",
        "approvals": [
            "owner", "information_classes", "model_destination", "retention",
            "customer_agreement", "trial_scope",
        ],
        "retention": "As agreed with the customer. Delete at the end of the trial and report the recheck.",
        "contact": "Trial owner, the customer counterpart, then information security and legal",
        "stop": [
            "Any internal stop condition",
            "The customer withdraws or the agreed period, participants or environment change",
            "Material would leave the agreed environment",
        ],
    },
}
CLASSES = frozenset(("fictional", "public", "internal", "confidential", "customer", "personal"))
TOPICS = frozenset((*TIERS["customer_trial"]["approvals"], "confidential_use"))
RECORDS = ("access_audit", "recovery")
AREAS = ("candidate", "content", "dependencies_rights", "vulnerabilities", "compatibility", *RECORDS)
KNOWN = {
    "unverified build": "candidate",
    "unexpected files": "candidate",
    "content_clean": "content",
    "incomplete inventory": "dependencies_rights",
    "licenses_ok": "dependencies_rights",
    "origin_verified": "dependencies_rights",
    "third-party rights and name review pending": "dependencies_rights",
    "incomplete compatibility matrix": "compatibility",
}


def configure(commands):
    p = commands.add_parser(
        "readiness",
        help="Show which uses a checked candidate supports and why the others are held",
    )
    p.add_argument("root", type=Path)
    p.add_argument("candidate", type=Path, help="Directory written by candidate --out")
    p.add_argument(
        "--evidence", type=Path,
        help="The evidence used to build the candidate, optionally with a rollout section",
    )
    p.set_defaults(handler=readiness)


def supplement(path):
    """Read the optional rollout section. Malformed input stops the report instead of being skipped."""
    data = decode(read_local(path.parent, path.name)).get("rollout") if path else None
    if data is None:
        return {"synthetic": None, "records": [], "decisions": [], "uses": []}
    shapes = {
        "records": {"area": str, "candidate": str, "passed": bool, "file": str, "file_sha256": str},
        "decisions": {
            "tier": str, "topic": str, "state": str, "approver": str,
            "reference": str, "recheck": str, "candidate": str,
        },
        "uses": {"tier": str, "information": list},
    }
    require(
        isinstance(data, dict)
        and set(data) == {"synthetic", *shapes}
        and type(data["synthetic"]) is bool
        and all(
            isinstance(data[key], list)
            and all(
                isinstance(row, dict)
                and set(row) == set(shape)
                and all(type(row[field]) is kind for field, kind in shape.items())
                for row in data[key]
            )
            for key, shape in shapes.items()
        )
        and all(row["area"] in RECORDS for row in data["records"])
        and all(
            row["tier"] in TIERS
            and row["topic"] in TOPICS
            and row["state"] in ("approved", "pending", "rejected")
            for row in data["decisions"]
        )
        and all(
            row["tier"] in TIERS and row["information"] and CLASSES.issuperset(row["information"])
            for row in data["uses"]
        ),
        "INVALID_ROLLOUT_EVIDENCE",
    )
    return data


def record_holds(area, rows, folder, digest):
    """Every listed record must pass for this archive. One good record cannot hide a bad one."""
    rows = [row for row in rows if row["area"] == area]
    holds = [] if rows else ["no record for this candidate"]
    for row in rows:
        if row["candidate"] != digest:
            holds.append("record for a different candidate")
        elif row["passed"] is not True:
            holds.append("recorded check did not pass")
        else:
            try:
                unchanged = sha256(read_local(folder, row["file"])).hexdigest() == row["file_sha256"]
            except (OSError, Problem):
                unchanged = False
            if not unchanged:
                holds.append("record file missing or changed")
    return holds


def approval(rows, digest, today):
    """Return why a decision does not count, or None for a current approval of this archive."""
    if len(rows) != 1:
        return "conflicting decisions" if rows else "no decision recorded"
    row = rows[0]
    if row["state"] != "approved":
        return row["state"]
    if not (phrase(row["approver"]) and phrase(row["reference"], 300)):
        return "approval without an approver or a reference"
    if row["candidate"] != digest:
        return "approval for a different candidate"
    try:
        current = date.fromisoformat(row["recheck"]) > date.fromisoformat(today)
    except ValueError:
        current = False
    return None if current else "approval past its recheck date"


def decide(areas, rollout, digest, today, distribution="held"):
    """Apply one rule set to every tier. Only candidate defects stop a fictional exercise."""
    open_items = [{"area": area, "reason": reason} for area in AREAS for reason in areas[area]]
    result = {}
    for tier, terms in TIERS.items():
        local = tier == "fictional"
        holds = [item for item in open_items if not local or item["area"] == "candidate"]
        decisions = {}
        for topic in (*terms["approvals"], "confidential_use"):
            rows = [r for r in rollout["decisions"] if (r["tier"], r["topic"]) == (tier, topic)]
            if topic != "confidential_use" or rows:
                decisions[topic] = approval(rows, digest, today) or "approved"
        for topic in terms["approvals"]:
            if decisions[topic] != "approved":
                holds.append({"area": "approvals", "reason": f"{topic}: {decisions[topic]}"})
        allowed = set(terms["information"])
        if not local and decisions.get("confidential_use") == "approved":
            allowed.add("confidential")
        used = {name for row in rollout["uses"] if row["tier"] == tier for name in row["information"]}
        for name in sorted(used - allowed):
            holds.append({"area": "information", "reason": f"unapproved use of {name} information"})
        if not local:
            if rollout["synthetic"] is not False:
                holds.append(
                    {"area": "approvals", "reason": "no organization evidence, or synthetic evidence only"}
                )
            if tier == "customer_trial" and distribution == "held":
                holds.append({"area": "candidate", "reason": "distribution held"})
        result[tier] = {
            "use": "held" if holds else "allowed",
            "holds": holds,
            # Shown so that an allowed exercise never reads as a cleared release.
            "carried": [item for item in open_items if item not in holds],
            "decisions": decisions,
            **terms,
        }
    return result


def readiness(args, today=None):
    today = today or date.today().isoformat()
    folder = args.candidate
    checked = candidate(Namespace(root=args.root, out=None, check=folder, evidence=args.evidence))
    release, bundle, _ = assemble(args.root)
    require(release.sha256 == checked["sha256"], "CANDIDATE_MISMATCH")
    release, scan, runs = verification_inputs(release, args.evidence)
    # Stored exceptions may have expired since the candidate was built. Keep both sets of holds.
    blockers = dict.fromkeys([*checked["blockers"], *assess(release, bundle, scan, runs, today)])
    rollout = supplement(args.evidence)

    areas = {area: [] for area in AREAS}
    for blocker in blockers:
        # Scan coverage errors have no fixed wording. An unknown hold still stops every real use.
        areas[KNOWN.get(blocker, "vulnerabilities")].append(blocker)
    passed = {(r.host, r.old_case, r.action) for r in runs if r.passed is True and r.proof}
    restore = set(product(release.hosts, release.old_cases, ("recover", "rollback")))
    if not restore or not restore <= passed:
        areas["recovery"].append("recovery and rollback not shown on every host and earlier case")
    for area in RECORDS:
        origin = args.evidence.parent if args.evidence else folder
        areas[area].extend(record_holds(area, rollout["records"], origin, release.sha256))

    def stored(name):
        return {"file": name, "sha256": sha256(read_local(folder, name)).hexdigest()}

    report = [{"file": scan.report, "sha256": scan.report_sha256}] if scan.report else []
    proof = {
        "candidate": [stored("plugin.zip"), stored("verification.json")],
        "content": report,
        "dependencies_rights": [stored("inventory.json"), stored("sbom.cdx.json")],
        "vulnerabilities": report,
        "compatibility": sorted({r.proof for r in runs if r.proof}),
        **{
            area: [
                {"file": row["file"], "sha256": row["file_sha256"]}
                for row in rollout["records"]
                if row["area"] == area
            ]
            for area in RECORDS
        },
    }
    return {
        "sha256": release.sha256,
        "version": release.version,
        "checked_at": decode(read_local(folder, "verification.json"))["checked_at"],
        "assessed_at": today,
        "distribution": checked["distribution"],
        "synthetic": rollout["synthetic"],
        "components": len(release.components),
        "unasserted_licenses": [c.name for c in release.components if c.license == "NOASSERTION"],
        "hosts": list(release.hosts),
        "old_cases": list(release.old_cases),
        "findings": [
            {"identifier": f.identifier, "exception": bool(f.exception)} for f in scan.findings
        ],
        "evidence": {
            area: {"status": "held" if areas[area] else "shown", "holds": areas[area], "proof": proof[area]}
            for area in AREAS
        },
        "tiers": decide(areas, rollout, release.sha256, today, checked["distribution"]),
        "authorization": "none. This report records evidence and decisions made elsewhere.",
    }
