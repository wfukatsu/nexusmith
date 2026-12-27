"""Reproduce the fixed renewal exercise offline. Never accepts a real case or approvals."""

import argparse
import re
from pathlib import Path

from nexusmith.brief import ROOT, decode, digest, require
from nexusmith.changes import result
from nexusmith.cli import execute, parser
from nexusmith.discovery import discover, save
from nexusmith.parallel import Coordinator
from nexusmith.service import Service, request
from nexusmith.workspace import Workspace
from tests.test_parallel import RecordingHost

FIXTURES = ROOT.parent / "tests" / "fixtures"
RECORDS = ROOT.parent / "reports" / "implementation-20261225"


class Replay:
    """Return saved answers only for the original sequence of prompts."""

    name = "test"
    model = "offline-replay"

    def __init__(self, study):
        self.steps = iter(
            zip(
                study["runs"],
                [*(row["frame"] for row in study["rounds"]), study["review"], study["decision"]],
                strict=True,
            )
        )

    def check(self):
        pass

    def structured(self, prompt, schema, cancelled):
        run, answer = next(self.steps)
        require(digest(prompt) == run["input_digest"], "PILOT_INPUT_CHANGED")
        return answer, {}


def command(*args):
    reply = execute(parser().parse_args(list(map(str, args))))
    require(reply.get("status", "ok") == "ok", "PILOT_STEP_FAILED", args[0])
    return reply


def prepare(root):
    """Create an isolated fixture, stopping before any human review is recorded."""
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    sources = root / "sources"
    sources.mkdir(mode=0o700)
    names = ("meeting.md", "terms.txt", "quotes.txt", "quote-amendment.txt")
    files = {name: (FIXTURES / name).read_bytes() for name in names}
    save(
        root,
        "scope.json",
        {
            "fictional": True,
            "purpose": "Internal proposal acceptance exercise only",
            "inputs": {name: digest(raw) for name, raw in files.items()},
            "customer_data": False,
            "storage": "Private local exercise directory",
            "disclosure": "No external calls. Recorded analysis, simulated specialists and approvals.",
        },
    )
    for name, raw in files.items():
        (sources / name).write_bytes(raw)

    study = decode((RECORDS / "study.json").read_bytes())
    analysis = root / "analysis"
    replay = discover(
        argparse.Namespace(
            sources=[sources / names[0], sources / names[1]],
            research=[sources / names[2]],
            max_runs=4,
            out=analysis,
        ),
        Replay(study),
    )
    require(replay["status"] == "ok", "PILOT_RESEARCH_FAILED")
    brief = analysis / "brief.json"
    spec = decode(brief.read_bytes())
    require(
        decode((analysis / "study.json").read_bytes())["documents"] == study["documents"]
        and digest(spec) == study["brief_digest"]
        and spec == decode((RECORDS / "brief.json").read_bytes()),
        "PILOT_INPUT_CHANGED",
    )

    # Keep the historical model output intact. Apply the editorial review to a separate input.
    terms = digest(files["terms.txt"])[-12:]
    meeting = digest(files["meeting.md"])[-12:]
    spec["title"] = "Annual renewal cost excluding tax"
    spec["nodes"]["F-004"]["label"] = "Annual cost ceiling"
    spec["nodes"]["CR-001"]["label"] = "Within budget (excl. tax)"
    spec["comparison"]["period"] = "Coming contract year, excluding tax"
    spec["comparison"]["selection_rule"] = "lowest_eligible"
    spec["comparison"]["reviewed_ranking"] = {
        "order": [["F-003"], ["F-002"], ["F-001"]],
        "eligible": ["F-002", "F-003"],
    }
    spec["nodes"]["F-002"]["source"] = f"S003-1 / S003-2 quotes.txt lines-1-2 {digest(files['quotes.txt'])[-12:]}"
    spec["comparison"]["sources"] = {
        "selection": f"terms.txt lines-3-5 {terms}",
        "challenge": f"meeting.md line-7 {meeting} / terms.txt lines-3-5 {terms}",
    }
    spec["challenge"] = (
        "Training included. Review if terms change, costs exceed budget, or another plan costs less or ties."
    )
    save(root, "proposal-input.json", spec)
    case = root / "project"
    command(
        "run",
        root / "proposal-input.json",
        "--customer",
        "fictional",
        "--project",
        "renewal",
        "--mode",
        "Auto",
        "--defer-build",
        "--out",
        case,
    )
    workspace = Workspace(case)
    service = Service(workspace, confirm=lambda *_: True)

    def simulate_confirmation(challenge):
        reply = service.invoke(
            request(workspace.read(), "approval.record", challenge_id=challenge, response="approve")
        )
        require(reply["status"] == "ok", "PILOT_CONFIRMATION_FAILED")

    def draft():
        reply = Coordinator(workspace, RecordingHost()).execute()
        require(reply["result"]["next"] == "handover", "PILOT_REVIEW_FAILED")
        return workspace.read()["bundle"]["directory"]

    original = draft()
    amendment = files["quote-amendment.txt"]
    amount = re.search(rb"Plan C now costs (\d+) JPY per year excluding tax\.", amendment.splitlines()[0])
    require(amount, "PILOT_INPUT_CHANGED")
    change = command(
        "preview",
        case,
        "F-003",
        amount[1].decode(),
        "--reason",
        f"quote-amendment.txt lines-1-2 {digest(amendment)[-12:]}",
    )["result"]
    simulate_confirmation(change["change_id"])
    command("apply", case, change["change_id"])
    impacts = command("refresh", case)["changes"]
    require("F-003" in impacts["estimate.xlsx"], "PILOT_IMPACT_MISSING")
    corrected = draft()
    simulate_confirmation("handover")
    require(command("package", case)["result"]["status"] == "ready", "PILOT_PACKAGE_HELD")
    checks = command("pilot", case, "--form", root / "review.json")["result"]
    require(not checks["pilot_complete"] and checks["human_review"] is None, "UNEXPECTED_REVIEW")
    save(
        root,
        "checks.json",
        {
            "fictional": True,
            "simulated_approvals": True,
            "original": original,
            "corrected": corrected,
            "impacts": impacts,
            "checks": checks,
            "verdict": result(workspace.read())["verdict"],
        },
    )
    return case


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True, help="New private exercise directory")
    project = prepare(cli.parse_args().out)
    print(f"Fictional exercise only. Human review pending in {project.parent}")
