"""One in-memory project. Actor identities are supplied by the trusted host."""
import json
import re
from dataclasses import dataclass, replace
from functools import wraps
from threading import RLock
from time import time

from .ledger import FOLLOW, REVIEW, WRITABLE, Record, affected, calculate, plan_changes


@dataclass(frozen=True)
class Actor:
    name: str
    role: str
    proof: str = ""


@dataclass(frozen=True)
class Condition:
    kind: str
    key: str
    target: str
    expires_at: float | None = None


@dataclass(frozen=True)
class Event:
    action: str
    actor: str
    target: str
    detail: str
    at: float


@dataclass(frozen=True)
class Observation:
    source: str
    state: str
    value: int | None


def serialized(method):
    @wraps(method)
    def locked(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return locked


class Project:
    """The generic patch path only handles facts and assumptions."""

    def __init__(self, records, conditions=(), *, actors, clock=time, gates=(), sources=None):
        self._lock = RLock()
        self._clock = clock
        self._sources = sources
        # Authentication belongs to the host. Only its issued session objects
        # have authority. Matching names, role strings and proof text do not.
        self._actors = tuple(actors)
        self._events = []
        self._conditions = tuple(conditions)
        self._revoked = {}
        self._observations = {}
        self._latest_sources = {}
        self._conflicted_reviewers = {}
        self._stale = {}
        self._packages = {}
        self._reviews = {}
        self._approvals = {}
        self._plans = {}
        self._consent = {}
        self._version = 1
        initial = {}
        for r in records:
            if r.key in initial or r.kind not in WRITABLE | FOLLOW | REVIEW:
                raise ValueError("duplicate or unsupported seed")
            if r.kind in WRITABLE and r.inputs:
                raise ValueError("leaf with inputs")
            if r.kind in REVIEW and not r.inputs:
                raise ValueError("missing evidence")
            if r.kind == "ART" and not r.author:
                raise ValueError("missing author")
            initial[r.key] = r
        self._records = calculate(initial)
        self._gates = tuple(gates)
        if any(g.target not in initial for g in self._gates):
            raise ValueError("unknown gate target")
        self._history = {r.ref: r for r in self._records.values()}
        if any(ref not in self._history for r in self._records.values() for ref in r.inputs):
            raise ValueError("unknown historical input")
        if any(c.target not in initial or c.kind not in ("permission", "legal", "knowledge")
               for c in self._conditions):
            raise ValueError("invalid condition")

    @property
    @serialized
    def events(self):
        return tuple(self._events)

    @serialized
    def current(self, key):
        return self._records[key]

    @serialized
    def history(self, ref):
        return self._history[ref]

    @serialized
    def values(self):
        return {k: r.value for k, r in self._records.items()}

    @serialized
    def recalculate_all(self):
        return {k: r.value for k, r in calculate(self._records).items()}

    def _require(self, actor, role):
        if (not any(actor is issued for issued in self._actors)
                or not actor.name or actor.role != role or (role != "edit" and not actor.proof)):
            raise PermissionError(role)
        if (("approver" if role == "approve" else role), actor.name) in self._revoked:
            raise PermissionError("revoked")

    def _event(self, action, actor, target, detail):
        self._events.append(Event(action, actor.name, target, detail, self._clock()))

    def _pinned(self, ref, kind=None):
        record = self._records.get(ref.split("@")[0])
        if record is None or record.ref != ref or (kind and record.kind != kind):
            raise ValueError("missing or stale reference")
        return record

    @serialized
    def decide(self, actor, key, inputs, reason):
        self._require(actor, "approve")
        if not key.startswith("DEC-") or not reason or not inputs or key + "@1" in self._history:
            raise ValueError("invalid decision")
        for ref in inputs:
            self._pinned(ref)
        decision = Record(key + "@1", tuple(inputs), author=actor.name)
        self._history[decision.ref] = decision
        self._event("decision", actor, decision.ref, reason)
        self._version += 1

    def _compile(self, editor, changes):
        sources = {key: obs.source for key, obs in self._observations.items()}
        plan = plan_changes(editor, self._version, changes, self._records, self._history, sources)
        touched = {r.key for r in plan.updates} | set(plan.removed)
        for condition in self._conditions:
            if (condition.kind == "permission" and condition.target in touched
                    and self._invalid_conditions(condition, self._clock())):
                raise PermissionError("permission lost")
        if set(plan.removed).intersection(self._observations):
            raise PermissionError("unresolved observation")
        if any(g.target in plan.removed for g in self._gates):
            raise PermissionError("active review dependency")
        for r in plan.updates:
            obs = self._observations.get(r.key)
            if obs and (obs.state in ("disputed", "unavailable") or obs.value != r.value):
                raise PermissionError("resolve source first")
        if self._sources is not None:
            versions = []
            for row in plan.updates:
                if row.kind == "F":
                    quote = self._sources.quote(row.source, row.key)
                    if quote is None or quote.value != row.value:
                        raise PermissionError("unverified quote")
                    versions.append((row.key, self._sources.version(row.source)))
            plan = replace(plan, source_versions=tuple(versions))
        return plan

    @serialized
    def preview(self, actor, changes):
        self._require(actor, "edit")
        plan = self._compile(actor.name, changes)
        self._plans[id(plan)] = plan
        return plan

    def _check_plan(self, plan):
        if self._plans.get(id(plan)) is not plan:
            raise PermissionError("unknown plan")
        if plan != self._compile(plan.editor, json.loads(plan.patch)):
            raise PermissionError("preview again")

    @serialized
    def check_preview(self, plan):
        self._check_plan(plan)

    @serialized
    def unchanged_artifacts(self, plan):
        self._check_plan(plan)
        return tuple(sorted(row.key for row in self._records.values()
                            if row.kind == "ART" and row.key not in plan.artifacts))

    @serialized
    def approve_change(self, actor, plan):
        self._require(actor, "approve")
        self._check_plan(plan)
        self._consent[id(plan)] = actor
        self._event("change approval", actor, str(plan.base), plan.patch)

    @serialized
    def apply(self, actor, plan):
        self._require(actor, "edit")
        if actor.name != plan.editor or id(plan) not in self._consent:
            raise PermissionError("unapproved")
        self._require(self._consent[id(plan)], "approve")
        self._check_plan(plan)
        for key in plan.removed:
            del self._records[key]
        for record in plan.updates:
            self._records[record.key] = record
            self._history[record.ref] = record
            self._observations.pop(record.key, None)
        for key in (*plan.review, *plan.artifacts):
            self._stale[key] = "re-evaluate after correction"
        self._version += 1
        self._plans.clear()
        self._consent.clear()
        self._event("applied", actor, str(self._version), plan.patch)
        self.refresh()

    @serialized
    def refresh_source(self, actor, source_ref):
        self._require(actor, "source")
        if self._sources is None:
            raise ValueError("source registry required")
        rows = self._sources.compare(source_ref, self._records.values())
        for ref, state, value in rows:
            self.detect(actor, ref, source_ref, state, value=value)
        return tuple(ref for ref, _, _ in rows)

    @serialized
    def detect(self, actor, fact_ref, source_ref, state, *, value=None):
        self._require(actor, "source")
        row = self._pinned(fact_ref, "F")
        if (
            self._sources is not None
            and self._sources.version(source_ref).key != self._sources.version(row.source).key
        ):
            raise ValueError("wrong original")
        if (not re.fullmatch(r"SRC-[0-9]{3,}@[1-9][0-9]*", source_ref)
                or source_ref.split("@")[0] != row.source.split("@")[0]):
            raise ValueError("different source")
        latest = self._latest_sources.get(row.key, row.source)
        if int(source_ref.split("@")[1]) < int(latest.split("@")[1]):
            raise ValueError("obsolete observation")
        if state == "unchanged":
            # A matching cell is evidence, never clearance for an open discrepancy.
            if value != row.value:
                raise ValueError("mismatched quote")
            self._latest_sources[row.key] = source_ref
            self._event("verified", actor, fact_ref, source_ref)
            if row.key in self._observations and latest != source_ref:
                self._observations[row.key] = Observation(source_ref, "pending_confirmation", value)
                self._version += 1
            return
        if state not in ("change_detected", "pending_confirmation", "disputed", "unavailable"):
            raise ValueError("invalid observation")
        self._latest_sources[row.key] = source_ref
        self._observations[row.key] = Observation(source_ref, state, value)
        self._version += 1
        self._event(state, actor, fact_ref, source_ref)
        self.refresh()

    @serialized
    def retain(self, actor, fact_ref, source_ref, reason, *, reject=False):
        self._require(actor, "approve")
        key = self._pinned(fact_ref, "F").key
        obs = self._observations.get(key)
        if not obs or not reason.strip() or obs.source != source_ref or self._latest_sources[key] != source_ref:
            raise ValueError("stale or missing observation")
        if obs.state == "unavailable":
            raise PermissionError("source unavailable")
        del self._observations[key]
        self._version += 1
        self._event("rejected" if reject else "retained", actor, fact_ref, source_ref + " " + reason)

    @serialized
    def revise(self, actor, ref, inputs):
        """A separate human review of a proposal or a newly produced artifact."""
        self._require(actor, "approve")
        old = self._pinned(ref)
        if old.kind not in REVIEW or old.key not in self._stale:
            raise ValueError("not awaiting revision")
        inputs = tuple(inputs)
        if tuple(i.split("@")[0] for i in inputs) != tuple(i.split("@")[0] for i in old.inputs):
            raise ValueError("cannot drop a dependency")
        blocked = self.refresh()
        if any(self._pinned(i).key in blocked for i in inputs):
            raise PermissionError("unresolved inputs")
        new = Record(old.next_ref, inputs, author=actor.name)
        self._records[new.key] = new
        self._history[new.ref] = new
        del self._stale[new.key]
        self._version += 1
        self._event("revised", actor, new.ref, ref)
        return new.ref

    @serialized
    def invalidate(self, actor, kind, key, reason):
        self._require(actor, "policy")
        if not reason.strip() or kind not in {
            "permission", "knowledge", "legal", "approver", "independence", "edit", "review",
            "approval",
        }:
            raise ValueError("invalid revocation")
        if kind == "independence":
            for pid, refs in self._packages.items():
                if key in refs and pid in self._reviews:
                    self._conflicted_reviewers[key, self._reviews[pid].name] = reason
        else:
            self._revoked[kind, key] = reason
        self._event("revoked", actor, key, f"{kind}: {reason}")
        return self.refresh()

    def _invalid_conditions(self, condition, now):
        reasons = []
        reason = self._revoked.get((condition.kind, condition.key))
        if reason:
            reasons.append(reason)
        if condition.expires_at is not None and now >= condition.expires_at:
            reasons.append(f"expired: {condition.key}")
        return reasons

    def _assess(self):
        impact = {}
        reviewable, approvable = set(), set()

        def mark(root, reason):
            for key in affected(self._records, [root]):
                impact.setdefault(key, set()).add(reason)

        now = self._clock()
        for gate in self._gates:
            for reason in gate.blockers(self._records[gate.target].ref):
                mark(gate.target, reason)
        for condition in self._conditions:
            for reason in self._invalid_conditions(condition, now):
                mark(condition.target, reason)
        for key, obs in self._observations.items():
            mark(key, f"{obs.state}: {obs.source}")
        for key, reason in self._stale.items():
            mark(key, reason)
        for pid, refs in self._packages.items():
            causes = set()
            for ref in refs:
                key = ref.split("@")[0]
                if self.current(key).ref != ref:
                    causes.add("superseded artifact")
                causes.update(impact.get(key, ()))
            # A source hold consumes the previous checks even if the old value
            # is later retained. Keep revoked identities for diagnostics.
            if causes:
                self._reviews.pop(pid, None)
            else:
                reviewable.add(pid)
            reviewer = self._reviews.get(pid)
            if reviewer:
                for ref in refs:
                    conflict = self._conflicted_reviewers.get((ref, reviewer.name))
                    if conflict:
                        causes.add(conflict)
            if reviewer and ("review", reviewer.name) in self._revoked:
                causes.add(self._revoked["review", reviewer.name])
            if not reviewer:
                causes.add("review required")
            if causes:
                self._approvals.pop(pid, None)
            else:
                approvable.add(pid)
            approver = self._approvals.get(pid)
            if approver and ("approver", approver.name) in self._revoked:
                causes.add(self._revoked["approver", approver.name])
            if ("approval", pid) in self._revoked:
                causes.add(self._revoked["approval", pid])
            if not approver:
                causes.add("approval required")
            if causes:
                impact[pid] = causes
        return impact, reviewable, approvable

    @serialized
    def refresh(self):
        """Run on resume, production and handover. History is never rewritten."""
        impact, _, _ = self._assess()
        return {target: tuple(sorted(reasons)) for target, reasons in impact.items()}

    @serialized
    def can_produce(self, recommendation_ref):
        key = self._pinned(recommendation_ref, "REC").key
        return key not in self.refresh()

    def reasons(self, key):
        return self.refresh().get(key, ())

    @serialized
    def prepare(self, actor, pid, refs):
        self._require(actor, "edit")
        if not pid.startswith("PKG-") or pid in self._packages or not refs:
            raise ValueError("invalid package")
        refs = tuple(refs)
        for ref in refs:
            self._pinned(ref, "ART")
        self._packages[pid] = refs
        self._event("prepared", actor, pid, ",".join(refs))

    @serialized
    def review(self, actor, pid):
        self._require(actor, "review")
        _, reviewable, _ = self._assess()
        if pid not in reviewable or any(
            self.history(ref).author == actor.name or (ref, actor.name) in self._conflicted_reviewers
            for ref in self._packages[pid]
        ):
            raise PermissionError("independent review required")
        self._reviews[pid] = actor
        self._approvals.pop(pid, None)
        self._event("reviewed", actor, pid, "independent")

    @serialized
    def approve(self, actor, pid):
        self._require(actor, "approve")
        _, _, approvable = self._assess()
        if pid not in approvable:
            raise PermissionError("not ready for approval")
        self._approvals[pid] = actor
        self._revoked.pop(("approval", pid), None)
        self._event("approved", actor, pid, "approved")

    @serialized
    def can_handover(self, pid):
        return pid in self._packages and not self.reasons(pid)
