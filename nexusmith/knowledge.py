"""Only generalized, reviewed entries are available through the shared catalog."""

from dataclasses import dataclass
import re
from threading import RLock
from time import time
from pathlib import Path
import unicodedata


def configure(commands):
    p = commands.add_parser("knowledge-screen", help="Flag possible identifiers before independent review")
    p.add_argument("candidate", type=Path)
    p.add_argument("--review-pack", type=Path, help="Write an isolated review copy only after screening")
    p.set_defaults(handler=screen)
    p = commands.add_parser(
        "knowledge-impact", help="Check a reviewed version across authorized workspaces"
    )
    p.add_argument("ref")
    p.add_argument("workspaces", type=Path, nargs="+")
    p.add_argument("--registry", type=Path, help="Compare authorized uses with a trusted project UID list")
    p.set_defaults(handler=impact)


def screen(args):
    from .brief import decode, digest, encoded, phrase, require
    from .workspace import read_local

    data = decode(read_local(args.candidate.parent, args.candidate.name, 500_000))
    require(
        set(data) == {"procedure", "identifiers", "combinations"}
        and phrase(data["procedure"], 500)
        and isinstance(data["identifiers"], list)
        and data["identifiers"]
        and all(phrase(s) for s in data["identifiers"])
        and isinstance(data["combinations"], list)
        and all(
            isinstance(group, list) and len(group) >= 2 and all(phrase(v) for v in group)
            for group in data["combinations"]
        ),
        "INVALID_SCREENING_INPUT",
    )

    def normalized(value):
        return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", value).casefold())

    text = data["procedure"]
    folded = normalized(text)
    flags = []
    if any(normalized(i) in folded for i in data["identifiers"]):
        flags.append("known_identifier")
    if re.search(r"\d|@|https?://", unicodedata.normalize("NFKC", text), re.I):
        flags.append("number_or_address")
    if any(all(normalized(value) in folded for value in group) for group in data["combinations"]):
        flags.append("identifying_combination")
    if args.review_pack and not flags:
        args.review_pack.mkdir(mode=0o700, exist_ok=False)
        # Keep the candidate detached from the private identifiers and exclusion combinations.
        record = dict(
            procedure=text,
            procedure_digest=digest(text),
            reviewer=None,
            names_checked=None,
            numbers_checked=None,
            identifiers_checked=None,
            combinations_checked=None,
            findings=None,
        )
        with (args.review_pack / "review.json").open("xb") as stream:
            stream.write(encoded(record))
    return dict(
        procedure_digest=digest(text),
        flags=flags,
        approved=False,
        next="redact" if flags else "independent_review",
    )


def impact(args):
    from .brief import require
    from .organization import invalid_knowledge
    from .workspace import Workspace

    require(re.fullmatch(r"[\w.-]+@[1-9]\d*", args.ref), "INVALID_KNOWLEDGE")
    uses = {}
    seen = set()
    for path in args.workspaces:
        state = Workspace(path).read()
        require(state["project_uid"] not in seen, "DUPLICATE_PROJECT")
        seen.add(state["project_uid"])
        if args.ref in state.get("knowledge", {}):
            uses[state["project_uid"]] = dict(
                revision=state["content_rev"],
                held=args.ref in invalid_knowledge(state),
                files=sorted((state.get("bundle") or {}).get("hashes", {})),
            )
    result = dict(ref=args.ref, checked=len(seen), uses=uses)
    if args.registry:
        from .brief import decode, phrase
        from .workspace import read_local

        registry = decode(read_local(args.registry.parent, args.registry.name, 500_000))
        require(
            isinstance(registry, dict)
            and registry.get("ref") == args.ref
            and isinstance(registry.get("projects"), list)
            and all(phrase(uid) for uid in registry["projects"])
            and len(set(registry["projects"])) == len(registry["projects"]),
            "INVALID_REGISTRY",
        )
        expected = set(registry["projects"])
        result["inventory"] = dict(
            matched=expected == uses.keys(),
            unchecked=sorted(expected - seen),
            no_longer_used=sorted((expected & seen) - uses.keys()),
            unregistered=sorted(uses.keys() - expected),
        )
    return result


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
