"""Versioned original documents, verified excerpts and human legal responses."""
import re
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class SourceKey:
    project_uid: str
    provider: str
    account_ref: str
    resource_id: str

    def __post_init__(self):
        if not all(isinstance(v, str) and v.strip() for v in vars(self).values()):
            raise ValueError("incomplete document identity")


@dataclass(frozen=True)
class Version:
    key: SourceKey
    source_version: str

    def __post_init__(self):
        if not isinstance(self.key, SourceKey) or not self.source_version.strip():
            raise ValueError("missing source version")


@dataclass(frozen=True)
class Quote:
    value: int
    meaning: str
    period: str


class SourceBook:
    """Only opaque IDs enter the registry. Credentials stay with the adapter."""
    def __init__(self, project_uid):
        self.project_uid = project_uid
        self._refs = {}
        self._ids = {}
        self._cache = {}
        self._audit = []

    @property
    def audit(self):
        return tuple(self._audit)

    def register(self, ref, version, quotes):
        key = version.key
        local_id = ref.split("@")[0]
        if (not re.fullmatch(r"SRC-\d{3,}@[1-9]\d*", ref) or key.project_uid != self.project_uid
                or ref in self._refs or version in self._cache
                or self._ids.get(key, local_id) != local_id
                or any(r.split("@")[0] == local_id and v.key != key for r, v in self._refs.items())):
            raise ValueError("ambiguous source identity")
        self._refs[ref] = version
        self._ids[key] = local_id
        self._cache[version] = dict(quotes)
        self._audit.append(("register", ref, version))

    def version(self, ref):
        if ref not in self._refs:
            raise ValueError("unregistered source")
        return self._refs[ref]

    def quote(self, ref, fact):
        return self._cache[self.version(ref)].get(fact)

    def compare(self, ref, records):
        version = self.version(ref)
        comparisons = []
        for row in records:
            if row.kind != "F" or self.version(row.source).key != version.key:
                continue
            before, after = self.quote(row.source, row.key), self.quote(ref, row.key)
            state = "unavailable" if after is None else (
                "unchanged" if before == after else "change_detected")
            comparisons.append((row.ref, state, after.value if after else None))
        self._audit.append(("refresh", ref, version))
        return sorted(comparisons)


@dataclass(frozen=True)
class Request:
    ref: str
    contract: Version
    clauses: tuple[str, ...]
    jurisdiction: str
    as_of: str
    question: str
    interpretations: str
    target: str
    required: bool = True
    trigger: str = "contract revision or change of applicability"

    def __post_init__(self):
        date.fromisoformat(self.as_of)
        if not all((self.ref, self.clauses, self.jurisdiction, self.question,
                    self.interpretations, self.target, self.trigger)):
            raise ValueError("missing legal context")


@dataclass(frozen=True)
class Answer:
    request: Request
    respondent: str
    answered_at: str
    conclusion: str
    conditions: tuple[str, ...]
    permitted: bool


class LegalReview:
    def __init__(self, request, authorized_counsel):
        self.target = request.target
        self._requests = [request]
        self._counsel = tuple(authorized_counsel)
        self._answers = []
        self._proofs = {}
        self._pending_version = None

    @property
    def answers(self):
        return tuple(self._answers)

    @property
    def current(self):
        return self._requests[-1]

    def affected(self, version, changed_clauses=None):
        return (version.key == self.current.contract.key and version != self.current.contract
                and (changed_clauses is None or not set(self.current.clauses).isdisjoint(changed_clauses)))

    def observe(self, version, changed_clauses=None):
        """Suspend the old answer before the new question is prepared."""
        if self.affected(version, changed_clauses):
            self._pending_version = version
            return self.current.ref
        return None

    def revise(self, request):
        if (request.target != self.target or request.contract.key != self.current.contract.key
                or (self._pending_version and request.contract != self._pending_version)
                or any(q.ref == request.ref for q in self._requests)):
            raise ValueError("unrelated or reused request")
        self._requests.append(request)
        self._pending_version = None

    def _check(self, actor, version):
        if (actor.role != "counsel" or not actor.proof
                or not any(actor is person for person in self._counsel)):
            raise PermissionError("formal answer requires human counsel")
        if self._pending_version or version != self.current.contract:
            raise ValueError("stale contract")

    def answer(self, actor, version, answered_at, conclusion, conditions=(), *, permitted):
        self._check(actor, version)
        if (type(permitted) is not bool or not conclusion.strip()
                or date.fromisoformat(answered_at) < date.fromisoformat(self.current.as_of)):
            raise ValueError("missing or outdated answer")
        self._answers.append(Answer(self.current, actor.name, answered_at, conclusion,
                                    tuple(conditions), permitted))

    def confirm(self, actor, version, condition, evidence):
        self._check(actor, version)
        if (not evidence or not self._answers or self._answers[-1].request != self.current
                or condition not in self._answers[-1].conditions):
            raise ValueError("inapplicable condition")
        self._proofs[len(self._answers), condition] = (actor.name, evidence)

    def blockers(self, revision):
        if self._pending_version:
            return (f"{self.current.ref}: revised contract",)
        if self._answers and self._answers[-1].request == self.current and not self._answers[-1].permitted:
            return (f"{self.current.ref}: not permitted",)
        if not self.current.required:
            return ()
        if not self._answers or self._answers[-1].request != self.current:
            return (f"{self.current.ref}: counsel response required",)
        return tuple(f"{self.current.ref}: pending {c}" for c in self._answers[-1].conditions
                     if (len(self._answers), c) not in self._proofs)
