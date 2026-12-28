"""Bounded specialist execution with short, serialized workspace commits."""

import fcntl
import os
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import contextmanager
from datetime import UTC, datetime
from threading import Event, Lock
from uuid import uuid4

from .brief import (
    Problem,
    digest,
    proposal_team,
    require,
    require_current_selection,
    translate_failures,
)
from .changes import result, source_holds
from .organization import access
from .service import (
    Service,
    blockers,
    failure,
    gate,
    register_note,
    request,
    require_verified_draft,
    status,
    validator,
)
from .specialists import STAGES, assess, inputs, stage


@contextmanager
def coordinator(workspace):
    """Prevent two coordinators from launching the same billable work.

    SQLite remains available to status, approvals and corrections during inference.
    The kernel releases this lock on exit, including after a crash.
    """
    workspace.read()  # Check ownership and the private directory before opening the lock.
    fd = os.open(workspace.root / ".parallel.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Problem("COORDINATOR_ACTIVE", status="conflict") from None
        yield
    finally:
        os.close(fd)


def snapshot(s):
    return digest(
        {
            k: s.get(k)
            for k in (
                "project_uid",
                "workflow_id",
                "content_rev",
                "policy_ref",
                "model_policy",
                "model_policy_path",
                "mode",
                "brief",
                "versions",
                "sources",
                "imports",
                "tasks",
                "selection",
                "dissent",
                "goal",
                "stages",
                "outputs",
                "audience",
                "missing",
                "plan_id",
            )
        }
    )


def authorize(workspace, s, phase):
    require(not s.get("missing"), "MISSING_CAPABILITY")
    require(not source_holds(workspace, s), "SOURCE_UNVERIFIED")
    if s["mode"] != "Auto":
        gate(s, "question")
    if s["mode"] == "Strict":
        gate(s, "plan")
    if phase in ("production", "verification"):
        from .dissent import require_settled

        require_settled(s)
        if s["mode"] != "Auto":
            gate(s, "recommendation")
        if s["mode"] == "Strict":
            gate(s, "production")
    if phase == "verification":
        if s["mode"] == "Strict":
            gate(s, "review")
        require_verified_draft(workspace, s)


def proposal_plan(s):
    return request(
        s,
        "plan.build",
        goal=s["question"],
        stage_names=list(STAGES),
        capability_requirements=s["brief"]["topics"],
        outputs=s["outputs"],
        constraints={},
    )


def planned_work(s):
    if s["tasks"]:
        roles = {ref: ticket["role"] for ref, ticket in s["tasks"].items()}
        selection = s.get("selection")
    else:
        startup = s.get("startup") or {}
        outputs = s.get("outputs") or startup.get("required_outputs", [])
        assignments, selection = proposal_team(
            s["brief"], outputs, mode=s["mode"], audience=s.get("audience") or startup.get("audience")
        )
        roles = {role: role for role in assignments}
    stages = {
        phase: [role for ref, role in roles.items() if stage(role) == phase and ref not in s["submissions"]]
        for phase in STAGES
    }
    return stages, selection


def analysis_route(state, stages, selection):
    """Explain the analysis assignment, including completed and reserved work."""
    from .staffing import decision_factors

    spec = state["brief"]
    policy = selection or {}
    advisers = set(stages["analysis"]) | set(policy.get("required_followup", []))
    advisers.update(t["role"] for t in state["tasks"].values() if stage(t["role"]) == "analysis")
    audience = state.get("audience") or (state.get("startup") or {}).get("audience")
    reasons = decision_factors(spec, state["mode"], audience)
    nodes = spec["nodes"]
    criteria = [n for key, n in nodes.items() if key.startswith("CR-")]
    if (
        len(nodes) != 3 or len(criteria) != 1 or len(set(criteria[0]["inputs"])) != 2
        or not all(k.startswith("F-") for k in criteria[0]["inputs"])
    ):
        reasons.append("extended_evidence")
    if policy.get("signals") or state.get("missing") or spec.get("checks"):
        reasons.append("additional_requirements")
    return {
        "route": "specialists" if advisers else "review_scope" if reasons else "lead_only",
        "advisers": sorted(advisers),
        "reasons": reasons,
    }


def schedule(s):
    return planned_work(s)[0]


class Coordinator:
    """One invocation advances the project until a gate or failure needs attention."""

    def __init__(self, workspace, host, *, jobs=3, max_runs=24, retry_failed=False, units=0):
        require(1 <= jobs <= 4 and 1 <= max_runs <= 83 and 0 <= units <= 10**9)
        self.ws = workspace
        self.api = Service(workspace)
        self.host = host
        self.jobs = jobs
        self.max_runs = max_runs
        self.retry_failed = retry_failed
        self.units = units
        self.cancelled = Event()
        self.counter_lock = Lock()
        self.started = 0
        self.checked = False
        self.base = None
        self.grant_digest = None

    def check_grant(self, state):
        require(digest(access(state)) == self.grant_digest, "GRANT_CHANGED", status="denied")

    def current(self):
        s = self.ws.read()
        require(self.base is None or snapshot(s) == self.base, "STALE_REVISION", status="conflict")
        return s

    def advance(self, req):
        reply = self.api.invoke(req)
        if reply["status"] != "ok":
            issue = reply["issues"][0]
            raise Problem(
                issue["code"], issue.get("path", ""), reply["status"], issue.get("affected_refs", ())
            )
        return reply["result"]

    def execute(self, dry_run=False):
        state = self.ws.read()
        require(state.get("brief"), "BRIEF_REQUIRED")
        if dry_run:
            stages, selection = planned_work(state)
            pending = sum(map(len, stages.values()))
            possible = len((selection or {}).get("deferred", []))
            followup = []
            if (selection or {}).get("activated") or not stages["analysis"]:
                possible = 0
            else:
                followup = (selection or {}).get("required_followup", [])
                pending += len(followup)
                possible -= len(followup)
            return {
                "status": "ok",
                "result": {
                    "stages": stages,
                    "analysis_route": analysis_route(state, stages, selection),
                    "selection": selection,
                    **({"required_followup": followup} if followup else {}),
                    "pending_runs": pending,
                    "conditional_runs": possible,
                    "maximum_units": (pending + possible) * self.units,
                    "required_units": pending * self.units,
                    "host": self.host.name,
                    "jobs": self.jobs,
                    "max_runs": self.max_runs,
                    "units_per_run": self.units,
                    "missing": state.get("missing", []),
                    "started": 0,
                },
                "issues": [],
            }
        with coordinator(self.ws):
            self.base = None
            self.started = 0
            self.checked = False
            self.cancelled.clear()
            start = self.ws.read()
            self.grant_digest = digest(access(start))
            error = None
            try:
                self._advance(start)
            except Problem as exc:
                error = exc
            except KeyboardInterrupt:
                error = Problem("INTERRUPTED", status="partial")
            s = self.ws.read()
            # A concurrent change may have replaced this workflow. Never report its
            # findings as the result of the coordinator that just stopped.
            if self.base and snapshot(s) != self.base:
                return failure(Problem("STALE_REVISION", status="conflict"))
            notes = {n["role"]: n for _, n in sorted(s["submissions"].items())}
            progress, _ = status(self.ws, s)
            self.check_grant(s)
            issues = failure(error)["issues"] if error else []
            next_step = "package.prepare"
            if error:
                next_step = error.path if error.status == "needs_approval" else "project.status"
                if error.status == "partial":
                    issues[0]["retry"] = "after_input" if error.code == "RUN_LIMIT" else "after_reconcile"
                if error.code == "RUN_LIMIT":
                    next_step = "parallel"
            return {
                "status": error.status if error else "ok",
                "content_rev": s["content_rev"],
                "workflow_rev": s["workflow_rev"],
                "issues": issues,
                "result": {
                    "workflow_id": s.get("workflow_id"),
                    "started": self.started,
                    "remaining": s.get("balance"),
                    "selection": s.get("selection"),
                    "pending": schedule(s),
                    "executions": s.get("executions", {}),
                    "specialists": notes,
                    "verdict": progress["verdict"],
                    "blocking_issues": progress["blocking_issues"],
                    "blocked": [s["tasks"][k]["role"] for k in blockers(s)],
                    "directory": (s.get("bundle") or {}).get("directory"),
                    "review": s.get("review"),
                    "next": next_step,
                },
            }

    def _advance(self, s):
        if not s.get("workflow_id"):
            require(s.get("startup"), "WORKFLOW_REQUIRED")
            self.advance(request(s, "workflow.start", **s["startup"]))
            s = self.ws.read()
        if not s["tasks"]:
            self.advance(proposal_plan(s))
            s = self.ws.read()
        self.base = snapshot(s)
        report = result(s)
        require_current_selection(report)
        require(report["verdict"] != "unknown", "UNKNOWN_VALUE")
        require(not report["findings"], "CONTRADICTORY_CLAIM")
        for phase in STAGES:
            s = self.current()
            # The lead and critic must still see material dissent. Only the
            # production and verification stages require a clear decision.
            if phase in ("production", "verification"):
                require(not blockers(s), "REBUTTAL_REQUIRED")
            if phase == "verification" and (
                not s.get("bundle") or s["bundle"]["rev"] != s["content_rev"]
            ):
                self.advance(
                    request(
                        s,
                        "artifact.create",
                        production_spec={},
                        new_destination="draft",
                        approval_refs=[],
                    )
                )
                s = self.current()
            authorize(self.ws, s, phase)
            pending = [
                key
                for key, ticket in s["tasks"].items()
                if stage(ticket["role"]) == phase and key not in s["submissions"]
            ]
            if pending:
                self._batch(s, phase, pending, report)
                if phase == "analysis" and (s.get("selection") or {}).get("deferred"):
                    from .staffing import pending_analysis

                    updated = self.current()
                    extra = pending_analysis(updated)
                    if extra:
                        authorize(self.ws, updated, phase)
                        self._batch(updated, phase, extra, report)
        s = self.current()
        require(not blockers(s), "REBUTTAL_REQUIRED")
        require(s["tasks"].keys() == s["submissions"].keys(), "SPECIALIST_REQUIRED")
        review = s.get("review")
        from .assurance import current

        if not current(s):
            review = self.advance(
                request(
                    s,
                    "review.run",
                    target_refs=list(s["bundle"]["refs"].values()),
                    checks=["all"],
                    min_independence=s.get("required_independence", "L2"),
                )
            )
        require(not review["issues"], "REVIEW_REQUIRED")
        gate(self.current(), "handover")

    def _batch(self, s, phase, pending, report):
        attempts = s.get("executions", {})
        if not self.retry_failed:
            prior = [k for k in pending if k in attempts]
            require(not prior, "RETRY_CONFIRMATION_REQUIRED", prior[0] if prior else "")
        capacity = self.max_runs - self.started
        if self.units:
            capacity = min(capacity, s["balance"] // self.units)
        if capacity and not self.checked:
            self.host.check()
            self.checked = True
        files = None
        if phase == "verification":
            files = self.ws.files(s["bundle"])
            require(
                {k: digest(v) for k, v in files.items()} == s["bundle"]["hashes"],
                "STALE_ARTIFACT",
                status="conflict",
            )
        with ThreadPoolExecutor(max_workers=self.jobs, thread_name_prefix="specialist") as pool:
            active = set()
            errors = []
            try:
                while True:
                    while not errors and capacity and pending and len(active) < self.jobs:
                        packet = inputs(s, pending.pop(0), report, files)
                        active.add(pool.submit(self._work, s, packet))
                        capacity -= 1
                    if not active:
                        break
                    done, active = wait(active, return_when=FIRST_COMPLETED)
                    # Preserve successful siblings, but stop launching new sessions on failure.
                    errors.extend(error for f in done if (error := f.result()) is not None)
                    if phase in ("production", "verification") and blockers(self.current()):
                        errors.append(Problem("REBUTTAL_REQUIRED"))
                if errors:
                    raise errors[0]
                if pending:
                    require(self.started < self.max_runs, "RUN_LIMIT", pending[0], "partial")
                    raise Problem("BUDGET_EXCEEDED", pending[0])
            except BaseException:
                self.cancelled.set()
                raise

    def _work(self, base, packet):
        key = packet["task_ref"]
        phase = packet["stage"]
        run_id = str(uuid4())
        packet.update(run_id=run_id, input_digest=digest(packet))
        refs = [row["ref"] for row in packet["evidence"]]

        def commit(operation):
            req = request(
                base, "task.run", task_ref=key, input_refs=refs, budget_request={"amount": self.units}
            )
            require(validator("task.run").is_valid(req))
            return self.ws.transact(req, operation)

        def check(s):
            from .protection import model_access

            model_access(s, self.host, s["tasks"][key]["role"])
            require(
                snapshot(s) == self.base and key not in s["submissions"], "STALE_REVISION", key, "conflict"
            )
            authorize(self.ws, s, phase)
            if phase == "verification":
                require(s["bundle"] == base["bundle"], "STALE_ARTIFACT", key, "conflict")
            self.check_grant(s)

        def begin(s, req):
            check(s)
            require(s["balance"] >= self.units, "BUDGET_EXCEEDED", key)
            prior = s.setdefault("executions", {}).get(key)
            require(not prior or self.retry_failed, "RETRY_CONFIRMATION_REQUIRED", key)
            s["balance"] -= self.units
            s["executions"][key] = {
                "status": "running",
                "host": self.host.name,
                "model": self.host.model,
                "run_id": run_id,
                "input_digest": packet["input_digest"],
                "attempt": (prior or {}).get("attempt", 0) + 1,
                "stage": phase,
                "role": packet["role"]["role"],
                "units": self.units,
                "started_at": datetime.now(UTC).isoformat(),
            }
            return {"run_id": run_id}, False

        expanded = None

        def finish(s, req):
            nonlocal expanded
            attempt = s.get("executions", {}).get(key)
            require(
                attempt and attempt["run_id"] == run_id and attempt["status"] == "running",
                "STALE_RUN",
                key,
                "conflict",
            )
            attempt["finished_at"] = datetime.now(UTC).isoformat()
            if error:
                attempt.update(status="failed", code=error.code)
                return {"run_id": run_id, "code": error.code}, False
            try:
                check(s)
            except Problem as err:
                attempt.update(status="stale", code=err.code)
                return {"run_id": run_id, "code": err.code}, False
            attempt.update(status="accepted", tokens=tokens)
            note = dict(
                answer,
                project_uid=s["project_uid"],
                task_ref=key,
                content_rev=s["content_rev"],
                usage=self.units,
            )
            count = len(s["tasks"])
            reply = register_note(s, key, note)
            if len(s["tasks"]) != count:
                # Only the last initial analyst can extend this exact plan.
                expanded = snapshot(s)
            return reply

        try:
            commit(begin)
            with self.counter_lock:
                self.started += 1
            error = None
            try:
                with translate_failures("HOST_FAILED"):
                    # A resource or model grant may have been revoked while a session was queued.
                    check(self.ws.read())
                    answer, tokens = self.host.run(packet, self.cancelled)
                    answer = assess(packet, answer)
            except Problem as exc:
                # Never persist provider stderr, raw output or exception text.
                error = Problem(exc.code, key, "partial")
            saved = commit(finish)
            if expanded and saved["committed"]:
                self.base = expanded
            if not saved["committed"] and not error:
                return Problem(saved["result"]["code"], key, "conflict")
            return error
        except Problem as err:
            return err
