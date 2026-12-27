"""Reproduce the fictional modernization exercise with offline host doubles only."""

import argparse
import json
from copy import deepcopy
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from nexusmith import advice_pack, dissent, strategy
from nexusmith.brief import ROOT, compute, digest, encoded, require
from nexusmith.parallel import Coordinator
from nexusmith.service import Service, request, verify
from nexusmith.workspace import Workspace
from tests.test_parallel import RecordingHost

PROJECT = "synthetic-modernization"
PURPOSE = "internal_analysis"
AFFECTED = ["M02", "M03", "M04", "M05", "M06"]
# The key is fixed independently of the calculation and saved before executing any scenario.
TRUTH = {
    "baseline": ["stage", 394000000, 36, 30000000, 430000000, []],
    "delay": ["replace", 409000000, 51, 45000000, 430000000, AFFECTED],
    "correction": ["replace", 394000000, 36, 30000000, 380000000, []],
    "combined": ["replace", 409000000, 51, 45000000, 380000000, AFFECTED],
}
CONFLICTS = {
    "retention_meets_service_floor": False,
    "staged_base_is_total_cost": False,
    "delay_keeps_original_deadline": False,
    "permission_to_share_supplier_diagram": False,
}
BINDINGS = {
    "data-strategy": (
        "M02",
        "Validate order consistency and compare the non-product alternative.",
    ),
    "ai-strategy": (
        "M04",
        "Evaluate support and test assistance separately from business acceptance.",
    ),
    "finops": (
        "M01",
        "Verify infrastructure scope. Do not add separately modelled costs to all-in offers.",
    ),
    "risk-review": (
        "M05",
        "Recheck exceptions and rollback evidence before retirement.",
    ),
    "counsel-review": (
        "M02",
        "Keep dual operation and external diagram use on hold pending counsel.",
    ),
}


def save(path, data):
    with path.open("xb") as stream:
        stream.write(encoded(data))


def evidence(folder, data):
    folder.mkdir(mode=0o700)
    # These are scoped extracts of the fictional terms, pricing, memo and technical report.
    documents = {}
    for ref, item in data["facts"].items():
        title = item["source"].split(" / ")[0]
        documents.setdefault(title, {})[ref] = item
    require(
        set(documents)
        == {
            "Business requirements",
            "Meeting memo",
            "Price sheet",
            "Technical findings",
            "Contract",
        },
        "PILOT_SOURCES",
    )
    for title, rows in documents.items():
        file = folder / (title.lower().replace(" ", "-") + ".json")
        save(
            file,
            {"project": PROJECT, "purpose": PURPOSE, "title": title, "facts": rows},
        )
    save(folder / "catalog.json", data["architecture"]["catalog"])
    save(
        folder / "amendment.json",
        {
            "project": PROJECT,
            "source": "Price sheet / replacement",
            "revision": 2,
            "ref": "F-015",
            "value": "380000000",
            "unit": "JPY",
        },
    )
    save(
        folder / "delay.json",
        {
            "project": PROJECT,
            "step": "M02",
            "revision": 2,
            "ref": "AS-028",
            "value": "15",
            "unit": "months",
        },
    )


def domains(folder):
    folder.mkdir(mode=0o700)
    require(set(BINDINGS) == advice_pack.TOPICS.keys(), "PILOT_TOPIC_MISMATCH")
    bindings = {}
    for topic, (step, instruction) in BINDINGS.items():
        source = import_module("nexusmith." + topic.replace("-", "_")).example()
        require(
            source.get("project", PROJECT) == PROJECT
            and source.get("fictional", True) is True,
            "PILOT_SCOPE_DENIED",
        )
        if topic == "data-strategy":
            source["company"] = "Synthetic modernization (fictional)"
        binding = {
            "project": PROJECT,
            "purpose": PURPOSE,
            "topic": topic,
            "input": digest(source),
            "step": step,
            "review": instruction,
        }
        directory = folder / topic
        receipt = advice_pack.build(topic, source, directory)
        observed = advice_pack.verify(directory)
        report = strategy.load(directory / "assessment.json")
        require(
            receipt["manifest"] == observed["manifest"]
            and observed["topic"] == topic
            and observed["assessment"] == report["status"]
            and digest(strategy.load(directory / "input.json")) == binding["input"],
            "PILOT_DOMAIN_MISMATCH",
        )
        bindings[topic] = {
            **binding,
            "manifest": observed["manifest"],
            "status": report["status"],
            "summary": report["summary"],
        }
    save(folder / "bindings.json", bindings)
    return bindings


def require_bindings(folder, bindings):
    require(set(bindings) == BINDINGS.keys(), "PILOT_TOPIC_MISMATCH")
    holds = []
    for topic, binding in bindings.items():
        directory = folder / topic
        receipt = advice_pack.verify(directory)
        source = strategy.load(directory / "input.json")
        report = strategy.load(directory / "assessment.json")
        require(
            binding["project"] == PROJECT
            and binding["purpose"] == PURPOSE
            and binding["topic"] == topic
            and binding["input"] == digest(source)
            and binding["manifest"] == receipt["manifest"]
            and receipt["topic"] == topic
            and receipt["assessment"] == binding["status"]
            and binding["summary"] == report["summary"]
            and (binding["step"], binding["review"]) == BINDINGS[topic],
            "PILOT_SCOPE_DENIED",
        )
        if binding["status"] != "ok":
            holds.append(topic)
    return sorted(holds)


def cases(root, base):
    results = {}
    for name, expected in TRUTH.items():
        source = deepcopy(base)
        for change in ("amendment", "delay"):
            if (
                name == "combined"
                or (name == "delay" and change == "delay")
                or (name == "correction" and change == "amendment")
            ):
                notice = strategy.load(root / "sources" / f"{change}.json")
                original = source["facts"][notice["ref"]]
                require(
                    notice["project"] == PROJECT
                    and notice["unit"] == original["unit"]
                    and notice["revision"] > original["revision"],
                    "PILOT_SCOPE_DENIED",
                )
                original.update(value=notice["value"], revision=notice["revision"])
        path = root / f"{name}.json"
        save(path, source)
        folder = root / name
        args = SimpleNamespace(
            input=path,
            out=folder,
            previous=None if name == "baseline" else root / "baseline",
        )
        reply = strategy.generate(args)
        _, report, _ = strategy.checked(folder)
        plan = report["migration"]
        options = {r["id"]: r for r in report["options"]}
        actual = [
            report["result"]["selected"],
            options["stage"]["values"]["cost"],
            plan["retirement"],
            plan["double_cost"],
            options["replace"]["values"]["cost"],
            reply["review"].get("steps", []),
        ]
        require(actual == expected, "PILOT_ANSWER_MISMATCH", name)
        if name != "baseline":
            require(
                reply["review"]["recommendation"]
                and not reply["review"]["manual_review"],
                "PILOT_APPROVAL",
            )
        require(
            options["retain"]["tests"]["availability"] == "fail"
            and options["retain"]["points"] is None,
            "PILOT_ANSWER_MISMATCH",
        )
        brief = strategy.load(folder / "brief.json")
        ledger = compute(brief)
        require(
            ledger["verdict"] == "pass"
            and all(
                ledger["rows"][ref]["exact"] == str(value)
                for ref, value in zip(
                    brief["metrics"],
                    (options[actual[0]]["values"][k] for k in strategy.AXES),
                )
            ),
            "PILOT_LEDGER_MISMATCH",
        )
        results[name] = {
            "observed": actual,
            "recommendation_review": reply["review"].get("recommendation"),
            "staged_deadline": options["stage"]["tests"]["months"],
            "retention_service": options["retain"]["tests"]["availability"],
        }
    return results


def settle_fixture(workspace, metric):
    state = workspace.read()
    envelope = {
        "id": "DS-001",
        "project_uid": state["project_uid"],
        "content_rev": state["content_rev"],
        "disclosure": "internal",
    }
    claims = []
    decisions = {}
    for task, note in sorted(state["submissions"].items()):
        total = note["role"] == "B04"
        claims.append(
            {
                "task": task,
                "run": note["run_ref"],
                "dimensions": {
                    "scope": "total" if total else "incremental",
                    "period": "5 years",
                    "unit": "JPY",
                    "criterion": "affordability",
                    "assumption": "tax excluded",
                },
            }
        )
        decisions[note["run_ref"]] = "accept" if total else "reject"
    actions = [
        {
            "action": "open",
            "severity": "major",
            "max_checks": 1,
            "budget": 0,
            "owner": "CFO",
            "needed": "Confirm the cost boundary against the five-year cost schedule.",
            "claims": claims,
        },
        {"action": "check", "units": 0, "refs": [metric]},
        {
            "action": "resolve",
            "reason": "Use five-year total costs for all options.",
            "uncertainty": "No binding vendor commitment is assumed.",
            "dispositions": decisions,
        },
    ]
    for action in actions:
        filename = action["action"] + ".json"
        save(workspace.inbox / filename, {**envelope, **action})
        response = dissent.command(
            SimpleNamespace(workspace=workspace.root, record=filename)
        )
        item = response["result"]["item"]
        require(
            item["causes"] == ["scope"] and item["route"] == "recalculate",
            "PILOT_DISAGREEMENT",
        )
    return item["resolution"]


def guided(root, name):
    """Simulate two host identities. Destroy all simulated approvals before returning."""
    spec = strategy.load(root / name / "brief.json")
    with TemporaryDirectory(dir=root) as tmp:
        workspace = Workspace(Path(tmp) / "project")
        api = Service(
            workspace, confirm=lambda key, _: key in ("question", "recommendation")
        )
        req = {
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
        require(api.invoke(req)["status"] == "ok", "PILOT_SETUP")
        first, second = RecordingHost(), RecordingHost()
        first.name, second.name = "codex", "claude"
        metric = compute(spec)["rows"][spec["metrics"][0]]["ref"]

        def conflicting(role, note):
            note["finding"] = (
                "Use five-year total costs."
                if role == "B04"
                else "Use the incremental amount."
            )
            note["basis_refs"] = [metric]
            note["counterevidence"] = [
                "The price sheet distinguishes baseline and migration charges."
            ]

        first.hook = conflicting
        first_stop = Coordinator(workspace, first).execute()
        require(
            first_stop["result"]["next"] == "question" and not first.calls,
            "PILOT_QUESTION_GATE",
        )

        def approve(key):
            response = api.invoke(
                request(
                    workspace.read(),
                    "approval.record",
                    challenge_id=key,
                    response="approve",
                )
            )
            require(response["status"] == "ok", "PILOT_APPROVAL_FIXTURE")

        approve("question")
        # Intentionally interrupt after two independent analyses and switch the host adapter.
        reply = Coordinator(workspace, first, max_runs=2).execute()
        require(reply["issues"][0]["code"] == "RUN_LIMIT", "PILOT_INTERRUPT")
        before = workspace.read()["submissions"]
        resolution = settle_fixture(workspace, metric)
        resumed = Coordinator(Workspace(workspace.root), second).execute()
        state = workspace.read()
        require(
            resumed["result"]["next"] == "recommendation"
            and not state["bundle"]
            and all(state["submissions"][k] == v for k, v in before.items()),
            "PILOT_REPLAY",
        )
        require(
            [
                p["dissent"][0]["resolution"]
                for p in second.calls
                if p["stage"] in ("synthesis", "challenge")
            ]
            == [resolution, resolution],
            "PILOT_DISAGREEMENT",
        )
        approve("recommendation")
        stop = Coordinator(Workspace(workspace.root), second).execute()
        state = workspace.read()
        require(
            stop["result"]["next"] == "handover"
            and not state["package"]
            and not verify(workspace, state),
            "PILOT_HANDOVER",
        )
        calls = [p["task_ref"] for p in first.calls + second.calls]
        require(
            len(calls) == len(set(calls)) == len(state["tasks"]), "PILOT_DUPLICATE_TASK"
        )
        files = workspace.files(state["bundle"])
        folder = root / f"{name}-review"
        folder.mkdir(mode=0o700)
        for filename, content in files.items():
            with (folder / filename).open("xb") as stream:
                stream.write(content)
        return {
            "mode": "Guided",
            "hosts": ["codex-fixture", "claude-fixture"],
            "gates": [
                first_stop["result"]["next"],
                resumed["result"]["next"],
                stop["result"]["next"],
            ],
            "verified_files": sorted(files),
            "unique_tasks": len(calls),
            "published": False,
            "simulated_approvals_only": True,
            "scope_disagreement": "recalculated and reviewed",
        }


def exercise(root):
    root.mkdir(mode=0o700, exist_ok=False)
    save(
        root / "answer-key.json",
        {
            "cases": TRUTH,
            "conflicts": CONFLICTS,
            "unchanged": ["M01", "as-is.drawio", "target.drawio"],
        },
    )
    data = strategy.load(ROOT / "examples/modernization.json")
    require(data["project"] == PROJECT, "PILOT_SCOPE_DENIED")
    evidence(root / "sources", data)
    bindings = domains(root / "domains")
    holds = require_bindings(root / "domains", bindings)
    outcomes = cases(root, data)
    approvals = {name: guided(root, name) for name in ("baseline", "combined")}
    baseline, revised = (
        strategy.load(root / name / "assessment.json")
        for name in ("baseline", "combined")
    )
    require(
        baseline["migration"]["steps"][0] == revised["migration"]["steps"][0]
        and all(
            (root / "baseline" / name).read_bytes()
            == (root / "combined" / name).read_bytes()
            for name in ("as-is.drawio", "target.drawio")
        ),
        "PILOT_UNEXPECTED_CHANGE",
    )
    counsel = strategy.load(root / "domains/counsel-review/assessment.json")
    conflicts = {
        "retention_meets_service_floor": outcomes["baseline"]["retention_service"]
        == "pass",
        "staged_base_is_total_cost": outcomes["baseline"]["observed"][1]
        == int(data["facts"]["F-013"]["value"]),
        "delay_keeps_original_deadline": outcomes["delay"]["staged_deadline"] == "pass",
        "permission_to_share_supplier_diagram": counsel["authorized"] is True,
    }
    require(
        conflicts == CONFLICTS and "counsel-review" in holds, "PILOT_CONFLICT_MISSED"
    )
    refs = {}
    for file in (root / "sources").glob("*.json"):
        for key, fact in strategy.load(file).get("facts", {}).items():
            require(
                key not in refs and data["facts"][key] == fact, "PILOT_TRACE_MISMATCH"
            )
            refs[key] = f"{file.name}#{key}@{fact['revision']}"
    require(refs.keys() == data["facts"].keys(), "PILOT_TRACE_MISMATCH")
    save(root / "trace.json", refs)
    report = {
        "project": PROJECT,
        "scope": "Fictional offline rehearsal only",
        "status": "held",
        "holds": holds,
        "scenarios": outcomes,
        "guided": approvals,
        "conflicts": conflicts,
        "checks": {
            "source_extracts": [len(refs), len(data["facts"])],
            "known_conflicts": [len(conflicts), len(CONFLICTS)],
            "schedule_and_cost_cases": [len(outcomes), len(TRUTH)],
            "domain_envelopes": [len(bindings), len(BINDINGS)],
        },
        "live_comparison": {
            variant: {
                "status": "not_measured",
                "major_omissions": None,
                "human_minutes": None,
                "rework_minutes": None,
                "provider_cost": None,
            }
            for variant in ("lead_only", "specialists")
        },
        "human_approval": False,
        "delivery": False,
    }
    save(root / "result.json", report)
    lines = [
        "# Fictional modernization / internal rehearsal",
        "",
        "Hold external use and implementation. Human counsel and investment review remain open.",
        "The corrected offer outranks staged migration. A delay alone also breaks the retirement deadline.",
        "Use combined/decision.md and combined/strategy.xlsx to inspect costs and constraints.",
        "The following analyses are scoped substudies. Their amounts are not additional program charges.",
        "",
    ]
    for topic, item in bindings.items():
        lines.extend(
            [
                f"## {item['step']} / {topic} ({item['status']})",
                item["summary"],
                item["review"],
                f"See domains/{topic}/working-paper.md.",
                "",
            ]
        )
    lines.append(
        "Both hosts and gate responses were simulated. Live assessments and labor costs are unmeasured."
    )
    with (root / "executive-review.md").open("x") as stream:
        stream.write("\n".join(lines) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    print(json.dumps(exercise(parser.parse_args().out), indent=2))


if __name__ == "__main__":
    main()
