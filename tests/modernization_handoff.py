"""Exercise Guided handover on a pinned public fiction. Only --live calls providers."""

import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from nexusmith import strategy, strategy_output
from nexusmith.brief import (
    ROOT,
    Problem,
    decode,
    digest,
    encoded,
    require,
    translate_failures,
)
from nexusmith.parallel import Coordinator
from nexusmith.service import Service, request, verify
from nexusmith.specialists import Host
from nexusmith.workspace import Workspace
from tests.modernization_live import PIN
from tests.modernization_pilot import PROJECT, PURPOSE
from tests.test_parallel import RecordingHost

BRIEF_PIN = "v1:sha256:58d53d96668b55160ec5bc10659bfa807b4cf34444fb3827427a125e058b7140"


def exercise(out: Path, *, live=False):
    source = decode((ROOT / "examples/modernization.json").read_bytes())
    require(digest(source) == PIN, "UNREVIEWED_FIXTURE")
    spec = decode(strategy_output.files(source, strategy.assess(source))["brief.json"])
    require(digest(spec) == BRIEF_PIN, "UNREVIEWED_BRIEF")
    out.mkdir(mode=0o700, exist_ok=False)
    if live:
        first, second = Host("codex", timeout=120), Host("claude", timeout=120)
    else:
        first, second = RecordingHost(), RecordingHost()
        first.name, second.name = "codex", "claude"
    with TemporaryDirectory(dir=out) as tmp:
        ws = Workspace(Path(tmp) / "project")
        report = _guided(ws, spec, first, second)
    report.update(
        fictional=True, live=live, fixture=PIN, brief=BRIEF_PIN, actual_approvals=0
    )
    with (out / "summary.json").open("xb") as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(encoded(report))
    return report


def _guided(ws, spec, first, second):
    simulated = []
    api = Service(ws, confirm=lambda key, _: key in ("question", "recommendation"))
    setup = api.invoke(
        {
            "schema_version": "1.0",
            "action": "project.create",
            "operation_id": "OP-123",
            "customer_id": "fictional",
            "project_id": PROJECT,
            "purpose": PURPOSE,
            "question": spec["question"],
            "owner": spec["owner"],
            "mode": "Guided",
            "initial_policy": {
                "brief": spec,
                "startup": {
                    "audience": "internal",
                    "deadline": "unspecified",
                    "budget": {"limit": 0},
                    "required_outputs": ["workbook", "slides", "document", "diagram"],
                },
            },
        }
    )
    require(setup["status"] == "ok", "PILOT_SETUP")

    def simulate(key):
        reply = api.invoke(
            request(ws.read(), "approval.record", challenge_id=key, response="approve")
        )
        require(reply["status"] == "ok", "PILOT_APPROVAL_FIXTURE")
        simulated.append(key)

    wait = Coordinator(ws, first).execute()
    require(
        wait["result"]["next"] == "question" and not wait["result"]["started"],
        "PILOT_QUESTION_GATE",
    )
    gates = ["question"]
    simulate("question")
    reply = Coordinator(ws, first, max_runs=2).execute()
    planned = len(ws.read()["tasks"])
    require(2 < planned <= 12, "PILOT_PLAN")
    before = ws.read()["submissions"]
    started = reply["result"]["started"]
    if any(issue["code"] == "RUN_LIMIT" for issue in reply["issues"]):
        require(len(before) == started == 2, "PILOT_INTERRUPT")
        reply = Coordinator(
            Workspace(ws.root), second, max_runs=planned - started
        ).execute()
        started += reply["result"]["started"]
        if reply["result"]["next"] == "recommendation":
            require(not ws.read()["bundle"], "PILOT_PREMATURE_BUNDLE")
            gates.append("recommendation")
            simulate("recommendation")
            reply = Coordinator(
                Workspace(ws.root), second, max_runs=planned - started
            ).execute()
            started += reply["result"]["started"]

    state = ws.read()
    runs = state.get("executions", {})
    require(not state["package"], "PILOT_PREMATURE_PACKAGE")
    require(
        all(state["submissions"].get(k) == v for k, v in before.items()), "PILOT_REPLAY"
    )
    require(
        len(runs) == started
        and all(run["attempt"] == 1 for run in runs.values())
        and all(runs[k]["host"] == first.name for k in before)
        and (
            len(before) < 2
            or all(runs[k]["host"] == second.name for k in runs.keys() - before.keys())
        ),
        "PILOT_DUPLICATE_TASK",
    )
    if reply["result"]["next"] == "handover":
        require(
            gates == ["question", "recommendation"]
            and planned == started == len(state["submissions"])
            and not verify(ws, state),
            "PILOT_HANDOVER",
        )
        gates.append("handover")
    return {
        "mode": "Guided",
        "status": "handover_pending" if "handover" in gates else "held",
        "gates": gates,
        "simulated_approvals": simulated,
        "planned": planned,
        "preserved_submissions": len(before),
        "unique_tasks": started,
        "runs": [
            {k: run[k] for k in ("host", "stage", "role", "status", "attempt")}
            for run in runs.values()
        ],
        "blocked_roles": reply["result"]["blocked"],
        "concerns": [
            {"role": note["role"], "kind": item["kind"], "severity": item["severity"]}
            for note in state["submissions"].values()
            for item in note["concerns"]
        ],
        "issues": [issue["code"] for issue in reply["issues"]],
        "next": reply["result"]["next"],
        "verified": "handover" in gates,
        "published": False,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live",
        action="store_true",
        help="Send the pinned fictional brief to Codex and Claude Code",
    )
    parser.add_argument(
        "--out", type=Path, required=True, help="New private summary directory"
    )
    args = parser.parse_args(argv)
    try:
        with translate_failures("PROBE_FAILED"):
            report = exercise(args.out, live=args.live)
    except (Problem, KeyboardInterrupt) as exc:
        print(
            json.dumps(
                {"status": "held", "issues": [getattr(exc, "code", "INTERRUPTED")]}
            )
        )
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["verified"] else 1


if __name__ == "__main__":
    os.umask(0o077)
    raise SystemExit(main())
