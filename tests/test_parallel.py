"""Exercise the coordinator without a provider account or network access."""

import json
import os
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Event, Lock
from unittest.mock import patch

from nexusmith.brief import ROOT, Problem, decode, proposal_team
from nexusmith.cli import main
from nexusmith.parallel import Coordinator
from nexusmith.service import Service, request
from nexusmith.specialists import Host, assess
from nexusmith.workspace import Workspace


def concern(kind, ref):
    return {
        "kind": kind,
        "ref": ref,
        "claim": "The quote covers the entire term.",
        "reason": "The renewal period needs confirmation.",
        "remedy": "Check the term against the current quote.",
    }


class RecordingHost:
    name = "test"
    model = "fixture"

    def __init__(self):
        self.calls = []
        self.lock = Lock()
        self.active = self.peak = 0
        self.barrier = None
        self.hook = None

    def check(self):
        pass

    def run(self, packet, cancelled):
        with self.lock:
            self.calls.append(packet)
            index = len(self.calls)
            self.active += 1
            self.peak = max(self.peak, self.active)
        role = packet["role"]["role"]
        try:
            if self.barrier and index <= self.barrier.parties:
                self.barrier.wait(timeout=5)
            answer = {
                "run_id": packet["run_id"],
                "input_digest": packet["input_digest"],
                "finding": f"Independent assessment by {role}",
                "concerns": [],
                "basis_refs": [packet["evidence"][0]["ref"]],
                "assumptions": [],
                "counterevidence": ["Check the alternative"],
                "open_questions": [],
            }
            if packet.get("available_specialists"):
                answer["specialist_requests"] = []
            if self.hook:
                self.hook(role, answer)
            return answer, {"input_tokens": 19}
        finally:
            with self.lock:
                self.active -= 1


class ParallelTests(unittest.TestCase):
    def test_fix_review_and_recheck_material_issue(self):
        from nexusmith.changes import revise

        self.init()

        def dissent(role, note):
            if role == "Q04":
                note["concerns"] = [concern("material_omission", note["basis_refs"][0])]

        self.host.hook = dissent
        self.assertEqual(self.run_team()["result"]["blocked"], ["Q04"])
        draft = revise(self.ws, self.ws.read(), {"fail": "Recheck the contract term."}, "Clarify term")[
            "result"
        ]
        change = draft["change_id"]
        self.assertIn("before", draft["edits"]["fail"])
        self.assertEqual(len(draft["objections"]), 1)
        approval = self.call("approval.record", challenge_id=change, response="approve")
        self.call(
            "change.apply",
            change_id=change,
            operation_id=draft["proposed_operation_id"],
            intent_digest=draft["intent_digest"],
            approval_refs=[approval["approval_ref"]],
        )
        self.assertNotIn("resolved", self.ws.read()["objections"][0])
        self.host.hook = None
        reply = self.run_team()
        self.assertEqual(reply["result"]["next"], "handover")
        item = self.ws.read()["objections"][0]
        self.assertEqual(item["resolved"]["revision"], 2)
        self.assertEqual(set(item["resolved"]["reviewers"]), {"Q01", "Q04"})
        self.assertEqual({p["role"]["role"] for p in self.host.calls if p.get("recheck")}, {"Q01", "Q04"})

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.host = RecordingHost()
        self.spec = decode((ROOT / "examples/maintenance.json").read_bytes())
        self.spec["topics"] = ["finance", "scalar"]

    def init(self, mode="Auto", budget=0, outputs=None):
        self.ws = Workspace(self.root / mode)
        self.api = Service(self.ws, confirm=lambda *_: True)
        data = {
            "schema_version": "1.0",
            "action": "project.create",
            "operation_id": "OP-123",
            "customer_id": "test",
            "project_id": "test",
            "purpose": "internal_analysis",
            "question": self.spec["question"],
            "owner": self.spec["owner"],
            "mode": mode,
            "initial_policy": {
                "brief": self.spec,
                "startup": {
                    "audience": "internal",
                    "deadline": "unspecified",
                    "budget": {"limit": budget},
                    "required_outputs": outputs or ["workbook", "slides", "document", "diagram"],
                },
            },
        }
        self.assertEqual(self.api.invoke(data)["status"], "ok")

    def run_team(self, **kwargs):
        return Coordinator(self.ws, self.host, **kwargs).execute()

    def call(self, action, **params):
        reply = self.api.invoke(request(self.ws.read(), action, **params))
        self.assertEqual(reply["status"], "ok", reply)
        return reply["result"]

    def approve(self, key):
        return self.call("approval.record", challenge_id=key, response="approve")["approval_ref"]

    def test_concurrency_isolation_order_review_and_exact_resume(self):
        self.init()
        self.host.barrier = Barrier(2)
        response = self.run_team(jobs=2)
        self.assertEqual(response["status"], "needs_approval", response)
        self.assertEqual(response["result"]["next"], "handover")
        self.assertEqual(self.host.peak, 2)
        calls = self.host.calls
        self.assertEqual(len(calls), len({p["run_id"] for p in calls}))
        by_role = {p["role"]["role"]: p for p in calls}
        self.assertEqual(len(calls), len(by_role))
        for role in ("D05", "D09"):
            self.assertNotIn("findings", by_role[role])
            self.assertNotIn("recommendation", by_role[role])
            self.assertNotIn("project_uid", by_role[role])
        self.assertEqual(by_role["D05"]["evidence"], by_role["D09"]["evidence"])
        self.assertEqual({n["role"] for n in by_role["O01"]["findings"]}, {"B04", "D01", "D05", "D09"})
        self.assertEqual([n["role"] for n in by_role["Q01"]["findings"]], ["O01"])
        self.assertEqual([n["role"] for n in by_role["C02"]["findings"]], ["O01", "Q01"])
        self.assertIn("proposal.pptx", by_role["Q04"]["extracts"])
        self.assertIn("=C", str(by_role["Q03"]["extracts"]["estimate.xlsx"]))
        self.assertNotIn("findings", by_role["Q04"])
        self.assertEqual(self.ws.read()["review"]["level"], "L2")
        prior = self.ws.read()
        rerun = self.run_team()
        self.assertEqual(rerun["result"]["started"], 0)
        self.assertEqual(prior, self.ws.read())
        proof = self.approve("handover")
        self.assertEqual(self.run_team()["status"], "ok")
        s = self.ws.read()
        self.assertIsNone(s["package"])
        package = self.call(
            "package.prepare",
            audience="internal",
            required_files=list(s["bundle"]["hashes"]),
            artifact_refs=list(s["bundle"]["refs"].values()),
            review_refs=[s["review"]["ref"]],
            approval_refs=[proof],
        )
        self.assertEqual(package["status"], "ready")

    def test_guided_and_strict_approval_boundaries(self):
        for mode, keys in (
            ("Guided", ["question", "recommendation", "handover"]),
            ("Strict", ["question", "plan", "recommendation", "production", "review", "handover"]),
        ):
            self.init(mode)
            self.host = RecordingHost()
            for key in keys:
                reply = self.run_team()
                self.assertEqual(reply["status"], "needs_approval", reply)
                self.assertEqual(reply["result"]["next"], key)
                if key in ("question", "plan"):
                    self.assertEqual(self.host.calls, [])
                if key in ("recommendation", "production"):
                    self.assertFalse(self.ws.read().get("bundle"))
                    self.assertEqual(self.host.calls[-1]["stage"], "challenge")
                if key == "review":
                    self.assertFalse(any(p["stage"] == "verification" for p in self.host.calls))
                self.approve(key)
            self.assertEqual(self.run_team()["status"], "ok")

    def test_failure_is_redacted_and_only_failed_task_retried(self):
        self.init()

        def reject(role, note):
            if role == "D05":
                raise RuntimeError("PRIVATE_ERROR")

        self.host.hook = reject
        reply = self.run_team(jobs=4)
        self.assertEqual(reply["status"], "partial", reply)
        self.assertEqual(reply["issues"][0]["code"], "HOST_FAILED")
        self.assertNotIn("PRIVATE_ERROR", json.dumps(reply))
        self.assertNotIn("PRIVATE_ERROR", json.dumps(self.ws.read()["executions"]))
        self.assertEqual(len(self.ws.read()["submissions"]), 3)
        self.assertEqual(self.run_team()["issues"][0]["code"], "RETRY_CONFIRMATION_REQUIRED")
        self.host.hook = None
        self.assertEqual(self.run_team(retry_failed=True)["result"]["next"], "handover")
        roles = [p["role"]["role"] for p in self.host.calls]
        self.assertEqual(roles.count("D05"), 2)
        self.assertEqual(roles.count("D09"), 1)
        self.assertEqual(len({p["run_id"] for p in self.host.calls}), len(roles))

    def test_run_and_local_budget_caps(self):
        self.init(budget=5)
        first = self.run_team(max_runs=1, units=2)
        self.assertEqual(first["issues"][0]["code"], "RUN_LIMIT")
        self.assertEqual(first["result"]["next"], "parallel")
        self.assertEqual(len(self.host.calls), 1)
        second = self.run_team(units=2)
        self.assertEqual(second["issues"][0]["code"], "BUDGET_EXCEEDED")
        self.assertEqual(self.ws.read()["balance"], 1)
        self.assertEqual(len(self.host.calls), 2)

    def test_rebuttal_stops_production_and_review(self):
        self.spec["nodes"]["F-012"]["value"] = "100000000"
        self.init()

        def challenge(role, note):
            if role == "Q01":
                note["concerns"] = [concern("missing_evidence", note["basis_refs"][0])]

        self.host.hook = challenge
        reply = self.run_team()
        self.assertEqual(reply["result"]["verdict"], "pass")
        self.assertEqual(reply["result"]["blocked"], ["Q01"])
        details = reply["result"]["blocking_issues"]
        self.assertEqual(details, self.call("project.status")["blocking_issues"])
        self.assertEqual(details[0]["kind"], "missing_evidence")
        self.assertEqual(details[0]["severity"], "major")
        self.assertEqual(details[0]["role"], "Q01")
        self.assertEqual(self.run_team()["result"]["started"], 0)
        self.assertEqual(reply["issues"][0]["code"], "REBUTTAL_REQUIRED")
        self.assertIsNone(self.ws.read()["bundle"])
        self.assertFalse(any(c["stage"] in {"verification", "production"} for c in self.host.calls))

    def test_material_dissent_reaches_lead_and_critic_without_suppressing_peers(self):
        self.init()

        def dissent(role, note):
            if role == "B04":
                ref = note["basis_refs"][0]
                note.update(
                    concerns=[concern("contradiction", ref), concern("clarification", ref)],
                    finding="The quoted period contradicts the stated term.",
                )

        self.host.hook = dissent
        reply = self.run_team(jobs=1)
        self.assertEqual(reply["result"]["blocked"], ["B04"])
        self.assertEqual(reply["result"]["verdict"], "fail")
        self.assertEqual(len(reply["result"]["blocking_issues"]), 1)
        self.assertEqual(reply["result"]["blocking_issues"][0]["severity"], "critical")
        by_role = {p["role"]["role"]: p for p in self.host.calls}
        self.assertNotIn("findings", by_role["D09"])
        for role in ("O01", "Q01"):
            dissent = next(n for n in by_role[role]["findings"] if n["role"] == "B04")
            self.assertEqual(dissent["concerns"][0]["kind"], "contradiction")
            self.assertEqual(dissent["severity"], "critical")
        self.assertIsNone(self.ws.read()["bundle"])

    def test_failed_business_criterion_can_be_reported_through_independent_review(self):
        self.init()

        def clarify(role, note):
            note["finding"] = "The five-year cost exceeds the cap by JPY 50 million."
            if role == "Q01":
                note["concerns"] = [
                    dict(
                        concern("clarification", note["basis_refs"][0]),
                        claim="Amounts exclude tax.",
                        reason="An explicit label improves clarity.",
                        remedy="Label the chart as excluding tax.",
                    )
                ]

        self.host.hook = clarify
        reply = self.run_team()
        result = reply["result"]
        self.assertEqual(result["verdict"], "fail")
        self.assertTrue(all(p["business_verdict"] == "fail" for p in self.host.calls))
        self.assertEqual(result["specialists"]["Q01"]["severity"], "minor")
        self.assertEqual(result["specialists"]["O01"]["severity"], "none")
        self.assertEqual(result["blocking_issues"], [])
        self.assertEqual(result["review"]["level"], "L2")
        self.assertEqual(result["next"], "handover")
        self.assertEqual(reply["status"], "needs_approval")

    def test_unverified_values_and_contradictory_checks_stop_before_host_launch(self):
        self.spec["checks"] = {"CR-001": True}
        self.init()
        self.assertEqual(self.run_team()["issues"][0]["code"], "CONTRADICTORY_CLAIM")
        del self.spec["checks"]
        self.spec["nodes"]["F-012"]["value"] = None
        self.init("Guided")
        self.call("workflow.start", **self.ws.read()["startup"])
        self.approve("question")
        self.assertEqual(self.run_team()["issues"][0]["code"], "UNKNOWN_VALUE")
        self.assertFalse(self.host.calls)

    def test_reviewer_can_hold_a_draft_even_when_all_earlier_reviews_pass(self):
        self.init()

        def disclosure(role, note):
            if role == "Q04":
                note["concerns"] = [
                    dict(
                        concern("scope_violation", note["basis_refs"][0]),
                        claim="The slide discloses a restricted price.",
                        reason="The audience is not authorized to view the quote.",
                        remedy="Remove the restricted disclosure.",
                    )
                ]

        self.host.hook = disclosure
        reply = self.run_team()
        self.assertEqual(reply["result"]["blocked"], ["Q04"])
        self.assertEqual(reply["result"]["blocking_issues"][0]["severity"], "critical")
        self.assertEqual(reply["issues"][0]["code"], "REBUTTAL_REQUIRED")
        self.assertIsNotNone(self.ws.read()["bundle"])
        self.assertIsNone(self.ws.read()["package"])
        self.assertNotIn("handover", self.ws.read()["confirmations"])

    def test_manual_major_is_never_silently_downgraded(self):
        self.init()
        self.call("workflow.start", **self.ws.read()["startup"])
        tasks = self.call(
            "plan.build",
            goal="Compare estimates",
            stage_names=["analysis"],
            capability_requirements=[],
            outputs=self.ws.read()["outputs"],
            constraints={},
        )["tasks"]
        ref = next(k for k, t in tasks.items() if t["role"] == "B04")
        args = {"task_ref": ref, "input_refs": ["F-012@1"], "budget_request": {"amount": 0}}
        ticket = self.call("task.run", **args)
        note = {
            "task_ref": ref,
            "project_uid": ticket["project_uid"],
            "content_rev": ticket["content_rev"],
            "basis_refs": args["input_refs"],
            "severity": "major",
            "usage": 0,
            "finding": "Verify missing fees.",
        }
        (self.ws.inbox / ticket["return_file"]).write_text(json.dumps(note))
        self.call("task.run", **args)
        reply = self.run_team()
        self.assertEqual(reply["result"]["blocked"], ["B04"])
        self.assertEqual(reply["result"]["blocking_issues"][0]["reason"], note["finding"])
        self.assertIsNone(self.ws.read()["bundle"])

    def test_interrupted_session_requires_explicit_retry_and_is_charged_once_per_attempt(self):
        self.init(budget=10)

        def interrupt(role, note):
            raise KeyboardInterrupt

        self.host.hook = interrupt
        self.assertEqual(self.run_team(jobs=1, units=1)["issues"][0]["code"], "INTERRUPTED")
        state = self.ws.read()
        key, attempt = next(iter(state["executions"].items()))
        self.assertEqual(attempt["status"], "running")
        self.assertEqual(self.run_team(units=1)["issues"][0]["code"], "RETRY_CONFIRMATION_REQUIRED")
        self.assertEqual(self.ws.read()["balance"], 9)
        self.host.hook = None
        coordinator = Coordinator(self.ws, self.host, max_runs=1, units=1, retry_failed=True)
        self.assertEqual(coordinator.execute()["result"]["started"], 1)
        recovered = self.ws.read()["executions"][key]
        self.assertEqual(recovered["attempt"], 2)
        self.assertNotEqual(attempt["run_id"], recovered["run_id"])
        self.assertEqual(self.ws.read()["balance"], 8)
        self.assertEqual(coordinator.execute()["result"]["started"], 1)
        self.assertEqual(self.ws.read()["balance"], 7)

    def test_manual_answer_reused_and_edited_draft_blocks_revalidation(self):
        self.init()
        self.call("workflow.start", **self.ws.read()["startup"])
        tasks = self.call(
            "plan.build",
            goal="Compare alternatives",
            stage_names=["analysis"],
            capability_requirements=[],
            outputs=self.ws.read()["outputs"],
            constraints={},
        )["tasks"]
        ref = next(k for k, t in tasks.items() if t["role"] == "D09")
        args = {"task_ref": ref, "input_refs": ["F-012@1"], "budget_request": {"amount": 0}}
        ticket = self.call("task.run", **args)
        note = {
            "task_ref": ref,
            "project_uid": ticket["project_uid"],
            "content_rev": ticket["content_rev"],
            "basis_refs": args["input_refs"],
            "severity": "none",
            "usage": 0,
            "finding": "Manual assessment",
        }
        (self.ws.inbox / ticket["return_file"]).write_text(json.dumps(note))
        self.call("task.run", **args)
        reply = self.run_team()
        self.assertEqual(reply["result"]["specialists"]["D09"]["finding"], "Manual assessment")
        self.assertNotIn("D09", [p["role"]["role"] for p in self.host.calls])
        edited = self.ws.root / reply["result"]["directory"] / "analysis.md"
        edited.write_text("Manual changes")
        issue = self.run_team()["issues"][0]
        self.assertEqual(issue["code"], "VERIFIED_DRAFT_REQUIRED")
        self.assertTrue(issue["path"].startswith("analysis.md#calculation-inputs/"))
        self.assertTrue(issue["affected_refs"])
        self.assertEqual(edited.read_text(), "Manual changes")

    def test_pinned_guide_reaches_manual_and_parallel_tasks_without_changing_the_team(self):
        from nexusmith.decision_briefs import project_guides
        from nexusmith.playbooks import playbook

        measured = project_guides()
        self.assertTrue({"I02", "I06", "I07"} <= measured.keys())
        self.spec["topics"] = list(measured)
        self.spec["decision_guides"] = {r: g["id"] for r, g in measured.items()}
        self.init()
        self.call("workflow.start", **self.ws.read()["startup"])
        tasks = self.call(
            "plan.build",
            goal="Review the proposed decisions",
            stage_names=["analysis"],
            capability_requirements=[],
            outputs=self.ws.read()["outputs"],
            constraints={},
        )["tasks"]
        for role, definition in measured.items():
            key = next(k for k, t in tasks.items() if t["role"] == role)
            ticket = self.call(
                "task.run", task_ref=key, input_refs=["F-012@1"], budget_request={"amount": 0}
            )
            self.assertEqual(ticket["guide"], definition)
            if role == "I06":
                result_path = self.ws.inbox / ticket["return_file"]
                result_path.write_text(json.dumps({
                    "task_ref": key, "project_uid": ticket["project_uid"],
                    "content_rev": ticket["content_rev"], "basis_refs": ["F-012@1"],
                    "severity": "none", "usage": 0,
                    "finding": "The approved release is " + definition["id"],
                }))
                reply = self.api.invoke(request(
                    self.ws.read(), "task.run", task_ref=key, input_refs=["F-012@1"],
                    budget_request={"amount": 0},
                ))
                self.assertEqual(reply["issues"][0]["code"], "INTERNAL_GUIDE_REFERENCE")
                self.assertNotIn(key, self.ws.read()["submissions"])
                result_path.unlink()
        self.assertEqual(self.run_team()["result"]["next"], "handover")
        observed = {p["role"]["role"]: p["guide"] for p in self.host.calls}
        self.assertEqual(set(observed), {t["role"] for t in tasks.values()})
        for role, guide in observed.items():
            self.assertEqual(guide, measured.get(role, playbook(role)))
        self.assertEqual(self.run_team()["result"]["started"], 0)

    def test_unknown_refs_wrong_session_or_extra_action_are_never_accepted(self):
        self.init()

        def invalid(role, note):
            if role == "B04":
                note["basis_refs"] = ["F-999@1"]
            if role == "D01":
                note["run_id"] = "wrong"
            if role == "D05":
                note["action"] = "approval.record"
            if role == "D09":
                note["input_digest"] = "wrong"

        self.host.hook = invalid
        reply = self.run_team(jobs=4)
        self.assertEqual(reply["status"], "partial", reply)
        self.assertFalse(self.ws.read()["submissions"])
        self.assertFalse(self.ws.read()["approvals"])
        self.assertEqual(len(self.host.calls), 4)

    def test_concurrent_coordinators_and_late_results(self):
        self.init()
        started, release = Event(), Event()

        def pause(role, note):
            started.set()
            release.wait(5)

        self.host.hook = pause
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(self.run_team, jobs=1)
            try:
                self.assertTrue(started.wait(4))
                with self.assertRaisesRegex(Problem, "COORDINATOR_ACTIVE"):
                    self.run_team()
                status = self.call("project.status")
                self.assertEqual(next(iter(status["executions"].values()))["status"], "running")
                state = self.ws.read()
                replan = request(
                    state,
                    "plan.build",
                    goal=state["goal"],
                    stage_names=state["stages"],
                    capability_requirements=[],
                    outputs=state["outputs"],
                    constraints={},
                )
                self.assertEqual(self.api.invoke(replan)["issues"][0]["code"], "WORKFLOW_ACTIVE")
                preview = self.call(
                    "change.preview",
                    changes=[
                        {
                            "op": "replace",
                            "target_ref": "F-012@1",
                            "reason": "Source correction",
                            "fields": {"value": "100000000"},
                        }
                    ],
                )
                proof = self.approve(preview["change_id"])
                self.call(
                    "change.apply",
                    operation_id=preview["proposed_operation_id"],
                    change_id=preview["change_id"],
                    intent_digest=preview["intent_digest"],
                    approval_refs=[proof],
                )
            finally:
                release.set()
            self.assertEqual(future.result()["status"], "conflict")
        self.assertFalse(self.ws.read()["submissions"])
        self.assertEqual(len(self.host.calls), 1)

    def test_dry_run_requires_no_host_and_performs_no_writes(self):
        self.init()
        before = self.ws.read()
        with patch("shutil.which", return_value=None), redirect_stdout(StringIO()) as stream:
            self.assertEqual(main(["parallel", str(self.ws.root), "--host", "codex", "--dry-run"]), 0)
            self.assertIn("D09", json.loads(stream.getvalue())["result"]["stages"]["analysis"])
        self.assertEqual(self.ws.read(), before)
        self.assertFalse((self.ws.root / ".parallel.lock").exists())

    def test_customer_ai_additions_match_the_dry_run_and_resume(self):
        self.spec.update(topics=["ai", "data", "finance", "S02"], scope="customer")
        self.init(budget=100)
        preview = Coordinator(self.ws, self.host, units=2).execute(dry_run=True)["result"]
        self.assertEqual(preview["selection"]["complexity"], "complex")
        self.assertEqual(preview["selection"]["added"], ["A07", "B07", "D03", "F10"])
        self.assertEqual(preview["required_units"], 2 * preview["pending_runs"])
        self.assertFalse(self.ws.read()["tasks"])

        def counsel(role, answer):
            if role == "B07":
                answer["counsel"] = {
                    "ref": answer["basis_refs"][0], "clause": "unknown", "version": "unknown",
                    "recipient": "attorney", "question": "What terms govern this proposed use?",
                }

        self.host.hook = counsel
        first = self.run_team(max_runs=1, units=2)
        self.assertEqual(first["issues"][0]["code"], "RUN_LIMIT")
        later = Coordinator(self.ws, self.host, units=2).execute(dry_run=True)["result"]
        self.assertEqual(later["selection"], preview["selection"])
        self.assertEqual(later["pending_runs"], preview["pending_runs"] - 1)
        self.assertEqual(self.run_team(units=2)["result"]["next"], "handover")
        self.assertCountEqual(
            [p["role"]["role"] for p in self.host.calls],
            [role for roles in preview["stages"].values() for role in roles],
        )
        self.assertEqual(self.ws.read()["balance"], 100 - preview["required_units"])

    def conditional_team(self, mode="Auto", budget=100):
        self.spec.update(
            topics=["aws", "onprem"], staffing={"initial_limit": 4, "estimates": {"F01": 4, "F10": 6}}
        )
        self.init(mode, budget)

        def ask(role, answer):
            if role in {"F02", "F06"}:
                answer["specialist_requests"] = [
                    {"role": "F10", "ref": answer["basis_refs"][0], "reason": "Check egress rates."}
                ]

        self.host.hook = ask

    def evidence_team(self, limit=4, mode="Auto", budget=100):
        self.spec.update(topics=["aws", "onprem"], staffing={
            "minimal": True, "initial_limit": limit, "estimates": {"F01": 4, "F10": 6},
            "evidence": {"usage_charges": ["F-013", "F-012"]},
        })
        self.init(mode, budget)
        self.host.hook = lambda role, note: (
            note.update(basis_refs=["F-012@1", "F-013@1"]) if role == "F10" else None
        )

    def test_evidence_review_is_required_even_without_a_model_request(self):
        from nexusmith.changes import invalidate
        from nexusmith.staffing import focus_refs

        self.evidence_team()
        plan = Coordinator(self.ws, self.host, units=2).execute(dry_run=True)["result"]
        self.assertEqual(plan["selection"]["policy"], "proposal@5")
        self.assertEqual(plan["required_followup"], ["F10"])
        self.assertEqual(plan["conditional_runs"], 0)
        self.assertEqual(plan["maximum_units"], plan["required_units"])
        self.assertEqual(plan["pending_runs"], 1 + sum(map(len, plan["stages"].values())))
        first = self.run_team(max_runs=len(plan["stages"]["analysis"]), units=2)
        self.assertEqual(first["issues"][0]["code"], "RUN_LIMIT")
        self.assertEqual(first["result"]["pending"]["analysis"], ["F10"])
        self.assertEqual(first["result"]["selection"]["assigned_estimate"], 10)
        preview = Coordinator(self.ws, self.host, units=2).execute(dry_run=True)["result"]
        self.assertEqual(preview["pending_runs"], sum(map(len, preview["stages"].values())))
        self.assertNotIn("required_followup", preview)
        self.assertEqual(self.run_team(units=2)["result"]["next"], "handover")
        self.assertEqual(self.ws.read()["balance"], 100 - plan["required_units"])
        (review,) = [p for p in self.host.calls if p["role"]["role"] == "F10"]
        self.assertEqual(review["focus_refs"], ["F-012@1", "F-013@1"])
        self.assertNotIn("findings", review)
        state = self.ws.read()
        invalidate(state)
        state["versions"]["F-012"] += 1
        self.assertEqual(focus_refs(state, "F10"), ["F-012@2", "F-013@1"])
        self.assertEqual(state["selection"], plan["selection"])

    def test_cited_and_intake_requests_share_one_strict_followup(self):
        self.evidence_team(mode="Strict")
        def ask(role, note):
            if role == "F02":
                note["specialist_requests"] = [
                    {"role": "F10", "ref": note["basis_refs"][0], "reason": "Review annual usage."}
                ]
            if role == "F10":
                note.update(basis_refs=["AS-001@1", "F-012@1", "F-013@1"])
        self.host.hook = ask
        for stage in ("question", "plan", "plan"):
            self.assertEqual(self.run_team()["result"]["next"], stage)
            self.approve(stage)
        self.assertEqual(self.run_team()["result"]["next"], "recommendation")
        self.assertEqual(sum(p["role"]["role"] == "F10" for p in self.host.calls), 1)
        active = self.ws.read()["selection"]["activated"]["F10"]
        self.assertEqual(len(active), 3)
        self.assertEqual(sum(r.get("origin") == "intake" for r in active), 2)

    def test_required_evidence_review_does_not_override_the_project_budget(self):
        self.evidence_team(budget=4)
        self.assertEqual(self.run_team(units=1)["issues"][0]["code"], "BUDGET_EXCEEDED")
        self.assertEqual(self.ws.read()["balance"], 0)
        self.assertFalse({"O01", "F10"} & {p["role"]["role"] for p in self.host.calls})

    def test_source_owners_fit_in_wave_one_but_must_cite_all_evidence(self):
        self.evidence_team(limit=10)
        plan = Coordinator(self.ws, self.host).execute(dry_run=True)["result"]
        self.assertEqual(plan["selection"]["initial_estimate"], 10)
        self.assertEqual(plan["selection"]["deferred"], [])
        self.assertIn("F10", plan["stages"]["analysis"])
        self.host.hook = None
        self.assertEqual(self.run_team()["issues"][0]["code"], "INVALID_REFERENCE")
        self.assertNotIn("O01", [p["role"]["role"] for p in self.host.calls])

    def test_unavailable_mandatory_second_wave_stops_before_launch(self):
        self.evidence_team()
        self.call("workflow.start", **self.ws.read()["startup"])
        plan = self.call(
            "plan.build", goal=self.spec["question"], stage_names=["analysis"],
            capability_requirements=[], outputs=self.ws.read()["outputs"],
            constraints={"unavailable": ["F10"]},
        )
        self.assertFalse(plan["can_start"])
        self.assertEqual(plan["missing"], ["F10"])
        self.assertEqual(self.run_team()["issues"][0]["code"], "MISSING_CAPABILITY")
        self.assertFalse(self.host.calls)

    def adaptive_team(self, mode="Auto", budget=100):
        self.spec.update(topics=["aws", "onprem"], staffing={
            "minimal": True, "adaptive": True, "initial_limit": 4, "estimates": {"F01": 4, "F10": 6}
        })
        self.init(mode, budget)

    def test_adaptive_review_recomputes_reservations_after_a_correction(self):
        from nexusmith.changes import invalidate

        self.adaptive_team()
        preview = self.run_team_preview()
        self.assertEqual(preview["selection"]["decision_factors"], ["assumption"])
        self.assertEqual(preview["required_followup"], ["F10"])
        self.assertEqual(preview["conditional_runs"], 0)
        self.assertEqual(self.run_team(units=2)["result"]["next"], "handover")
        self.assertEqual(self.ws.read()["balance"], 100 - preview["required_units"])
        state = self.ws.read()
        selection = state["selection"]
        self.assertEqual(selection["activated"]["F10"][0]["origin"], "assessment")
        self.assertEqual(selection["assigned_estimate"], 10)
        state["brief"]["nodes"]["CR-001"]["inputs"] = ["F-013", "E-003"]
        state["brief"]["nodes"]["E-003"]["inputs"] = ["F-013"]
        state["brief"]["nodes"]["E-003"]["unit"] = "JPY"
        state["brief"]["nodes"]["F-014"] = dict(state["brief"]["nodes"]["F-013"], value="42")
        state["brief"]["nodes"]["CR-001"]["inputs"][0] = "F-014"
        invalidate(state)
        self.assertEqual(selection["decision_factors"], [])
        self.assertEqual(selection["required_followup"], [])
        self.assertEqual(selection["assigned_estimate"], 4)
        self.assertNotIn("F10", [t["role"] for t in state["tasks"].values()])
        state["brief"]["nodes"]["F-014"]["value"] = None
        selection["unavailable"] = ["F10", "F01"]
        invalidate(state)
        self.assertEqual(selection["decision_factors"], ["unresolved_value"])
        self.assertEqual(state["missing"], ["F01", "F10"])

    def run_team_preview(self):
        return Coordinator(self.ws, self.host, units=2).execute(dry_run=True)["result"]

    def test_direct_check_keeps_independent_challenge_and_verification(self):
        from tests.business_cases import planning_input

        self.spec = planning_input("renewal")
        self.init(budget=100, outputs=["slides"])
        plan = self.run_team_preview()
        self.assertEqual(plan["analysis_route"], {"route": "lead_only", "advisers": [], "reasons": []})
        self.assertEqual(plan["stages"]["challenge"], ["Q01"])
        self.assertIn("Q04", plan["stages"]["verification"])
        self.spec["nodes"]["F-001"]["value"] = "200"
        self.init("Strict", budget=100, outputs=["slides"])
        route = self.run_team_preview()["analysis_route"]
        self.assertEqual(route["route"], "review_scope")
        self.assertEqual(route["reasons"], ["at_threshold", "strict_review"])
        self.assertFalse(self.host.calls)

    def test_sensitivity_requires_current_evidence_and_replans_after_correction(self):
        from nexusmith.changes import invalidate
        from tests.routing_cases import intake

        self.spec = intake("studio", scoped=True)
        nodes = self.spec["nodes"]
        nodes["AS-001"] = dict(nodes["F-001"], value="9999", label="Higher quote")
        self.spec["staffing"]["sensitivity"] = {"CR-001": ["AS-001"]}
        self.init(budget=100)
        plan = self.run_team_preview()
        self.assertEqual(plan["analysis_route"]["route"], "specialists")
        self.assertIn("F10", plan["analysis_route"]["advisers"])
        self.assertEqual(plan["required_followup"], ["F10"])
        self.assertEqual(plan["selection"]["policy"], "proposal@8")
        refs = ["AS-001@1", "F-001@1", "F-002@1"]
        self.host.hook = lambda role, note: (
            note.update(basis_refs=refs) if role in ("F01", "F10") else None
        )
        self.assertEqual(self.run_team(units=2)["result"]["next"], "handover")
        for role in ("F01", "F10"):
            (packet,) = [p for p in self.host.calls if p["role"]["role"] == role]
            self.assertEqual(packet["focus_refs"], refs)
        self.assertEqual(self.run_team_preview()["analysis_route"], plan["analysis_route"])
        state = self.ws.read()
        state["brief"]["nodes"]["AS-001"]["value"] = nodes["F-002"]["value"]
        invalidate(state)
        self.assertFalse(state["selection"]["required_followup"])
        self.assertFalse(state["selection"]["sensitivity_reviews"])
        self.assertNotIn("F10", [task["role"] for task in state["tasks"].values()])

    def test_scoped_review_tracks_local_reasons_and_replans_after_corrections(self):
        from nexusmith.changes import invalidate
        from tests.routing_cases import intake

        self.spec = intake("harbor", scoped=True)
        nodes = self.spec["nodes"]
        nodes["AS-001"] = dict(nodes["F-003"])
        nodes["CR-002"]["inputs"][0] = "AS-001"
        self.init(budget=100)
        preview = self.run_team_preview()
        self.assertEqual(preview["required_followup"], ["F10", "I02"])
        self.assertEqual(self.run_team(units=2)["result"]["next"], "handover")
        state = self.ws.read()
        policy = state["selection"]
        self.assertEqual(policy["activated"]["F10"][0]["factors"], ["at_threshold"])
        self.assertEqual(policy["activated"]["I02"][0]["factors"], ["assumption"])
        self.assertEqual(policy["assigned_estimate"], 10)
        state["brief"]["nodes"]["CR-002"]["inputs"][0] = "F-003"
        policy["unavailable"] = ["F09", "F10", "I02"]
        invalidate(state)
        self.assertEqual(policy["required_followup"], ["F10"])
        self.assertEqual(policy["assigned_estimate"], 4)
        self.assertEqual(policy["activated"], {})
        self.assertEqual(state["missing"], ["F09", "F10"])

    def test_scoped_review_keeps_evidence_and_peer_requests(self):
        from tests.routing_cases import intake

        self.spec = intake("harbor", scoped=True)
        self.spec["staffing"]["evidence"] = {"interfaces": ["F-003"]}
        self.init(budget=100)

        def ask(role, note):
            if role == "F02":
                note["specialist_requests"] = [
                    {"role": "I02", "ref": note["basis_refs"][0], "reason": "Check the cutover."}
                ]
            if role == "I02":
                note["basis_refs"] = ["F-001@1", "F-003@1"]

        self.host.hook = ask
        plan = self.run_team_preview()
        self.assertEqual(plan["required_followup"], ["F10", "I02"])
        self.assertEqual(plan["selection"]["additional_reviews"], {"F10": ["multiple_platforms"]})
        self.assertEqual(self.run_team(units=2)["result"]["next"], "handover")
        self.assertEqual(sum(p["role"]["role"] == "I02" for p in self.host.calls), 1)
        self.assertEqual(len(self.ws.read()["selection"]["activated"]["I02"]), 2)

    def test_scoped_review_blocks_unavailable_assignments_before_launch(self):
        from tests.routing_cases import intake

        self.spec = intake("harbor", scoped=True)
        self.init(budget=100)
        self.call("workflow.start", **self.ws.read()["startup"])
        plan = self.call(
            "plan.build", goal=self.spec["question"], stage_names=["analysis"],
            capability_requirements=[], outputs=self.ws.read()["outputs"],
            constraints={"unavailable": ["F01", "F10", "I02"]},
        )
        self.assertEqual(plan["missing"], ["F01", "F10"])
        self.assertEqual(plan["selection"]["unavailable"], ["F01", "F10", "I02"])
        self.assertEqual(self.run_team()["issues"][0]["code"], "MISSING_CAPABILITY")
        self.assertFalse(self.host.calls)

    def test_adaptive_strict_review_keeps_peer_focus_and_requires_new_approval(self):
        self.adaptive_team(mode="Strict")
        def request_review(role, note):
            if role == "F02":
                note["specialist_requests"] = [
                    {"role": "F10", "ref": note["basis_refs"][0], "reason": "Confirm the quantity."}
                ]
        self.host.hook = request_review
        for stage in ("question", "plan", "plan"):
            self.assertEqual(self.run_team()["result"]["next"], stage)
            self.approve(stage)
        self.assertEqual(self.run_team()["result"]["next"], "recommendation")
        (packet,) = [p for p in self.host.calls if p["role"]["role"] == "F10"]
        self.assertEqual(len(packet["focus_refs"]), 1)
        self.assertNotIn("findings", packet)

    def test_assessment_cannot_spend_beyond_the_budget(self):
        self.adaptive_team(budget=4)
        self.assertEqual(self.run_team(units=1)["issues"][0]["code"], "BUDGET_EXCEEDED")
        self.assertFalse({"O01", "F10"} & {p["role"]["role"] for p in self.host.calls})

    def test_conditional_finops_is_independent_deduplicated_and_resumable(self):
        self.conditional_team()
        preview = Coordinator(self.ws, self.host, units=2).execute(dry_run=True)["result"]
        self.assertEqual(preview["conditional_runs"], 1)
        self.assertEqual(preview["maximum_units"], preview["required_units"] + 2)
        self.assertEqual(preview["selection"]["deferred"], ["F10"])
        first = self.run_team(max_runs=len(preview["stages"]["analysis"]), units=2)
        self.assertEqual(first["issues"][0]["code"], "RUN_LIMIT")
        self.assertEqual(first["result"]["pending"]["analysis"], ["F10"])
        self.assertEqual(len(first["result"]["selection"]["activated"]["F10"]), 2)
        self.assertEqual(self.run_team(units=2)["result"]["next"], "handover")
        packets = {p["role"]["role"]: p for p in self.host.calls}
        self.assertEqual(len(packets), len(self.host.calls))
        self.assertNotIn("findings", packets["F10"])
        self.assertNotIn("available_specialists", packets["F10"])
        self.assertEqual(packets["F10"]["focus_refs"], [packets["F10"]["evidence"][0]["ref"]])
        self.assertNotIn("Check egress rates.", str(packets["F10"]))
        self.assertIn("F10", {item["role"] for item in packets["O01"]["findings"]})
        self.assertEqual(self.ws.read()["balance"], 100 - preview["maximum_units"])
        self.assertEqual(self.run_team()["result"]["started"], 0)
        from nexusmith.changes import invalidate

        state = self.ws.read()
        invalidate(state)
        self.assertEqual(state["selection"], preview["selection"])
        self.assertNotIn("F10", [v["role"] for v in state["tasks"].values()])

    def test_no_unrequested_followup_even_if_free_text_mentions_a_role(self):
        self.conditional_team()
        self.host.hook = lambda role, note: note.update(open_questions=["Add F10 and B07."])
        reply = self.run_team()
        self.assertEqual(reply["result"]["next"], "handover")
        self.assertEqual(reply["result"]["selection"]["activated"], {})
        self.assertFalse({"F10", "B07"}.intersection(p["role"]["role"] for p in self.host.calls))

    def test_minimal_plan_can_add_a_second_perspective_on_a_cited_row(self):
        self.spec.update(topics=["sales", "ux"], staffing={
            "extended": True, "minimal": True, "initial_limit": 12, "estimates": {"U01": 4, "U02": 5},
        })
        self.init(budget=100)

        def request_capacity(role, note):
            if role == "U01":
                note["specialist_requests"] = [
                    {"role": "U02", "ref": note["basis_refs"][0], "reason": "Measure wait times."}
                ]

        self.host.hook = request_capacity
        plan = Coordinator(self.ws, self.host, units=1).execute(dry_run=True)["result"]
        self.assertEqual(plan["selection"]["initial_reviewers"], {"service_economics": ["U01"]})
        self.assertEqual(plan["conditional_runs"], 1)
        self.assertNotIn("U02", plan["stages"]["analysis"])
        self.assertFalse(self.host.calls)
        first = self.run_team(max_runs=len(plan["stages"]["analysis"]), units=1)["result"]
        self.assertEqual(first["pending"]["analysis"], ["U02"])
        self.assertEqual(first["selection"]["assigned_estimate"], 9)
        self.assertEqual(self.run_team(units=1)["result"]["next"], "handover")
        self.assertEqual(self.ws.read()["balance"], 100 - plan["required_units"] - 1)
        (extra,) = [p for p in self.host.calls if p["role"]["role"] == "U02"]
        self.assertTrue(extra["focus_refs"])
        self.assertNotIn("Measure wait times.", str(extra))

    def test_multi_domain_requests_are_charged_once_and_resume_without_a_third_wave(self):
        from nexusmith.changes import invalidate

        rates = {"A02": 3, "D04": 5, "U01": 6, "U02": 8}
        self.spec.update(topics=["ai", "data", "sales", "ux"],
                         staffing={"extended": True, "initial_limit": 3, "estimates": rates})
        self.init(budget=100)

        def ask(role, note):
            if role in {"A01", "D01"}:
                note["specialist_requests"] = [
                    {"role": extra, "ref": note["basis_refs"][0], "reason": "Validate the sample."}
                    for extra in ("D04", "U01")
                ]

        self.host.hook = ask
        preview = Coordinator(self.ws, self.host, units=1).execute(dry_run=True)["result"]
        self.assertEqual(preview["conditional_runs"], 3)
        self.assertEqual(preview["selection"]["assigned_estimate"], 3)
        first = self.run_team(max_runs=len(preview["stages"]["analysis"]), units=1)
        self.assertEqual(first["issues"][0]["code"], "RUN_LIMIT")
        self.assertEqual(first["result"]["pending"]["analysis"], ["D04", "U01"])
        selection = first["result"]["selection"]
        self.assertEqual(selection["assigned_estimate"], 14)
        self.assertEqual(selection["maximum_estimate"], 22)
        self.assertEqual(len(selection["activated"]["U01"]), 2)
        self.assertEqual(self.run_team(units=1)["result"]["next"], "handover")
        self.assertEqual(self.ws.read()["balance"], 100 - preview["required_units"] - 2)
        for role in ("D04", "U01"):
            (packet,) = [p for p in self.host.calls if p["role"]["role"] == role]
            self.assertTrue(packet["focus_refs"])
            self.assertNotIn("available_specialists", packet)
            self.assertNotIn("Validate the sample.", str(packet))
        self.assertNotIn("U02", {p["role"]["role"] for p in self.host.calls})
        state = self.ws.read()
        invalidate(state)
        self.assertEqual(state["selection"], preview["selection"])

    def test_followup_waits_for_fresh_strict_approval(self):
        self.conditional_team("Strict")
        for stage in ("question", "plan"):
            self.assertEqual(self.run_team()["result"]["next"], stage)
            self.approve(stage)
        paused = self.run_team()
        self.assertEqual(paused["result"]["next"], "plan")
        self.assertEqual(paused["result"]["pending"]["analysis"], ["F10"])
        self.approve("plan")
        self.assertEqual(self.run_team()["result"]["next"], "recommendation")
        self.assertEqual(sum(p["role"]["role"] == "F10" for p in self.host.calls), 1)

    def test_manual_requests_and_automatic_resume_share_one_plan(self):
        self.conditional_team()
        self.call("workflow.start", **self.ws.read()["startup"])
        tasks = self.call(
            "plan.build", goal=self.spec["question"], stage_names=["analysis"],
            capability_requirements=[], outputs=self.ws.read()["outputs"], constraints={},
        )["tasks"]
        by_role = {v["role"]: k for k, v in tasks.items()}
        params = {"input_refs": ["F-012@1"], "budget_request": {"amount": 1}}
        early = self.api.invoke(request(self.ws.read(), "task.run", task_ref=by_role["O01"], **params))
        self.assertEqual(early["issues"][0]["code"], "SPECIALIST_REQUIRED")
        for role in ("B04", "F01", "F02", "F06"):
            key = by_role[role]
            ticket = self.call("task.run", task_ref=key, **params)
            self.assertEqual(list(ticket["available_specialists"]), ["F10"])
            note = {
                "task_ref": key, "basis_refs": ["F-012@1"], "content_rev": 1,
                "project_uid": ticket["project_uid"], "severity": "none",
                "finding": "Reviewed.", "usage": 1, "specialist_requests": [],
            }
            if role == "F02":
                note["specialist_requests"].append({"role": "F10", "ref": "F-012@1", "reason": "Check fees."})
            (self.ws.inbox / ticket["return_file"]).write_text(json.dumps(note))
            self.assertFalse(self.call("task.run", task_ref=key, **params)["reused"])
            self.assertTrue(self.call("task.run", task_ref=key, **params)["reused"])
        self.host.hook = lambda role, note: note.update(basis_refs=["F-012@1"])
        self.assertEqual(self.run_team()["result"]["next"], "handover")
        self.assertEqual(self.host.calls[0]["role"]["role"], "F10")
        self.assertEqual(self.host.calls[0]["focus_refs"], ["F-012@1"])
        self.assertEqual(self.ws.read()["balance"], 96)

    def test_followup_respects_capability_and_budget(self):
        self.conditional_team()
        self.call("workflow.start", **self.ws.read()["startup"])
        self.call(
            "plan.build", goal=self.spec["question"], stage_names=["analysis"],
            capability_requirements=[], outputs=self.ws.read()["outputs"],
            constraints={"unavailable": ["F10"]},
        )
        self.assertEqual(self.run_team()["issues"][0]["code"], "MISSING_CAPABILITY")
        self.assertEqual(self.ws.read()["missing"], ["F10"])
        self.assertFalse(any(p["role"]["role"] == "F10" for p in self.host.calls))
        self.host = RecordingHost()
        self.conditional_team("Guided", budget=4)
        self.run_team()
        self.approve("question")
        self.assertEqual(self.run_team(units=1)["issues"][0]["code"], "BUDGET_EXCEEDED")
        self.assertEqual(self.ws.read()["balance"], 0)
        self.assertFalse(any(p["role"]["role"] == "F10" for p in self.host.calls))

    def test_unavailable_added_specialist_prevents_launch(self):
        self.spec["topics"] = ["aws", "onprem"]
        self.init()
        self.call("workflow.start", **self.ws.read()["startup"])
        plan = self.call(
            "plan.build", goal=self.spec["question"], stage_names=["analysis"],
            capability_requirements=["finance"], outputs=self.ws.read()["outputs"],
            constraints={"unavailable": ["F10"]},
        )
        self.assertEqual(plan["selection"]["added"], ["F01", "F10"])
        self.assertEqual(plan["missing"], ["F10"])
        self.assertFalse(plan["can_start"])
        self.assertEqual(self.run_team()["issues"][0]["code"], "MISSING_CAPABILITY")
        self.assertFalse(self.host.calls)


class SpecialistSelection(unittest.TestCase):
    def test_adaptive_plans_are_opt_in_and_only_expand_relevant_topics(self):
        spec = decode((ROOT / "examples/maintenance.json").read_bytes())
        spec["topics"] = ["aws", "onprem"]
        policy = {"minimal": True, "initial_limit": 4, "estimates": {"F01": 4, "F10": 6}}
        def choose(**kwargs):
            return proposal_team(dict(spec, staffing=policy | kwargs), [], mode="Auto", audience="internal")[1]
        self.assertEqual(choose(), choose(adaptive=False))
        for args in ({"adaptive": 1}, {"adaptive": True, "minimal": False}):
            with self.assertRaisesRegex(Problem, "INVALID_STAFFING"):
                choose(**args)
        plan = choose(adaptive=True)
        self.assertEqual(plan["policy"], "proposal@6")
        self.assertEqual(plan["additional_reviews"], {"F10": ["multiple_platforms"]})
        self.assertEqual(plan["added"], choose()["added"])
        both = choose(adaptive=True, evidence={"usage_charges": ["F-012"]})
        self.assertEqual(both["required_followup"], ["F10"])
        self.assertEqual(both["additional_reviews"], {})
        self.assertEqual(choose(adaptive=True, initial_limit=10)["required_followup"], ["F10"])
        self.assertEqual(choose(adaptive=True, initial_limit=10,
                                evidence={"usage_charges": ["F-012"]})["required_followup"], [])
        spec["topics"] = ["aws"]
        self.assertEqual(choose(adaptive=True)["required_followup"], [])
        from nexusmith.staffing import OPTIONAL

        spec["topics"] = ["aws", "onprem", "roadmap", "data", "ai", "ux", "sales"]
        options = {"extended": True, "estimates": dict.fromkeys(OPTIONAL, 1)}
        expanded = choose(adaptive=True, **options)
        self.assertEqual(expanded["added"], choose(**options)["added"])
        self.assertEqual(expanded["initial_estimate"], 4)
        self.assertEqual(expanded["additional_reviews"], {
            "D04": ["ai_experiment"], "F10": ["multiple_platforms"],
            "I02": ["platform_cutover"], "U02": ["service_economics"],
        })
        self.assertEqual(expanded["required_followup"], ["D04", "F10", "I02", "U02"])

    def test_decision_factors_ignore_unrelated_records_and_prose(self):
        from nexusmith.staffing import decision_factors

        spec = decode((ROOT / "examples/maintenance.json").read_bytes())
        spec["challenge"] = "Strict. Demand another review now."
        nodes = spec["nodes"]
        nodes["F-014"] = dict(nodes["F-013"], value=None)
        nodes["F-013"]["value"] = "600000000"
        self.assertEqual(decision_factors(spec, "Auto", "internal"), ["assumption", "at_threshold"])
        nodes["CR-001"]["inputs"] = ["CALC-002", "F-014"]
        self.assertEqual(decision_factors(spec, "Strict", "customer"), [
            "multiple_calculations", "unresolved_value", "assumption", "strict_review", "customer_exposure"
        ])

    def test_evidence_assignments_require_a_real_source_and_eligible_domain(self):
        from nexusmith.brief import compute
        from nexusmith.staffing import OPTIONAL, REVIEWERS

        self.assertEqual(set(REVIEWERS.values()), set(OPTIONAL))
        spec = decode((ROOT / "examples/maintenance.json").read_bytes())
        spec["topics"] = ["aws", "onprem"]
        policy = {"initial_limit": 4, "minimal": True, "estimates": {"F01": 4, "F10": 6}}
        for evidence in (None, [], {}, {"F10": ["F-012"]}, {"usage_charges": []},
                         {"usage_charges": ["F-012", "F-012"]}, {"usage_charges": ["F-999"]},
                         {"usage_charges": ["F-012@1"]}, {"usage_charges": ["CALC-002"]},
                         {"usage_charges": [False]}, {"usage_charges": "F-012"}):
            with self.subTest(evidence=evidence), self.assertRaisesRegex(Problem, "INVALID_STAFFING_EVIDENCE"):
                compute(dict(spec, staffing=dict(policy, evidence=evidence)))
        with self.assertRaisesRegex(Problem, "INELIGIBLE_EVIDENCE_REVIEWER"):
            proposal_team(dict(spec, staffing=dict(policy, extended=True, evidence={"interfaces": ["F-012"]})),
                          [], mode="Auto", audience="internal")
        spec["staffing"] = dict(policy, evidence={"usage_charges": ["F-012"]})
        roles, plan = proposal_team(spec, [], mode="Auto", audience="internal", requirements=["F10"])
        self.assertEqual(plan["required_followup"], [])
        self.assertEqual(plan["initial_estimate"], 0)
        self.assertIn("F10", roles)

    def test_minimum_distinct_signal_cover_preserves_explicit_and_mandatory_roles(self):
        from nexusmith.staffing import OPTIONAL

        topics = ["aws", "onprem", "data", "ai", "finance", "roadmap", "sales", "ux", "strategy"]
        policy = {"extended": True, "initial_limit": 100, "estimates": dict.fromkeys(OPTIONAL, 2)}

        def choose(rules, *requirements):
            return proposal_team(
                {"topics": topics, "staffing": rules}, ["workbook"], mode="Strict",
                audience="customer", requirements=requirements,
            )

        full, old = choose(policy)
        self.assertEqual((full, old), choose(dict(policy, minimal=False)))
        rules = dict(policy, minimal=True)
        roles, plan = choose(rules)
        self.assertEqual(plan["policy"], "proposal@4")
        self.assertEqual(plan["deferred"], ["A02", "F01", "I02", "U02"])
        self.assertEqual(full.keys() - roles.keys(), set(plan["deferred"]))
        self.assertEqual(len(plan["initial_reviewers"]), 8)
        self.assertEqual((plan["initial_estimate"], plan["maximum_estimate"]), (12, 20))
        self.assertEqual(plan["uncovered_signals"], [])
        self.assertTrue({"Q01", "Q04", "D03", "D08", "A07", "B07", "S02", "B04"} <= roles.keys())
        roles, plan = choose(rules, "U02", "I02")
        self.assertTrue({"U02", "I02"} <= roles.keys())
        self.assertEqual(plan["initial_reviewers"]["service_economics"], ["U02"])
        self.assertEqual(plan["initial_estimate"], 8)
        self.assertTrue({"U01", "F09"} <= set(plan["deferred"]))
        _, plan = choose(dict(rules, initial_limit=0), "U01")
        self.assertEqual(plan["assigned_estimate"], 0)
        self.assertEqual(len(plan["uncovered_signals"]), 7)
        self.assertNotIn("service_economics", plan["uncovered_signals"])
        with self.assertRaisesRegex(Problem, "INVALID_STAFFING"):
            choose(dict(rules, minimal=1))
        with self.assertRaisesRegex(Problem, "STAFFING_ESTIMATE_REQUIRED"):
            choose(dict(rules, estimates={}))

    def test_minimal_infrastructure_prefers_coverage_then_cost_and_stable_order(self):
        def select(rates, topics=()):
            return proposal_team(
                {"topics": ["aws", "onprem", *topics],
                 "staffing": {"minimal": True, "initial_limit": 10, "estimates": rates}},
                ["slides"], mode="Auto", audience="internal",
            )[1]

        self.assertEqual(select({"F01": 2, "F10": 2})["deferred"], ["F10"])
        self.assertEqual(select({"F01": 2, "F10": 1})["deferred"], ["F01"])
        plan = select({"F01": 1, "F10": 9}, ["ai", "finance"])
        self.assertEqual(plan["deferred"], ["F01"])
        self.assertEqual(plan["initial_estimate"], 9)

    def test_extended_selection_is_opt_in_bounded_and_explainable(self):
        from nexusmith.staffing import OPTIONAL

        topics = ["strategy", "sales", "ux", "roadmap", "aws", "ai", "data", "finance"]
        rates = dict.fromkeys(OPTIONAL, 2)
        rates["D04"] = 3

        def choose(policy, *requirements):
            return proposal_team(
                {"topics": topics, "staffing": policy}, ["workbook"], mode="Strict",
                audience="customer", requirements=requirements,
            )

        legacy, plan = choose({"initial_limit": 0, "estimates": {"F10": 2}})
        self.assertEqual(plan["policy"], "proposal@2")
        self.assertEqual(plan["deferred"], ["F10"])
        policy = {"extended": True, "initial_limit": 5, "estimates": rates}
        roles, plan = choose(policy)
        self.assertEqual(plan["policy"], "proposal@3")
        self.assertEqual(plan["coverage"]["D04"], ["ai_experiment", "data_returns"])
        self.assertEqual(set(plan["coverage"]), OPTIONAL.keys() - {"F01"})
        self.assertEqual(plan["initial_estimate"], 5)
        self.assertEqual(plan["maximum_estimate"], 19)
        self.assertEqual(roles.keys() - legacy.keys(), {"A02", "D04"})
        self.assertTrue(legacy.keys() <= roles.keys())
        self.assertTrue({"D03", "D08", "A07", "B07", "S02", "B04", "Q01", "Q03", "Q04"} <= roles.keys())
        roles, plan = choose(dict(policy, initial_limit=0), "U01", "I02")
        self.assertTrue({"U01", "I02"} <= roles.keys())
        self.assertFalse({"U01", "I02"} & plan["coverage"].keys())
        self.assertEqual(plan["initial_estimate"], 0)
        self.assertEqual(plan["maximum_estimate"], 15)
        for changes, error in (
            ({"estimates": {"F10": 2}}, "STAFFING_ESTIMATE_REQUIRED"),
            ({"estimates": dict(rates, B07=2)}, "INVALID_STAFFING"),
            ({"extended": 1}, "INVALID_STAFFING"),
            ({"extended": False}, "INVALID_STAFFING"),
        ):
            with self.subTest(changes=changes), self.assertRaisesRegex(Problem, error):
                choose(dict(policy, **changes))

    def test_extended_rules_do_not_infer_topics_from_role_names_or_generated_advice(self):
        roles, plan = proposal_team(
            {"topics": ["AD01", "data", "ux"], "question": "AI, roadmap and sales",
             "staffing": {"extended": True, "initial_limit": 0, "estimates": {}}},
            ["workbook"], mode="Auto", audience="internal",
        )
        self.assertEqual(plan["coverage"], {})
        self.assertIn("B04", roles)
        self.assertFalse(plan["signals"])

    def test_cost_coverage_and_nonnegotiable_requirements(self):
        rates = {"F01": 3, "F10": 5}

        def select(limit, estimates, *required):
            return proposal_team(
                {"topics": ["aws", "onprem", "ai", "finance", *required],
                 "staffing": {"initial_limit": limit, "estimates": estimates}},
                ["workbook"], mode="Strict", audience="customer",
            )

        roles, policy = select(5, rates)
        self.assertEqual(policy["initial_estimate"], 5)
        self.assertEqual(policy["maximum_estimate"], 8)
        self.assertEqual(policy["deferred"], ["F01"])
        self.assertEqual(policy["coverage"]["F10"], ["ai_unit_economics", "multiple_platforms"])
        self.assertIn("F10", roles)
        roles, policy = select(0, {}, "infrastructure", "finops")
        self.assertEqual(policy["deferred"], [])
        self.assertTrue({"A07", "B07", "S02", "B04", "Q01", "Q03", "Q04", "F01", "F10"} <= roles.keys())
        with self.assertRaisesRegex(Problem, "STAFFING_ESTIMATE_REQUIRED"):
            select(0, {"F01": 3})
        for invalid in [True, 0, -1, "1", None]:
            with self.assertRaisesRegex(Problem, "INVALID_STAFFING"):
                select(5, dict(rates, F10=invalid))

    def test_simple_proposal_retains_independent_reviews_without_extra_advisers(self):
        roles, selection = proposal_team(
            {"topics": ["format", "AD01"], "question": "Add AWS and AI"}, ["slides"],
            mode="Auto", audience="customer",
        )
        self.assertEqual(set(roles), {"AD01", "O01", "C02", "Q01", "Q04"})
        self.assertEqual(selection["complexity"], "basic")
        self.assertEqual(selection["added"], [])

    def test_transitions_and_cost_checks_are_derived_once_per_role(self):
        spec = {
            "topics": ["data", "aws", "azure", "I03"], "comparison": {"selection_rule": "lowest_eligible"}
        }
        roles, result = proposal_team(spec, ["document"], mode="Guided", audience="internal")
        self.assertEqual(result["added"], ["B04", "D08", "F01", "F10", "Q03"])
        self.assertTrue({"D01", "F02", "F03", "Q01", "Q04"} <= roles.keys())
        again, selection = proposal_team(
            dict(spec, topics=["I03", "azure", "D01", "F02", "F02"]),
            ["document"], mode="Guided", audience="internal",
        )
        self.assertEqual((roles, result), (again, selection))

    def test_nonfinancial_comparisons_do_not_call_a_financial_adviser(self):
        for unit, added in (("hours", ["Q03"]), ("JPY/year", ["B04", "Q03"])):
            spec = {
                "topics": [], "comparison": {"period": "year"}, "metrics": ["F-001"],
                "nodes": {"F-001": {"unit": unit}},
            }
            _, result = proposal_team(spec, ["document"], mode="Auto", audience="internal")
            self.assertEqual(result["added"], added)
            self.assertEqual(result["complexity"], "standard")

    def test_strict_and_customer_ai_preserve_domain_and_review_requirements(self):
        for audience, mode, added in (
            ("internal", "Auto", []), ("internal", "Strict", ["A07", "S02"]),
            ("customer", "Guided", ["A07", "B07", "S02"]),
        ):
            roles, selection = proposal_team(
                {"topics": []}, ["document"], requirements=["A03"], mode=mode, audience=audience,
            )
            self.assertEqual(selection["added"], added)
            self.assertIn("A03", roles)
        with self.assertRaisesRegex(Problem, "UNSUPPORTED_CAPABILITY"):
            proposal_team({"topics": ["unknown"]}, [], mode="Auto", audience="customer")


class SeverityTests(unittest.TestCase):
    def test_conditional_request_requires_an_allowed_role_and_cited_evidence(self):
        packet = dict(self.packet, available_specialists={"F10": "Costs"})
        valid = {"role": "F10", "ref": "F-001@1", "reason": "Check taxable charges."}
        self.assertEqual(assess(packet, dict(self.answer, specialist_requests=[valid]))["severity"], "none")
        for requests in (
            [valid, valid], [dict(valid, role="Q04")], [dict(valid, ref="F-002@1")],
            [dict(valid, reason=" ")], [dict(valid, reason="x" * 501)],
        ):
            with self.assertRaises(Problem):
                assess(packet, dict(self.answer, specialist_requests=requests))
        with self.assertRaises(Problem):
            assess(self.packet, dict(self.answer, specialist_requests=[valid]))
        with self.assertRaisesRegex(Problem, "INVALID_REFERENCE"):
            assess(dict(self.packet, focus_refs=["F-002@1"]), self.answer)

    def setUp(self):
        self.packet = {
            "run_id": "expected", "input_digest": "expected", "evidence": [{"ref": "F-001@1"}, {"ref": "F-002@1"}]
        }
        self.answer = {
            "run_id": "expected",
            "input_digest": "expected",
            "finding": "Reviewed",
            "basis_refs": ["F-001@1"],
            "concerns": [],
            "assumptions": [],
            "counterevidence": [],
            "open_questions": [],
        }

    def test_severity_depends_only_on_material_defects_and_preserves_every_reason(self):
        for verdict in ("pass", "fail"):
            packet = dict(self.packet, business_verdict=verdict)
            self.assertEqual(assess(packet, self.answer)["severity"], "none")
            for kind, expected in (
                ("clarification", "minor"),
                ("missing_evidence", "major"),
                ("unsupported_claim", "major"),
                ("material_omission", "major"),
                ("contradiction", "critical"),
                ("scope_violation", "critical"),
            ):
                with self.subTest(kind=kind, verdict=verdict):
                    issue = concern(kind, "F-001@1")
                    result = assess(packet, dict(self.answer, concerns=[issue]))
                    self.assertEqual(result["severity"], expected)
                    self.assertEqual(result["concerns"], [dict(issue, severity=expected)])
                    self.assertNotIn("severity", issue)

    def test_unknown_types_unsupported_refs_missing_fields_and_overrides_are_rejected(self):
        issue = concern("unsupported_claim", "F-001@1")
        for change in (
            {"severity": "none"},
            {"concerns": [dict(issue, severity="minor")]},
            {"concerns": [dict(issue, kind="business_failure")]},
            {"concerns": [dict(issue, ref="F-002@1")]},
            {"concerns": [dict(issue, ref="F-001@2")]},
            {"concerns": [dict(issue, reason=" ")]},
            {"concerns": [dict(issue, claim="x" * 501)]},
            {"concerns": [{k: v for k, v in issue.items() if k != "remedy"}]},
            {"concerns": [issue] * 6},
        ):
            with self.subTest(change=change), self.assertRaises(Problem):
                assess(self.packet, dict(self.answer, **change))


class AdapterTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.bin = Path(directory.name)
        self.packet = {
            "input_digest": "test", "run_id": "run", "stage": "analysis", "evidence": [{"ref": "F-001@1"}]
        }
        env = patch.dict(
            os.environ,
            {"PATH": str(self.bin), "HOME": directory.name, "UNRELATED_SECRET": "hidden"},
            clear=True,
        )
        env.start()
        self.addCleanup(env.stop)

    def install(self, name, script):
        file = self.bin / name
        file.write_text(f"#!{sys.executable}\n" + script)
        file.chmod(0o700)

    def test_decision_edition_stays_local_and_cannot_be_used_as_a_source(self):
        from nexusmith.decision_briefs import project_guides

        for role, guide in project_guides().items():
            packet = dict(self.packet, guide=guide, role={"role": role})
            for name in ("codex", "claude"):
                with patch.object(Host, "structured") as send:
                    Host(name).run(packet, Event())
                prompt = send.call_args.args[0]
                self.assertNotIn(guide["id"], prompt)
                self.assertEqual(json.loads(prompt.splitlines()[-1])["guide"],
                                 {k: v for k, v in guide.items() if k != "id"})
                self.assertEqual(send.call_args.args[-1]["guide"], guide)
            note, _ = RecordingHost().run(packet, Event())
            assess(packet, note)
            for ref in (guide["id"], role + "/" + guide["id"].split("/")[1]):
                note["open_questions"] = [f"Request release {ref}."]
                with self.assertRaisesRegex(Problem, "INTERNAL_GUIDE_REFERENCE"):
                    assess(packet, note)

    def test_host_protocols_isolate_workdirs_and_use_stdin(self):
        for name in ("codex", "claude"):
            self.install(
                name,
                """import json, sys, os
from pathlib import Path
args = sys.argv[1:]
assert 'UNRELATED_SECRET' not in os.environ and 'F-001@1' not in str(args)
assert not Path('history.sqlite').exists()
lines = sys.stdin.read().splitlines()
packet = json.loads(lines[-1])
report = dict(run_id=packet['run_id'],input_digest=packet['input_digest'],finding='Reviewed',
              concerns=[],basis_refs=['F-001@1'],assumptions=[],counterevidence=[],open_questions=[])
if args[0] == 'exec':
    assert 'read-only' in args and '--ephemeral' in args and '--ignore-user-config' in args
    assert 'multi_agent' in args and 'shell_tool' in args and 'plugins' in args
    schema = json.loads(Path('schema.json').read_text())
    assert schema['properties']['basis_refs']['items']['enum'] == ['F-001@1']
    Path('answer.json').write_text(json.dumps(report))
    print(json.dumps(dict(type='turn.completed',usage={'input_tokens':7})))
else:
    assert '--safe-mode' in args and '--no-session-persistence' in args and args[args.index('--tools')+1]==''
    assert 'F-001@1' in lines[-2] and 'ART-' in lines[-2] and 'TSK-' in lines[-2]
    print(json.dumps(dict(structured_output=report,usage={'input_tokens':7})))
""",
            )
            note, tokens = Host(name).run(self.packet, Event())
            self.assertEqual(note["finding"], "Reviewed")
            self.assertEqual(tokens, {"input_tokens": 7})

    def test_claude_event_array_requires_one_successful_terminal_result(self):
        note = {
            "run_id": "run",
            "input_digest": "test",
            "finding": "Reviewed",
            "concerns": [],
            "basis_refs": ["F-001@1"],
            "assumptions": [],
            "counterevidence": [],
            "open_questions": [],
        }
        result = {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "structured_output": note,
            "usage": {"input_tokens": 2, "cache_read_input_tokens": 11, "cache_creation_input_tokens": 13},
        }
        interim = {"type": "assistant", "structured_output": dict(note, finding="Ignore this")}
        stream = [{"type": "system"}, interim, {"type": "user"}, {"type": "rate_limit_event"}, result]
        self.install("claude", f"print({json.dumps(stream)!r})")
        self.assertEqual(Host("claude").run(self.packet, Event()), (note, result["usage"]))
        for events in (
            [],
            [interim],
            [result, result],
            [result, interim],
            [dict(result, is_error=True)],
            [dict(result, subtype="error")],
            [dict(result, structured_output=dict(note, run_id="other"))],
        ):
            with self.subTest(events=events):
                self.install("claude", f"print({json.dumps(events)!r})")
                with self.assertRaisesRegex(Problem, "INVALID_SPECIALIST_RESULT"):
                    Host("claude").run(self.packet, Event())

    def test_timeout_bad_output_and_cancellation(self):
        self.install("claude", "import time\ntime.sleep(15)")
        with self.assertRaisesRegex(Problem, "HOST_TIMEOUT"):
            Host("claude", timeout=1).run(self.packet, Event())
        self.install("claude", "print('malformed private data')")
        with self.assertRaisesRegex(Problem, "INVALID_SPECIALIST_RESULT"):
            Host("claude").run(self.packet, Event())
        cancelled = Event()
        cancelled.set()
        with self.assertRaisesRegex(Problem, "INTERRUPTED"):
            Host("claude").run(self.packet, cancelled)

    def test_cli_from_deferred_build_to_handover_and_resume(self):
        self.install(
            "codex",
            """import json, sys
from pathlib import Path
p = json.loads(sys.stdin.read().splitlines()[-1])
report = dict(run_id=p['run_id'], input_digest=p['input_digest'], finding=p['role']['name'],
              concerns=[], basis_refs=[p['evidence'][0]['ref']], assumptions=[],
              counterevidence=[], open_questions=[])
Path('answer.json').write_text(json.dumps(report))
""",
        )
        case = str(self.bin / "project")

        def run(code, *args):
            with redirect_stdout(StringIO()) as stream:
                actual = main(list(args))
            reply = json.loads(stream.getvalue())
            self.assertEqual(actual, code, reply)
            return reply["result"]

        run(
            0,
            "run",
            str(ROOT / "examples/maintenance.json"),
            "--customer",
            "example",
            "--project",
            "test",
            "--out",
            case,
            "--mode",
            "Auto",
            "--defer-build",
            "--budget",
            "50",
        )
        self.assertIsNone(Workspace(case).read()["bundle"])
        options = ["parallel", case, "--host", "codex", "--jobs", "2", "--units-per-run", "1"]
        first = run(10, *options, "--max-runs", "2")
        self.assertEqual(first["started"], 2)
        completed = run(12, *options)
        self.assertEqual(completed["next"], "handover")
        self.assertEqual(completed["review"]["level"], "L2")
        self.assertEqual(completed["remaining"], 50 - len(completed["specialists"]))
        self.assertEqual(run(12, *options)["started"], 0)
