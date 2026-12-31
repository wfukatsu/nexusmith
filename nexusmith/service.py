"""The host-neutral action boundary. Only local drafts, never network delivery."""

import base64
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator

from . import assurance, handover, staffing
from .brief import (
    Problem,
    compute,
    decode,
    digest,
    phrase,
    proposal_team,
    require,
    require_current_selection,
)
from .changes import (
    apply,
    next_op,
    observe,
    preview,
    require_active_inputs,
    result,
    source_action,
    source_holds,
)
from .changes import current as current_source
from .contracts import Action
from .edits import edit, edit_scope, require_active_artifact
from .exchange import generate
from .inspection import inspect
from .render import FILES, VIDEO, has_formula_links, render

EXIT = {
    "ok": 0,
    "partial": 10,
    "needs_input": 11,
    "needs_approval": 12,
    "denied": 20,
    "conflict": 21,
    "unsupported": 22,
    "failed": 23,
    "unknown": 24,
}


@lru_cache
def validator(action):
    return Draft202012Validator({"$defs": generate()["$defs"], "$ref": "#/$defs/" + action})


def failure(error, op="OP-000"):
    if not isinstance(op, str) or not re.fullmatch(r"OP-[0-9]{3,}", op):
        op = "OP-000"
    retry = {
        "conflict": "after_refresh",
        "needs_input": "after_input",
        "needs_approval": "after_input",
        "unknown": "after_reconcile",
    }.get(error.status, "never")
    issue = {
        "code": error.code,
        "affected_refs": error.refs,
        "retry": retry,
        "next_action": "approval.record" if error.status == "needs_approval" else "project.status",
    }
    if error.path:
        issue["path"] = error.path
    return {"status": error.status, "committed": False, "operation_id": op, "result": None, "issues": [issue]}


def verify(workspace, state):
    bundle = state.get("bundle")
    require(bundle, "NO_ARTIFACT")
    report = result(state)
    problems = inspect(
        workspace.files(bundle),
        state["brief"],
        report,
        state["content_rev"],
        bundle["media"],
        bundle["hashes"],
        legacy="template" not in bundle,
        prior_template=bundle.get("template") == "en-v1",
        prior_visual=not bundle.get("visuals"),
        prior_design=bundle.get("visuals") is True,
        overview=bundle.get("visuals") == 3,
        formula_links=has_formula_links(bundle),
    )
    if bundle["rev"] != state["content_rev"]:
        problems.append({"code": "STALE_REVISION"})
    if source_holds(workspace, state):
        problems.append({"code": "SOURCE_UNVERIFIED"})
    return problems


def require_verified_draft(workspace, state):
    bundle = state.get("bundle")
    require(bundle and bundle["rev"] == state["content_rev"], "VERIFIED_DRAFT_REQUIRED")
    problems = verify(workspace, state)
    if problems:
        item = next((p for p in problems if "ref" in p), None)
        if item:
            raise Problem("VERIFIED_DRAFT_REQUIRED", item["file"] + "#" + item["path"], refs=[item["ref"]])
        raise Problem("VERIFIED_DRAFT_REQUIRED")


def challenge(state, key):
    if key in state["changes"] or key in state["edits"]:
        item = state["changes"].get(key) or state["edits"][key]
        require(
            item.get("base", item.get("rev")) == state["content_rev"], "STALE_REVISION", status="conflict"
        )
        return item["intent"], {k: v for k, v in item.items() if k not in ("spec", "versions", "seen")}
    require(
        key in {"question", "recommendation", "plan", "production", "review", "handover"},
        "INVALID_REFERENCE",
    )
    info = {
        "project": state["project_uid"],
        "question": state["question"],
        "revision": state["content_rev"],
        "confirmation": key,
        "scope": digest([state["sources"], state["imports"]])
        if state.get("imports")
        else digest(state["sources"]),
    }
    if key != "question":
        report = result(state)
        if key in ("recommendation", "production", "review", "handover"):
            require_current_selection(report)
        info["workflow"] = state.get("workflow_id")
        info.update(
            recommendation=report["recommendation"],
            criteria=report["criteria"],
            alternative=state["brief"]["alternative"],
            challenge=state["brief"]["challenge"],
            evidence={k: [v["ref"], v["display"]] for k, v in report["rows"].items()},
        )
    if key in ("plan", "production"):
        require(state.get("tasks"), "PLAN_REQUIRED")
        info["tasks"] = state.get("tasks", {})
        info["goal"] = state["goal"]
        info["stages"] = state["stages"]
        if state.get("selection"):
            info["selection"] = state["selection"]
    if key in ("recommendation", "production"):
        info["advice"] = {
            k: v
            for k, v in state["submissions"].items()
            if v["role"] not in ("Q03", "Q04") and not v["role"].startswith("C")
        }
    if key in ("review", "handover"):
        require(state.get("bundle") and state["bundle"]["rev"] == state["content_rev"], "NO_ARTIFACT")
        info["files"] = state["bundle"]
        info["audience"] = state["audience"]
    if key == "handover":
        require(assurance.current(state), "REVIEW_REQUIRED")
        info["review"] = state["review"]
        info["submissions"] = state["submissions"]
        info["inventory"] = handover.inventory(state)
    if key == "question":
        info["startup"] = state.get("startup")
    return digest(info), info


def gate(state, *keys):
    for key in keys:
        record = state["confirmations"].get(key)
        require(
            record and record["intent"] == challenge(state, key)[0],
            "APPROVAL_REQUIRED",
            key,
            "needs_approval",
        )


def blockers(state):
    return [k for k, v in state["submissions"].items() if v["severity"] in ("major", "critical")]


def blocking_issues(state):
    """Preserve manual and older decisions that have no structured concerns."""
    issues = []
    for key in sorted(blockers(state)):
        note = state["submissions"][key]
        material = [c for c in note.get("concerns", []) if c["severity"] in ("major", "critical")]
        if not material:
            material = [
                {"severity": note["severity"], "reason": note["finding"], "basis_refs": note["basis_refs"]}
            ]
        issues.extend(
            dict(issue, task_ref=key, role=note["role"], run_ref=note["run_ref"]) for issue in material
        )
    return issues


def start(s, r):
    if s["mode"] == "Strict":
        gate(s, "question")
        if s.get("startup"):
            require(all(r[k] == v for k, v in s["startup"].items()), "INTENT_MISMATCH", status="denied")
    budget = r["budget"]
    require(
        budget.keys() <= {"limit"} and type(budget.get("limit", 0)) is int and budget.get("limit", 0) >= 0
    )
    require(
        r["required_outputs"] and set(r["required_outputs"]) <= FILES.keys() | {"model", "video"},
        "UNSUPPORTED_FORMAT",
        status="unsupported",
    )
    s["workflow_count"] += 1
    prior_question = s["confirmations"].get("question")
    s.update(
        workflow_id=f"WFL-{s['workflow_count']:03}",
        audience=r["audience"],
        outputs=r["required_outputs"],
        balance=budget.get("limit", 0),
        deadline=r["deadline"],
        selection=None,
        tasks={},
        submissions={},
        executions={},
        recipients=[],
        review=None,
        bundle=None,
        package=None,
        confirmations={},
        missing=[],
    )
    if prior_question and s["mode"] == "Strict":
        s["confirmations"]["question"] = prior_question
    return {"workflow_id": s["workflow_id"], "remaining": s["balance"]}, True


def plan(s, r):
    if not s["brief"]:
        spec = r["constraints"].get("brief")
        require(spec, "BRIEF_REQUIRED")
        compute(spec)
        require(spec["question"] == s["question"] and spec["owner"] == s["owner"])
        s.update(brief=spec, versions={k: 1 for k in spec["nodes"]})
    if s["mode"] != "Auto":
        gate(s, "question")
    # Replanning would erase outstanding reservations and their retry history.
    require(not s["submissions"] and not s.get("executions"), "WORKFLOW_ACTIVE", status="conflict")
    require(
        r["stage_names"]
        and set(r["outputs"]) == set(s["outputs"])
        and r["constraints"].keys() <= {"unavailable", "brief"},
        "INVALID_REQUEST",
    )
    assignments, selection = proposal_team(
        s["brief"], r["outputs"], requirements=r["capability_requirements"],
        mode=s["mode"], audience=s["audience"],
    )
    unavailable = set(r["constraints"].get("unavailable", []))
    missing = sorted(unavailable & (assignments.keys() | set(selection.get("required_followup", []))))
    tracked = set(selection.get("deferred", []))
    if selection["policy"] in staffing.ADAPTIVE_POLICIES:
        tracked.update(assignments)
    if unavailable.intersection(tracked):
        selection["unavailable"] = sorted(unavailable.intersection(tracked))
    s["tasks"] = {
        f"TSK-{i:03}@{s['workflow_count']}": dict(role=role, **details)
        for i, (role, details) in enumerate(assignments.items(), 1)
    }
    s["missing"] = missing
    s["selection"] = selection
    s["executions"] = {}
    s["plan_id"] = r["operation_id"]
    s["goal"], s["stages"] = r["goal"], r["stage_names"]
    return {"tasks": s["tasks"], "selection": selection, "missing": missing, "can_start": not missing}, True


def register_note(s, key, note):
    """Commit a validated manual or host result exactly once in this transaction."""
    require(key not in s["submissions"], "ALREADY_SUBMITTED", key, "conflict")
    if "specialist_requests" in note:
        staffing.check_requests(staffing.candidates(s, s["tasks"][key]["role"]), note)
    if s["tasks"][key]["role"] == "B07":
        from .playbooks import validate_referral

        validate_referral(note)
    s["run_count"] = s.get("run_count", len(s["submissions"])) + 1
    note.update(role=s["tasks"][key]["role"], run_ref=f"RUN-{s['run_count']:03}@{s['workflow_count']}")
    s["submissions"][key] = note
    staffing.extend(s)
    if note["severity"] in ("major", "critical"):
        for issue in blocking_issues(s):
            if issue["task_ref"] == key:
                history = s.setdefault("objections", [])
                history.append({"id": f"OBJ-{len(history) + 1:03}", "opened": s["content_rev"], "issue": issue})
    s.update(package=None, review=None)
    return {"reused": False, "run": note, "remaining": s["balance"]}, True


def task(workspace, s, r):
    from .decision_briefs import project_guide

    require(not source_holds(workspace, s), "SOURCE_UNVERIFIED")
    if s["mode"] == "Strict":
        gate(s, "plan")
    key = r["task_ref"]
    require(key in s["tasks"] and not s.get("missing"), "INVALID_REFERENCE")
    if key in s["submissions"]:
        return {"reused": True, "run": s["submissions"][key]}, False
    require(
        s.get("executions", {}).get(key, {}).get("status") != "running",
        "SPECIALIST_RUNNING",
        key,
        "conflict",
    )
    budget = r["budget_request"]
    require(budget.keys() == {"amount"} and type(budget["amount"]) is int and budget["amount"] >= 0)
    require(budget["amount"] <= s["balance"], "BUDGET_EXCEEDED")
    report = result(s)
    refs = set(r["input_refs"])
    require(refs and refs <= {v["ref"] for v in report["rows"].values()}, "INVALID_REFERENCE")
    ticket = s["tasks"][key]
    options = staffing.candidates(s, ticket["role"])
    focus = staffing.focus_refs(s, ticket["role"])
    require(set(focus) <= refs, "INVALID_REFERENCE")
    if (s.get("selection") or {}).get("deferred"):
        from .specialists import stage

        if stage(ticket["role"]) != "analysis":
            require(not staffing.pending_analysis(s), "SPECIALIST_REQUIRED")
    if ticket["role"] in ("Q03", "Q04"):
        require_verified_draft(workspace, s)
    suffix = "-" + s["bundle"]["directory"] if ticket["role"] in ("Q03", "Q04") else ""
    filename = key.replace("@", "-") + f"-r{s['content_rev']}{suffix}.json"
    if not (workspace.inbox / filename).exists():
        return {
            "task": ticket,
            "guide": project_guide(s["brief"], ticket["role"]),
            **({"available_specialists": options} if options else {}),
            **({"focus_refs": focus} if focus else {}),
            "return_file": filename,
            "content_rev": s["content_rev"],
            "project_uid": s["project_uid"],
            "inputs": [row for row in report["rows"].values() if row["ref"] in refs],
            "state": "awaiting_specialist",
        }, False
    note = decode(workspace.read_file(workspace.inbox, filename, 100_000))
    require(
        note.keys()
        == {"task_ref", "basis_refs", "finding", "severity", "usage", "project_uid", "content_rev"}
        | ({"counsel"} if ticket["role"] == "B07" else set())
        | ({"specialist_requests"} if options else set())
        and note["task_ref"] == key
        and note["project_uid"] == s["project_uid"]
        and note["content_rev"] == s["content_rev"]
        and phrase(note["finding"], 4000)
        and note["basis_refs"]
        and set(note["basis_refs"]) <= refs
        and set(focus) <= set(note["basis_refs"])
        and note["severity"] in {"none", "minor", "major", "critical"}
        and type(note["usage"]) is int
        and 0 <= note["usage"] <= budget["amount"]
    )
    if identifier := s["brief"].get("decision_guides", {}).get(ticket["role"]):
        from .decision_briefs import check_guide_reference

        check_guide_reference(identifier, note["finding"])
    s["balance"] -= note["usage"]
    s.get("executions", {}).pop(key, None)
    return register_note(s, key, note)


def require_readback(issues):
    if issues:
        first = issues[0]
        if "ref" in first:
            raise Problem(first["code"], first["file"] + "#" + first["path"], "failed", [first["ref"]])
        raise Problem("READBACK_FAILED", status="failed")


def produce(workspace, s, r):
    from .dissent import require_settled

    require_settled(s)
    report = result(s)
    require_current_selection(report)
    require(
        r["new_destination"] == "draft"
        and r["production_spec"].keys() <= {"media", "refresh"}
        and type(r["production_spec"].get("media", False)) is bool,
        "SCOPE_DENIED",
        status="denied",
    )
    if s["mode"] != "Auto":
        gate(s, "question", "recommendation")
    if s["mode"] == "Strict":
        gate(s, "plan", "production")
    require(not s.get("missing") and not blockers(s), "REBUTTAL_REQUIRED")
    if any(not o.get("resolved") for o in s.get("objections", [])):
        require(
            all(o.get("resolved") or o.get("corrections") for o in s["objections"])
            and any(n["role"] == "Q01" for n in s["submissions"].values()),
            "REBUTTAL_REQUIRED",
        )
    pending = [
        k
        for k, t in s["tasks"].items()
        if k not in s["submissions"]
        and t["role"] not in ("Q04", "Q03", "C01", "C02", "C03", "C04", "C05", "C06")
    ]
    require(not pending, "SPECIALIST_REQUIRED", pending[0] if pending else "")
    require(not source_holds(workspace, s), "SOURCE_UNVERIFIED")
    require(report["verdict"] != "unknown", "UNKNOWN_VALUE", "nodes")
    require(not report["findings"], "CONTRADICTORY_CLAIM", ",".join(report["findings"]))
    media = bool({"model", "video"}.intersection(s["outputs"])) or r["production_spec"].get("media", False)
    rev = s["content_rev"]
    data = render(s["brief"], report, rev, media)
    if "refresh" in r["production_spec"]:
        from .refresh import update

        expected = update(workspace, s, data, report)
        require(expected["intent"] == r["production_spec"]["refresh"], "STALE_ARTIFACT", status="conflict")
    require_readback(inspect(data, s["brief"], report, rev, media))
    previous = s.get("bundle")
    manual = []
    if previous:
        before = workspace.files(previous)
        manual = [
            name
            for name, h in previous["hashes"].items()
            if name not in before or digest(before[name]) != h
        ]
    directory = workspace.write_files(data, rev)
    bundle = {
        "directory": directory,
        "template": "en-v3" if s["brief"].get("profile") == "technical" else "en-v2",
        "visuals": 3,
        "rev": rev,
        "hashes": {f: digest(b) for f, b in data.items()},
        "media": media,
        "refs": {
            name: f"ART-{i:03}@{rev}"
            for i, name in enumerate([*FILES.values(), *(VIDEO if media else ())], 1)
        },
        "manual_edits": manual,
    }
    require_readback(inspect(workspace.files(bundle), s["brief"], report, rev, media, bundle["hashes"]))
    s["submissions"] = {k: v for k, v in s["submissions"].items() if v["role"] not in ("Q03", "Q04")}
    s["executions"] = {
        k: v for k, v in s.get("executions", {}).items() if s["tasks"][k]["role"] not in ("Q03", "Q04")
    }
    s.update(bundle=bundle, review=None, package=None)
    s["baseline"] = {"spec": s["brief"], "versions": s["versions"]}
    return dict(
        bundle, verdict=report["verdict"], recommendation=report["recommendation"], status="draft"
    ), True


def review(workspace, s, r):
    if s["mode"] == "Strict":
        gate(s, "review")
    require(
        s.get("bundle") and set(r["target_refs"]) == set(s["bundle"]["refs"].values()), "INVALID_REFERENCE"
    )
    require(
        r["checks"] and set(r["checks"]) <= {"all", "content", "formulas", "diagram", "sources"},
        "UNSUPPORTED_CHECK",
        status="unsupported",
    )
    issues = verify(workspace, s)
    level = "L1"
    required = assurance.minimum(s, r["min_independence"])
    if required in ("L3", "L4"):
        s["required_independence"] = required
    if required != "L1" and not issues:
        files = workspace.files(s["bundle"])
        if {k: digest(v) for k, v in files.items()} != s["bundle"]["hashes"]:
            raise Problem("STALE_ARTIFACT", status="conflict")
        packet = {
            "ledger": decode(files["ledger.json"]), "workbook": base64.b64encode(files["estimate.xlsx"]).decode()
        }
        with tempfile.TemporaryDirectory() as tmp:
            try:
                run = subprocess.run(
                    [sys.executable, "-I", str(Path(__file__).with_name("reviewer.py"))],
                    cwd=tmp,
                    env={"HOME": tmp, "TMPDIR": tmp},
                    input=json.dumps(packet).encode(),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    timeout=30,
                    check=True,
                )
                if run.stdout.strip() == b"ok":
                    level = "L2"
            except (OSError, subprocess.SubprocessError):
                pass
    proof = None
    if level == "L2" and required in ("L3", "L4"):
        proof = assurance.attestation(s, required)
        if proof:
            level = required
            if proof["decision"] != "approve":
                issues.append({"code": "REVIEW_REJECTED"})
    if required != level:
        issues.append({"code": "INDEPENDENCE_UNVERIFIED"})
    s["review_count"] += 1
    record = {
        "ref": f"REV-{s['review_count']:03}@1",
        "level": level,
        "issues": issues,
        "scope": "all" if proof else "numeric" if level == "L2" else "self",
        "required": required,
        "revision": s["content_rev"],
        "unverified": [] if proof else ["independence"] if required != level else ["external_review"],
        "run_id": next_op(),
        "target_refs": r["target_refs"],
        "hashes": s["bundle"]["hashes"],
    }
    if proof:
        record["attestation"] = proof
    s.update(review=record, package=None)
    s["confirmations"].pop("handover", None)
    reviewers = {v["role"]: v["run_ref"] for v in s["submissions"].values() if v["role"] in ("Q01", "Q04")}
    if level != "L1" and not issues and not blockers(s) and len(reviewers) == 2:
        for item in s.get("objections", []):
            if not item.get("resolved") and item.get("corrections") and item["opened"] < s["content_rev"]:
                item["resolved"] = {
                    "revision": s["content_rev"], "review": record["ref"], "reviewers": reviewers
                }
    return record, True


def package(workspace, s, r):
    require(s.get("bundle") and s["audience"] == r["audience"], "INVALID_REFERENCE")
    bundle = s["bundle"]
    reasons = verify(workspace, s)
    visual = s.get("visual_qa")
    if visual and (visual["status"] != "checked" or visual["rev"] != s["content_rev"]
                   or visual["hashes"] != bundle["hashes"]):
        reasons.append({"code": "VISUAL_RECHECK_REQUIRED"})
    if any(not obj.get("resolved") for obj in s.get("objections", [])):
        reasons.append({"code": "REBUTTAL_REQUIRED"})
    if s["mode"] != "Auto":
        gate(s, "question", "recommendation")
    if s["mode"] == "Strict":
        gate(s, "plan", "production", "review")
    review = s.get("review")
    if not review or review["ref"] not in r["review_refs"] or not assurance.current(s):
        reasons.append({"code": "INDEPENDENCE_UNVERIFIED"})
    if set(r["required_files"]) != set(bundle["hashes"]) or set(r["artifact_refs"]) != set(
        bundle["refs"].values()
    ):
        reasons.append({"code": "INCOMPLETE_PACKAGE"})
    if not any(issue["code"] == "SOURCE_UNVERIFIED" for issue in reasons):
        inventory = handover.manifest(workspace, s)
        reasons.extend(inventory["issues"])
    if (
        blockers(s)
        or s["tasks"].keys() - s["submissions"].keys()
        or not {"Q01", "Q04"} <= {note["role"] for note in s["submissions"].values()}
    ):
        reasons.append({"code": "SPECIALIST_REQUIRED"})
    if (
        "handover" not in s["confirmations"]
        or s["confirmations"]["handover"]["ref"] not in r["approval_refs"]
    ):
        reasons.append({"code": "APPROVAL_REQUIRED"})
    if not reasons:
        gate(s, "handover")
        files = workspace.files(bundle)
        if {k: digest(v) for k, v in files.items()} != bundle["hashes"]:
            reasons.append({"code": "STALE_ARTIFACT"})
    s["package"] = {"status": "held" if reasons else "ready", "issues": reasons}
    if not reasons:
        attachments = {name: files[name] for name in inventory["attachments"]}
        s["package"].update(
            directory=workspace.write_files(attachments, s["content_rev"]),
            manifest=inventory, hashes=inventory["attachments"],
        )
        require(handover.valid_package(workspace, s), "READBACK_FAILED", status="failed")
    return s["package"], True


def status(workspace, s):
    held = source_holds(workspace, s)
    info = {
        k: s.get(k)
        for k in (
            "customer_id",
            "project_id",
            "project_uid",
            "policy_ref",
            "mode",
            "workflow_id",
            "balance",
            "tasks",
            "bundle",
            "review",
            "package",
            "last_change",
            "missing",
            "decisions",
        )
    }
    info.update(
        template=s.get("template"),
        knowledge_refs=sorted(s.get("knowledge", {})),
        comparison_review=s.get("comparison_review"),
        actors=s.get("actors", []),
        held_sources=held,
        imports=[
            {k: i[k] for k in ("ref", "provider", "version", "bindings", "scope", "revoked")}
            for i in s.get("imports", {}).values()
        ],
        objections=s.get("objections", []),
        completed=sorted(s["submissions"]),
        pending=sorted(s["tasks"].keys() - s["submissions"].keys()),
        confirmations={k: v["ref"] for k, v in s["confirmations"].items()},
        executions=s.get("executions", {}),
        blocking_issues=blocking_issues(s),
    )
    if held:
        # Preserve the references needed to resolve the hold, never the derived
        # decisions, free text, prior approval or artifact locations.
        info.update(
            bundle=None, review=None, package={"status": "held"} if s.get("package") else None,
            last_change=None, comparison_review=None, decisions=[], objections=[], confirmations={},
            completed=[], executions={}, tasks={}, pending=[], blocking_issues=[],
            questions=[], findings=[], criteria={}, verdict="unknown",
        )
        return info, False
    if s.get("visual_qa"):
        info["visual_qa"] = {
            key: s["visual_qa"][key] for key in ("rev", "status", "report", "issue_count")
        }
    if s["brief"]:
        report = result(s)
        if report.get("ranking"):
            info["ranking"] = report["ranking"]
        info.update(
            verdict=report["verdict"],
            questions=report["questions"],
            findings=report["findings"],
            criteria=report["criteria"],
        )
    if s.get("review") and not s["review"]["issues"] and (
        s.get("required_independence") or s.get("authority")
    ) and (not assurance.current(s) or verify(workspace, s)):
        info["review"] = dict(s["review"], issues=[{"code": "INDEPENDENCE_UNVERIFIED"}])
        info["confirmations"].pop("handover", None)
    if (info.get("package") or {}).get("status") == "ready" and (
        verify(workspace, s) or not handover.valid_package(workspace, s)
    ):
        info["package"] = {"status": "held"}
    return info, False


class Service:
    def __init__(self, workspace, confirm=None):
        self.workspace, self.confirm = workspace, confirm

    def invoke(self, req):
        op = req.get("operation_id") if isinstance(req, dict) else None
        try:
            require(isinstance(req, dict) and req.get("action") in set(Action))
            require(validator(req["action"]).is_valid(req), path="request")
            return self.workspace.transact(req, self.dispatch)
        except Problem as err:
            return failure(err, op)
        except (
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            IndexError,
            OverflowError,
            RecursionError,
            ArithmeticError,
        ):
            return failure(Problem("INVALID_REQUEST"), op)
        except (OSError, sqlite3.Error):
            return failure(Problem("STORE_UNAVAILABLE", status="failed"), op)

    def dispatch(self, s, r):
        a, w = Action(r["action"]), self.workspace
        if a == Action.CREATE:
            policy = r["initial_policy"]
            require(
                policy.keys()
                <= {
                    "brief",
                    "startup",
                    "model_policy",
                    "model_policy_path",
                    "authority",
                    "knowledge",
                    "template",
                },
                "INVALID_REQUEST",
            )
            if "model_policy" in policy:
                require(
                    isinstance(policy["model_policy"], list)
                    and all(
                        isinstance(rule, dict)
                        and isinstance(rule.get("roles"), list)
                        and isinstance(rule.get("scopes"), list)
                        for rule in policy["model_policy"]
                    )
                )
                s["model_policy"] = policy["model_policy"]
                if "model_policy_path" in policy:
                    require(Path(policy["model_policy_path"]).is_absolute(), "INVALID_MODEL_POLICY")
                    s["model_policy_path"] = policy["model_policy_path"]
            if "startup" in policy:
                require(
                    isinstance(policy["startup"], dict)
                    and policy["startup"].keys() == {"audience", "required_outputs", "budget", "deadline"}
                )
                s["startup"] = policy["startup"]
            spec = policy.get("brief")
            if spec is not None:
                compute(spec)
                require(r["question"] == spec["question"] and r["owner"] == spec["owner"])
            s.update(
                question=r["question"],
                owner=r["owner"],
                mode=r["mode"],
                brief=spec,
                versions={k: 1 for k in (spec or {}).get("nodes", {})},
                changes={},
                edits={},
                attachments={},
                sources={},
                decisions=[],
                confirmations={},
                approvals=[],
                workflow_count=0,
                review_count=0,
                tasks={},
                submissions={},
            )
            return {"project_uid": s["project_uid"], "policy_ref": s["policy_ref"]}, True
        if a in (Action.OPEN, Action.STATUS, Action.RESUME):
            require(r.get("requested_mode", s["mode"]) == s["mode"], "SCOPE_DENIED", status="denied")
            require("task_ref" not in r or r["task_ref"] in s["tasks"], "INVALID_REFERENCE")
            return status(w, s)
        if a == Action.START:
            return start(s, r)
        if a == Action.APPROVE:
            return self.approve(s, r)
        require("workflow_id" in r, "INVALID_REFERENCE", "workflow_id")
        if a in (Action.REGISTER, Action.REFRESH):
            return source_action(w, s, r)
        if a == Action.PLAN:
            return plan(s, r)
        if a == Action.RUN:
            return task(w, s, r)
        if a == Action.PREVIEW:
            return preview(w, s, r)
        if a == Action.APPLY:
            return apply(w, s, r)
        if a == Action.DECIDE:
            report = result(s)
            require_current_selection(report)
            refs = {row["ref"] for row in report["rows"].values()}
            require(
                r["basis_refs"]
                and set(r["basis_refs"]) <= refs
                and r["choice_ref"] == f"REC-001@{s['content_rev']}"
                and not source_holds(w, s),
                "INVALID_REFERENCE",
            )
            require(
                self.confirm and self.confirm("decision", r),
                "APPROVAL_REQUIRED",
                "decision",
                "needs_approval",
            )
            ref = f"DEC-{len(s['decisions']) + 1:03}@1"
            s["decisions"].append({"ref": ref, "decision": r, "actor": os.getuid()})
            s["content_rev"] += 1
            staffing.reset(s)
            s.update(confirmations={}, package=None, review=None, executions={}, submissions={})
            return {"decision_ref": ref}, True
        if a == Action.PRODUCE:
            return produce(w, s, r)
        if a in (Action.ATTACH, Action.EDIT, Action.SAVE, Action.MERGE):
            return edit(w, s, r)
        if a == Action.REVIEW:
            return review(w, s, r)
        if a == Action.PACKAGE:
            return package(w, s, r)
        raise Problem("UNSUPPORTED_ACTION", status="unsupported")

    def approve(self, s, r):
        key = r["challenge_id"]
        intent, info = challenge(s, key)
        if key in s["edits"]:
            plan = s["edits"][key]
            require(
                "scope" not in plan or plan["scope"] == edit_scope(s),
                "STALE_REVISION",
                status="conflict",
            )
            require_active_artifact(self.workspace, s, s["attachments"][plan["ref"]]["name"])
        elif key in s["changes"]:
            plan = s["changes"][key]
            require(plan["scope"] == digest(s["sources"]), "STALE_REVISION", status="conflict")
            require_active_inputs(self.workspace, s)
            for item in s["sources"].values():
                try:
                    require(
                        not item["unverified"] and observe(self.workspace, s, item) == current_source(item),
                        "SOURCE_UNVERIFIED",
                        status="denied",
                    )
                except (OSError, ValueError, TypeError, KeyError, AttributeError, Problem):
                    raise Problem("SOURCE_UNVERIFIED", status="denied") from None
        elif key in ("question", "plan"):
            require(not source_holds(self.workspace, s), "SOURCE_UNVERIFIED", status="denied")
        if key in ("recommendation", "production", "review", "handover"):
            require(not source_holds(self.workspace, s) and not blockers(s), "RECHECK_REQUIRED")
        if key == "handover":
            require(all(obj.get("resolved") for obj in s.get("objections", [])), "REBUTTAL_REQUIRED")
            findings = handover.manifest(self.workspace, s)["issues"]
            if findings:
                first = findings[0]
                raise Problem(first["code"], first.get("file", "") + "#" + first.get("path", ""))
            require(not verify(self.workspace, s), "RECHECK_REQUIRED")
        require(
            self.confirm and self.confirm(key, dict(info, response=r["response"])),
            "APPROVAL_REQUIRED",
            key,
            "needs_approval",
        )
        record = {
            "ref": f"APR-{len(s['approvals']) + 1:03}@1",
            "intent": intent,
            "actor": os.getuid(),
            "challenge": key,
            "response": r["response"],
            "at": datetime.now(UTC).isoformat(),
        }
        s["approvals"].append(record)
        s["confirmations"].pop(key, None)
        if r["response"] == "approve":
            s["confirmations"][key] = record
        s["package"] = None
        return {"approval_ref": record["ref"], "response": r["response"]}, True


def request(state, action, **params):
    keys = ["customer_id", "project_id", "purpose", "project_uid", "policy_ref", "workflow_id"]
    envelope = {k: state[k] for k in keys if k in state}
    envelope.update(
        action=action,
        schema_version="1.0",
        operation_id=next_op(),
        expected_content_rev=state["content_rev"],
    )
    return {**envelope, **params}
