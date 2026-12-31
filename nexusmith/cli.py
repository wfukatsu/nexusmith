"""CLI for both plugin hosts. JSON on stdout, private prompts only on the terminal."""

import argparse
import json
import secrets
import sqlite3
import sys
from pathlib import Path

from .brief import (
    ROOT,
    ROSTER,
    Problem,
    compute,
    decode,
    digest,
    require,
    team,
    translate_failures,
)
from .changes import next_op
from .render import FILES
from .service import EXIT, Service, challenge, failure, request, verify
from .workspace import Workspace


def parser():
    root = argparse.ArgumentParser(
        prog="nexusmith", description="Manage project evidence and proposal files together."
    )
    commands = root.add_subparsers(dest="command", required=True)
    from . import (
        advice_pack,
        assurance,
        bridge,
        dashboard,
        decision_checks,
        discovery,
        distribution,
        evaluation,
        film,
        finance,
        judging,
        knowledge,
        learning,
        media_set,
        model_scene,
        organization,
        outcomes,
        protection,
        prototype,
        readiness,
        resources,
        strategy,
        telemetry,
        ux_trial,
        visual_qa,
    )
    from .refresh import refresh

    for module in (
        advice_pack,
        assurance,
        dashboard,
        decision_checks,
        discovery,
        knowledge,
        learning,
        media_set,
        film,
        model_scene,
        protection,
        resources,
        finance,
        bridge,
        telemetry,
        evaluation,
        judging,
        outcomes,
        prototype,
        distribution,
        readiness,
        strategy,
        ux_trial,
        visual_qa,
    ):
        module.configure(commands)

    cmd = commands.add_parser(
        "refresh", help="Preview or apply a selective update of the previous editable generation"
    )
    cmd.add_argument("workspace", type=Path)
    cmd.add_argument("--apply", metavar="INTENT")
    cmd.set_defaults(handler=refresh)
    for name in ("demo", "run"):
        cmd = commands.add_parser(
            name, help="Build a sample proposal" if name == "demo" else "Create a project"
        )
        if name == "run":
            organization.configure(cmd)
            cmd.add_argument("--profile", choices=("executive", "technical"))
            cmd.add_argument(
                "--sealed",
                action="store_true",
                help="Encrypt the case with a pre-provisioned 1Password key",
            )
            cmd.add_argument("--model-policy", type=Path, help="Explicit allowlist for all model sessions")
            cmd.add_argument("input", type=Path)
            cmd.add_argument("--customer", required=True)
            cmd.add_argument("--project", required=True)
            cmd.add_argument("--mode", choices=("Auto", "Guided", "Strict"), default="Guided")
            cmd.add_argument("--audience", choices=("customer", "internal"), default="internal")
            cmd.add_argument(
                "--budget", type=int, default=0, help="Local workflow allowance in integer units"
            )
            cmd.add_argument(
                "--defer-build", action="store_true", help="Start Auto without a preliminary draft"
            )
        else:
            cmd.add_argument("--case", choices=("maintenance", "bakery"), default="maintenance")
        cmd.add_argument("--out", type=Path, required=True)
        cmd.add_argument("--media", action="store_true")
    cmd = commands.add_parser("example")
    cmd.add_argument("case", choices=("maintenance", "bakery"))
    cmd = commands.add_parser("roles")
    cmd.add_argument("topics", nargs="*")
    cmd.add_argument("--guides", action="store_true")
    cmd.add_argument("--project-guides", action="store_true",
                     help="List measured guides selectable by ID in project briefs")
    cmd.add_argument("--decision", choices=("retirement", "publication"),
                     help="Show short decision guides for a specific task")
    cmd = commands.add_parser("evaluate")
    cmd.add_argument("input", type=Path)
    cmd = commands.add_parser("revise", help="Propose a prose correction or offer reselection for human review")
    cmd.add_argument("workspace", type=Path)
    cmd.add_argument("patch", type=Path)
    cmd.add_argument("--reason", required=True)
    cmd = commands.add_parser("extract")
    cmd.add_argument("workspace", type=Path)
    cmd.add_argument("file")
    cmd.add_argument("--offset", type=int, default=0)
    cmd.add_argument("--language", default="eng", help="Installed OCR languages, e.g. jpn+eng")
    cmd = commands.add_parser("parallel", help="Run independent specialists and advance to the next gate")
    cmd.add_argument("workspace", type=Path)
    cmd.add_argument(
        "--host",
        choices=("codex", "claude"),
        required=True,
        help="Host CLI authorized to process this project's evidence",
    )
    cmd.add_argument("--model", help="Optional model supported by the selected host")
    cmd.add_argument("--jobs", type=int, default=3, choices=range(1, 5), help="Maximum concurrent sessions")
    cmd.add_argument("--timeout", type=int, default=180, help="Seconds per session, 1 to 3600")
    cmd.add_argument(
        "--max-runs", type=int, default=24, help="Maximum new host sessions for this invocation"
    )
    cmd.add_argument("--units-per-run", type=int, default=0, help="Local units charged for each launch")
    cmd.add_argument("--retry-failed", action="store_true", help="Allow a new attempt for incomplete runs")
    cmd.add_argument("--dry-run", action="store_true", help="Show stages without saving or starting a host")
    for name in (
        "invoke",
        "status",
        "verify",
        "resume",
        "build",
        "confirm",
        "preview",
        "apply",
        "history",
        "review",
        "package",
        "plan",
        "task",
    ):
        cmd = commands.add_parser(name)
        cmd.add_argument("workspace", type=Path)
        if name == "confirm":
            cmd.add_argument("challenge")
            cmd.add_argument("--response", choices=("approve", "return", "reject"), default="approve")
        if name == "invoke":
            cmd.add_argument("--interactive", action="store_true")
        if name == "preview":
            cmd.add_argument("key")
            cmd.add_argument("value")
            cmd.add_argument("--reason", required=True)
        if name == "apply":
            cmd.add_argument("change")
        if name == "history":
            cmd.add_argument("--revision", type=int)
        if name == "task":
            cmd.add_argument("ref")
            cmd.add_argument("--budget", type=int, default=0)
    return root


def human(workspace, req):
    """A JSON value or piped yes is never proof of local consent."""
    state = workspace.read()
    if req["action"] == "decision.record":
        key, info = "decision", req
    else:
        key = req["challenge_id"]
        _, info = challenge(state, key)
        info = dict(info, response=req["response"])
    nonce = secrets.token_hex(4)
    try:
        with (
            open("/dev/tty", "r", encoding="utf-8") as src,
            open("/dev/tty", "w", encoding="utf-8") as dest,
        ):
            print(json.dumps(info, ensure_ascii=False, indent=2), file=dest)
            if key == "handover":
                print(
                    "Check objections, sources, confidentiality, manual edits, the audience and all files. "
                    "This step sends nothing externally.",
                    file=dest,
                )
            print(f"Enter {nonce} to record this decision.", file=dest, flush=True)
            accepted = src.readline().strip() == nonce
    except OSError:
        accepted = False
    return lambda target, shown: accepted and target == key and digest(info) == digest(shown)


def create(args, ws, service):
    demo = args.command == "demo"
    path = ROOT / "examples" / (args.case + ".json") if demo else args.input
    spec = decode(path.read_bytes())
    if not demo and args.profile:
        spec["profile"] = args.profile
    compute(spec)
    budget = 0 if demo else args.budget
    require(0 <= budget <= 10**12)
    startup = {
        "audience": "internal" if demo else args.audience,
        "required_outputs": [*FILES, *(["video", "model"] if args.media else [])],
        "budget": {"limit": budget},
        "deadline": "unspecified",
    }
    req = {
        "action": "project.create",
        "schema_version": "1.0",
        "operation_id": next_op(),
        "customer_id": "demo" if demo else args.customer,
        "project_id": args.case if demo else args.project,
        "purpose": "internal_analysis",
        "question": spec["question"],
        "owner": spec["owner"],
        "initial_policy": {"brief": spec, "startup": startup},
        "mode": "Auto" if demo else args.mode,
    }
    if not demo:
        from .organization import attach

        attach(args, req)
    if not demo and (args.sealed or args.model_policy or "authority" in req["initial_policy"]):
        from .workspace import read_local

        req["initial_policy"]["model_policy"] = (
            decode(read_local(args.model_policy.parent, args.model_policy.name))
            if args.model_policy
            else []
        )
        if args.model_policy:
            req["initial_policy"]["model_policy_path"] = str(args.model_policy.absolute())
    response = service.invoke(req)
    if response["status"] != "ok":
        return response
    state = ws.read()
    if state["mode"] == "Strict":
        response["result"]["next"] = "confirm question"
        return response
    response = service.invoke(request(state, "workflow.start", **startup))
    if response["status"] != "ok" or state["mode"] != "Auto":
        if response["status"] == "ok":
            response["result"].update(project_uid=state["project_uid"], next="confirm question")
        return response
    if not demo and args.defer_build:
        return response
    return produce(service, ws.read())


def produce(service, state):
    return service.invoke(
        request(state, "artifact.create", production_spec={}, new_destination="draft", approval_refs=[])
    )


def execute(args):
    name = args.command
    if hasattr(args, "handler"):
        return args.handler(args)
    if name == "roles":
        if args.project_guides:
            from .decision_briefs import project_guides

            require(not (args.guides or args.decision or args.topics), "INVALID_DECISION_OPTIONS")
            return project_guides()
        if args.decision:
            from .decision_briefs import DUTIES, decision_guide

            require(args.guides and not args.topics, "INVALID_DECISION_OPTIONS")
            return {role: decision_guide(role, args.decision) for role in DUTIES[args.decision]}
        if args.guides:
            from .playbooks import catalogue

            guides = catalogue()
            return {k: guides[k] for k in team(args.topics)} if args.topics else guides
        return team(args.topics) if args.topics else ROSTER
    if name == "example":
        return decode((ROOT / "examples" / (args.case + ".json")).read_bytes())
    if name == "evaluate":
        return compute(decode(args.input.read_bytes()))
    ws = Workspace(
        args.out if name in ("demo", "run") else args.workspace, sealed=getattr(args, "sealed", False)
    )
    service = Service(ws)
    if name in ("demo", "run"):
        return create(args, ws, service)
    if name == "parallel":
        from .parallel import Coordinator
        from .specialists import Host

        host = Host(args.host, model=args.model, timeout=args.timeout)
        coordinator = Coordinator(
            ws,
            host,
            jobs=args.jobs,
            max_runs=args.max_runs,
            units=args.units_per_run,
            retry_failed=args.retry_failed,
        )
        return coordinator.execute(dry_run=args.dry_run)
    if name == "extract":
        from .intake import extract

        return extract(ws, args.file, args.offset, args.language)
    if name == "invoke":
        req = decode(sys.stdin.buffer.read(2_000_001))
        if (
            args.interactive
            and isinstance(req, dict)
            and req.get("action") in ("decision.record", "approval.record")
        ):
            service.confirm = human(ws, req)
        return service.invoke(req)
    if name == "history" and not args.revision:
        return {"history": ws.history()}
    state = ws.read(args.revision if name == "history" else None)
    if name == "revise":
        from .changes import revise

        return revise(ws, state, decode(args.patch.read_bytes()), args.reason)
    if name == "history":
        return {
            "revision": state["content_rev"],
            "brief": state["brief"],
            "analysis": compute(state["brief"], state["versions"]),
            "decisions": state["decisions"],
        }
    if name == "verify":
        from .organization import access

        access(state, "verify")
        issues = verify(ws, state)
        return {
            "status": "failed" if issues else "ok",
            "issues": issues,
            "content_rev": state["content_rev"],
            "directory": state["bundle"]["directory"],
        }
    if name == "confirm":
        req = request(state, "approval.record", challenge_id=args.challenge, response=args.response)
        service.confirm = human(ws, req)
    elif name == "plan":
        req = request(
            state,
            "plan.build",
            goal=state["question"],
            stage_names=["Analysis", "Critical review", "Production", "Verification"],
            capability_requirements=state["brief"]["topics"],
            outputs=state["outputs"],
            constraints={},
        )
    elif name == "task":
        rows = compute(state["brief"], state["versions"])["rows"]
        req = request(
            state,
            "task.run",
            task_ref=args.ref,
            input_refs=[row["ref"] for row in rows.values()],
            budget_request={"amount": args.budget},
        )
    elif name == "preview":
        require(args.key in state["versions"], "INVALID_REFERENCE")
        req = request(
            state,
            "change.preview",
            changes=[
                {
                    "op": "replace",
                    "reason": args.reason,
                    "target_ref": f"{args.key}@{state['versions'][args.key]}",
                    "fields": {"value": args.value},
                }
            ],
        )
    elif name == "apply":
        require(args.change in state["changes"], "INVALID_REFERENCE")
        plan = state["changes"][args.change]
        apr = next(
            (
                a["ref"]
                for a in reversed(state["approvals"])
                if a["challenge"] == args.change and a["response"] == "approve"
            ),
            None,
        )
        req = request(
            state,
            "change.apply",
            operation_id=plan["operation"],
            change_id=args.change,
            expected_content_rev=plan["base"],
            intent_digest=plan["intent"],
            approval_refs=[apr] if apr else [],
        )
    elif name == "build":
        return produce(service, state)
    elif name in ("review", "package"):
        require(state.get("bundle"), "NO_ARTIFACT")
        refs = list(state["bundle"]["refs"].values())
        if name == "review":
            req = request(state, "review.run", target_refs=refs, checks=["all"], min_independence="L2")
        else:
            req = request(
                state,
                "package.prepare",
                audience=state["audience"],
                required_files=list(state["bundle"]["hashes"]),
                artifact_refs=refs,
                review_refs=[state["review"]["ref"]] if state.get("review") else [],
                approval_refs=[a["ref"] for a in state["confirmations"].values()],
            )
    elif name == "resume" and not state.get("workflow_id"):
        req = request(
            state,
            "workflow.start",
            **(
                state.get("startup")
                or {
                    "audience": "internal", "required_outputs": list(FILES), "deadline": "unspecified", "budget": {}
                }
            ),
        )
    else:
        req = request(state, "project." + name)
    return service.invoke(req)


def _dispatch(args):
    try:
        return execute(args)
    except (
        ValueError,
        AttributeError,
        TypeError,
        KeyError,
        RecursionError,
        OverflowError,
        ArithmeticError,
    ):
        return failure(Problem("INVALID_REQUEST"))
    except (OSError, sqlite3.Error):
        return failure(Problem("STORE_UNAVAILABLE", status="failed"))


def main(argv=None):
    from .organization import cli_audit

    args = parser().parse_args(argv)
    try:
        with cli_audit(), translate_failures("PROCESSING_FAILED", status="failed"):
            output = _dispatch(args)
    except Problem as err:
        output = failure(err)
    print(json.dumps(output, ensure_ascii=False, indent=None if args.command == "invoke" else 2))
    return EXIT.get(output.get("status", "ok"), 23)
