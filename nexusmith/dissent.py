"""Track a disagreement between actual independent submissions across host sessions."""

import re
from pathlib import Path

from .brief import decode, digest, phrase, require
from .changes import result, source_holds
from .organization import access
from .specialists import stage
from .workspace import Workspace

DIMENSIONS = ("scope", "period", "unit", "assumption", "criterion")


def active(state, item):
    return item["content_rev"] == state["content_rev"] and all(
        state["submissions"].get(claim["task"], {}).get("run_ref") == claim["run"]
        for claim in item["claims"]
    )


def current(state):
    """Never forward a withdrawn claim or a superseded specialist assessment."""
    return [item for item in state.get("dissent", {}).values() if active(state, item)]


def require_settled(state):
    for item in state.get("dissent", {}).values():
        if item["severity"] in ("major", "critical") and not item.get("resolution"):
            require(False, "UNRESOLVED_DISSENT", item["id"])


def open_issue(state, record, refs):
    claims = []
    require(isinstance(record["claims"], list) and 2 <= len(record["claims"]) <= 12)
    for submitted in record["claims"]:
        task = submitted["task"]
        note = state["submissions"].get(task)
        require(
            note
            and stage(note["role"]) == "analysis"
            and submitted["run"] == note["run_ref"],
            "STALE_SUBMISSION",
        )
        require(
            note["basis_refs"] and set(note["basis_refs"]) <= refs.keys(),
            "STALE_SOURCE",
        )
        dimensions = submitted["dimensions"]
        require(
            set(dimensions) == set(DIMENSIONS)
            and all(phrase(v, 80) for v in dimensions.values())
        )
        claims.append(
            {
                "task": task,
                "run": note["run_ref"],
                "role": note["role"],
                "claim": note["finding"],
                "basis_refs": note["basis_refs"],
                "counterexamples": note.get("counterevidence", []),
                "dimensions": dimensions,
            }
        )
    require(
        len({row["role"] for row in claims}) == len(claims),
        "INDEPENDENT_SUBMISSIONS_REQUIRED",
    )
    causes = [k for k in DIMENSIONS if len({c["dimensions"][k] for c in claims}) > 1]
    if not causes or "criterion" in causes:
        route = "ask"
    elif "period" in causes or "assumption" in causes:
        route = "evidence"
    else:
        route = "recalculate"
    severity = record["severity"]
    require(severity in ("minor", "major", "critical"))
    require(phrase(record["owner"]) and phrase(record["needed"], 300))
    require(type(record["max_checks"]) is int and 1 <= record["max_checks"] <= 3)
    require(
        type(record["budget"]) is int and 0 <= record["budget"] <= state["balance"],
        "BUDGET_EXCEEDED",
    )
    return {
        "id": record["id"],
        "question": state["question"],
        "claims": claims,
        "causes": causes or ["unknown"],
        "route": route,
        "needed": record["needed"],
        "owner": record["owner"],
        "severity": severity,
        "content_rev": state["content_rev"],
        "max_checks": record["max_checks"],
        "budget": record["budget"],
        "checks": [],
        "opening": digest(record),
    }


def investigate(state, item, record, refs):
    """Recalculate or retrieve already approved local rows only. No connector or model calls."""
    require(item["route"] != "ask", "HUMAN_ANSWER_REQUIRED")
    require(len(item["checks"]) < item["max_checks"], "CHECK_LIMIT")
    charge = record["units"]
    require(
        type(charge) is int
        and 0 <= charge <= state["balance"]
        and charge + sum(row["units"] for row in item["checks"]) <= item["budget"],
        "BUDGET_EXCEEDED",
    )
    requested = record["refs"]
    require(
        isinstance(requested, list)
        and 1 <= len(requested) <= 12
        and len(requested) == len(set(requested))
        and set(requested) <= refs.keys(),
        "SCOPE_DENIED",
        status="denied",
    )
    findings = []
    for key in sorted(requested):
        row = refs[key]
        if item["route"] == "evidence":
            require(row["type"] in ("fact", "assumption"), "EVIDENCE_REQUIRED")
        findings.append(
            {
                k: row[k]
                for k in ("ref", "unit", "exact", "basis_refs", "source")
                if k in row
            }
        )
    require(
        all(ex["observations"] != findings for ex in item["checks"]), "DUPLICATE_CHECK"
    )
    state["balance"] -= charge
    item["checks"].append(
        {"observations": findings, "units": charge, "receipt": digest(record)}
    )


def resolve(item, record):
    require(item["route"] == "ask" or item["checks"], "CHECK_REQUIRED")
    require(
        phrase(record["reason"], 500) and phrase(record["uncertainty"], 300),
        "REASON_REQUIRED",
    )
    outcomes = record["dispositions"]
    require(
        outcomes.keys() == {row["run"] for row in item["claims"]}
        and all(v in ("accept", "reject", "defer") for v in outcomes.values()),
        "INCOMPLETE_DISPOSITION",
    )
    require(
        "accept" in outcomes.values() and "defer" not in outcomes.values(),
        "UNRESOLVED_DISSENT",
    )
    item["resolution"] = {
        "reason": record["reason"],
        "uncertainty": record["uncertainty"],
        "dispositions": outcomes,
        "receipt": digest(record),
    }


def apply(state, record):
    require(
        record["project_uid"] == state["project_uid"]
        and record["content_rev"] == state["content_rev"],
        "STALE_REVISION",
    )
    require(
        record["disclosure"] == "internal"
        and state["brief"].get("scope", "internal") == "internal",
        "SCOPE_DENIED",
        status="denied",
    )
    key = record["id"]
    require(re.fullmatch(r"DS-\d{3,6}", key), "INVALID_REFERENCE")
    entries = state.setdefault("dissent", {})
    item = entries.get(key)
    if item and active(state, item):
        receipts = {
            item["opening"],
            *(c["receipt"] for c in item["checks"]),
            item.get("resolution", {}).get("receipt"),
        }
        if digest(record) in receipts:
            return {"reused": True, "item": item}, False
    require(
        not state.get("bundle") or state["bundle"]["rev"] != state["content_rev"],
        "NEW_REVISION_REQUIRED",
    )
    refs = {v["ref"]: v for v in result(state)["rows"].values()}
    if record["action"] == "open":
        require(not item or not active(state, item), "DUPLICATE_DISSENT")
        item = open_issue(state, record, refs)
        entries[key] = item
    else:
        require(
            item and active(state, item) and not item.get("resolution"),
            "INACTIVE_DISSENT",
        )
        if record["action"] == "check":
            investigate(state, item, record, refs)
        else:
            require(record["action"] == "resolve", "INVALID_REQUEST")
            resolve(item, record)
    # Any new disagreement or disposition needs a fresh synthesis and independent challenge.
    for task, ticket in state["tasks"].items():
        if stage(ticket["role"]) != "analysis":
            state["submissions"].pop(task, None)
            state["executions"].pop(task, None)
    for approval in ("recommendation", "production", "review", "handover"):
        state["confirmations"].pop(approval, None)
    state.update(review=None, package=None)
    return {"reused": False, "item": item, "remaining": state["balance"]}, True


def command(args):
    from .parallel import coordinator
    from .service import request

    workspace = Workspace(args.workspace)
    with coordinator(workspace):
        state = workspace.read()
        require(not source_holds(workspace, state), "SOURCE_UNVERIFIED")
        if not args.record:
            return {
                "status": "ok",
                "project_uid": state["project_uid"],
                "content_rev": state["content_rev"],
                "analyses": [
                    {
                        "task": key,
                        "run": note["run_ref"],
                        "role": note["role"],
                        "claim": note["finding"],
                        "basis_refs": note["basis_refs"],
                    }
                    for key, note in state["submissions"].items()
                    if stage(note["role"]) == "analysis"
                ],
                "result": current(state),
                "rebind": [
                    item["id"]
                    for item in state.get("dissent", {}).values()
                    if not active(state, item) and not item.get("resolution")
                ],
            }
        record = decode(workspace.read_file(workspace.inbox, args.record, 200_000))
        action = (
            "decision.record" if record["action"] == "resolve" else "resource.receive"
        )
        access(state, "approve" if action == "decision.record" else "edit")

        def update(s, req):
            require(s["workflow_rev"] == state["workflow_rev"], "STALE_REVISION")
            require(not source_holds(workspace, s), "SOURCE_UNVERIFIED")
            return apply(s, record)

        return workspace.transact(
            request(state, action, dissent=digest(record)), update
        )


def configure(commands):
    parser = commands.add_parser(
        "dissent", help="Record, inspect or settle conflicting specialist findings"
    )
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--record", help="Project inbox filename")
    parser.set_defaults(handler=command)
