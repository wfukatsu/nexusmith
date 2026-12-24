"""Only generalized, reviewed entries are available through the shared catalog."""
from dataclasses import dataclass
import re
from threading import RLock
from time import time


@dataclass(frozen=True)
class Candidate:
    kind: str
    procedure: str
    scope: str
    expires: int
    exclusions: tuple[str, ...] = ()


@dataclass(frozen=True)
class Entry:
    ref: str
    kind: str
    procedure: str
    scope: str
    owner: str
    approver: str
    test_ref: str
    expires: int


@dataclass(frozen=True)
class Review:
    owner: str
    permitted: bool
    sanitized: bool
    test_ref: str
    passed: bool


@dataclass(frozen=True)
class Use:
    target: str
    ref: str
    catalog: object

    def blockers(self, revision):
        return () if self.catalog.active(self.ref) else (f"knowledge inactive: {self.ref}",)


class Library:
    """In-memory trust boundary. The host isolates the review queue from search."""
    def __init__(self, projects, reviewers, *, clock=time):
        self._clock = clock
        self._principals = tuple(projects)
        self._reviewers = tuple(reviewers)
        self._queue = {}
        self._reviews = {}
        self._published = {}
        self._entries = {}
        self._retired = set()
        self._uses = {}
        self._lock = RLock()

    def _project(self, actor, scope=None):
        for session, project, allowed in self._principals:
            if session is actor and (scope is None or scope in allowed):
                return project
        raise PermissionError("unavailable project or scope")

    def _authorize(self, actor, role):
        if not (actor.proof and actor.role == role and any(actor is p for p in self._reviewers)):
            raise PermissionError(role)

    def propose(self, actor, candidate):
        project = self._project(actor, candidate.scope)
        if candidate.kind not in ("success", "failure") or not candidate.procedure.strip():
            raise ValueError("generalized procedure required")
        token = object()
        with self._lock:
            self._queue[token] = (project, actor.name, candidate)
        return token

    def review(self, actor, token, *, permitted, sanitized, test_ref, passed):
        self._authorize(actor, "steward")
        with self._lock:
            _, author, _ = self._queue[token]
            if token in self._reviews or author == actor.name:
                raise PermissionError("independent review of a fresh candidate required")
            self._reviews[token] = Review(actor.name, permitted, sanitized, test_ref, passed)

    def publish(self, actor, token, key):
        self._authorize(actor, "approve")
        with self._lock:
            _, author, candidate = self._queue[token]
            review = self._reviews.get(token)
            if (not review or not re.fullmatch(r"KNW-[0-9]{3,}", key) or candidate.exclusions
                    or actor.name in (author, review.owner) or token in self._published
                    or self._clock() >= candidate.expires or not review.test_ref
                    or not all(v is True for v in (review.permitted, review.sanitized, review.passed))):
                raise PermissionError("knowledge not cleared for reuse")
            version = 1 + sum(ref.startswith(key + "@") for ref in self._entries)
            entry = Entry(f"{key}@{version}", candidate.kind, candidate.procedure, candidate.scope,
                          review.owner, actor.name, review.test_ref, candidate.expires)
            self._entries[entry.ref] = entry
            self._published[token] = entry.ref
            return entry

    def active(self, ref):
        with self._lock:
            return (ref in self._entries and ref not in self._retired
                    and self._clock() < self._entries[ref].expires)

    def search(self, actor, scope):
        self._project(actor, scope)
        with self._lock:
            return tuple(e for e in self._entries.values() if e.scope == scope and self.active(e.ref))

    def use(self, actor, ref, target):
        with self._lock:
            if not self.active(ref):
                raise PermissionError("knowledge unavailable")
            project = self._project(actor, self._entries[ref].scope)
            self._uses.setdefault(project, set()).add((ref, target))
            return Use(target, ref, self)

    def retire(self, actor, ref):
        self._authorize(actor, "steward")
        with self._lock:
            if self._entries[ref].owner != actor.name:
                raise PermissionError("not the knowledge owner")
            self._retired.add(ref)

    def impacts(self, actor):
        project = self._project(actor)
        with self._lock:
            return tuple(sorted((ref, key) for ref, key in self._uses.get(project, ())
                                if not self.active(ref)))
