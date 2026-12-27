"""Only generalized, reviewed entries are available through the shared catalog."""

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from time import time


def normalized(value):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", value).casefold())


def independent(*names):
    identities = {normalized(name) for name in names if isinstance(name, str)}
    return "" not in identities and len(identities) == len(names)


def configure(commands):
    p = commands.add_parser("knowledge-screen", help="Flag possible identifiers before independent review")
    p.add_argument("candidate", type=Path)
    review = p.add_mutually_exclusive_group()
    review.add_argument("--review-pack", type=Path, help="Write an isolated review copy only after screening")
    review.add_argument("--review", type=Path, help="Check a completed independent review without publishing it")
    p.add_argument("--owner", help="Candidate owner's identifier for the independence check")
    approval = p.add_mutually_exclusive_group()
    approval.add_argument("--approval-pack", type=Path, help="Prepare a blank decision for a separate approver")
    approval.add_argument("--approval", type=Path, help="Check a decision without granting access")
    p.add_argument("--project", type=Path, help="Match the decision to a project's live signed grant")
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
    require(bool(args.review) == (args.owner is not None), "REVIEW_OWNER_REQUIRED")
    require(args.review or not (args.approval_pack or args.approval), "KNOWLEDGE_REVIEW_REQUIRED")
    require(not args.project or args.approval, "KNOWLEDGE_APPROVAL_REQUIRED")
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

    text = data["procedure"]
    folded = normalized(text)
    identifiers = [normalized(item) for item in data["identifiers"]]
    groups = [[normalized(item) for item in group] for group in data["combinations"]]
    require(
        all(identifiers) and all(all(group) and len(set(group)) >= 2 for group in groups),
        "INVALID_SCREENING_INPUT",
    )
    flags = []
    if any(identifier in folded for identifier in identifiers):
        flags.append("known_identifier")
    compact = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))
    if any(unicodedata.category(ch).startswith("N") for ch in text) or re.search(
        r"\d|@|https?://|www\.", compact, re.IGNORECASE
    ):
        flags.append("number_or_address")
    if any(all(value in folded for value in group) for group in groups):
        flags.append("identifying_combination")
    checks = ("names_checked", "numbers_checked", "identifiers_checked", "combinations_checked")
    if args.review_pack and not flags:
        args.review_pack.mkdir(mode=0o700, exist_ok=False)
        # Keep the candidate detached from the private identifiers and exclusion combinations.
        record = dict(
            procedure=text,
            procedure_digest=digest(text),
            reviewer=None,
            findings=None,
            **dict.fromkeys(checks),
        )
        with (args.review_pack / "review.json").open("xb") as stream:
            stream.write(encoded(record))
    result = {
        "procedure_digest": digest(text),
        "flags": flags,
        "approved": False,
        "next": "redact" if flags else "independent_review",
    }
    if args.review:
        record = decode(read_local(args.review.parent, args.review.name, 500_000))
        require(
            isinstance(record, dict)
            and record.keys() == {"procedure", "procedure_digest", "reviewer", "findings", *checks}
            and record["procedure"] == text
            and record["procedure_digest"] == digest(text),
            "STALE_KNOWLEDGE_REVIEW",
        )
        require(
            phrase(args.owner) and phrase(record["reviewer"])
            and all(type(record[k]) is bool for k in checks)
            and isinstance(record["findings"], list)
            and all(phrase(item, 500) for item in record["findings"]),
            "INCOMPLETE_KNOWLEDGE_REVIEW",
        )
        require(independent(args.owner, record["reviewer"]), "SELF_REVIEW_DENIED", status="denied")
        unresolved = [key for key in checks if not record[key]]
        result.update(
            review_digest=digest(record),
            failed_checks=unresolved,
            open_findings=len(record["findings"]),
            next="redact" if flags or unresolved or record["findings"] else "approval_required",
        )
        if args.approval_pack or args.approval:
            require(result["next"] == "approval_required", "KNOWLEDGE_REVIEW_REQUIRED")
            binding = {
                "procedure": text, "review_digest": result["review_digest"],
                "owner_digest": digest(normalized(args.owner)),
            }
            fields = ("approver", "decision", "ref", "scope", "expires")
            if args.approval_pack:
                args.approval_pack.mkdir(mode=0o700, exist_ok=False)
                with (args.approval_pack / "approval.json").open("xb") as stream:
                    stream.write(encoded({**binding, **dict.fromkeys(fields)}))
            else:
                row = decode(read_local(args.approval.parent, args.approval.name, 500_000))
                require(
                    isinstance(row, dict) and row.keys() == binding.keys() | set(fields)
                    and all(row[k] == v for k, v in binding.items()),
                    "STALE_KNOWLEDGE_APPROVAL",
                )
                require(phrase(row["approver"]) and row["decision"] in ("approve", "reject"),
                        "INCOMPLETE_KNOWLEDGE_APPROVAL")
                require(independent(args.owner, record["reviewer"], row["approver"]),
                        "SELF_APPROVAL_DENIED", status="denied")
                if row["decision"] == "approve":
                    require(
                        phrase(row["ref"]) and re.fullmatch(r"[\w.-]+@[1-9]\d*", row["ref"])
                        and phrase(row["scope"]) and type(row["expires"]) is int and row["expires"] > time(),
                        "INVALID_KNOWLEDGE_SCOPE",
                    )
                    result.update(next="signed_grant_required", approval_digest=digest(row))
                    if args.project:
                        from .organization import access, approved_knowledge
                        from .workspace import Workspace

                        grant = access(Workspace(args.project).read(), "edit")
                        require(grant is not None, "GRANT_DENIED", status="denied")
                        entry = approved_knowledge(grant).get(row["ref"])
                        expected = {k: row[k] for k in ("ref", "scope", "procedure", "expires")}
                        expected.update(approval_digest=result["approval_digest"])
                        require(
                            entry and all(entry.get(key) == value for key, value in expected.items()) and any(
                                item["ref"] == row["ref"]
                                and item["owner"] == args.owner
                                and item["reviewer"] == record["reviewer"]
                                and item["approver"] == row["approver"]
                                for item in grant["knowledge"]
                            ),
                            "KNOWLEDGE_GRANT_MISMATCH",
                            status="denied",
                        )
                        result.update(approved=True, next="project_grant_verified")
                else:
                    result.update(next="rejected")
    return result


def impact(args):
    from .brief import digest, require
    from .organization import invalid_knowledge
    from .workspace import Workspace

    require(re.fullmatch(r"[\w.-]+@[1-9]\d*", args.ref), "INVALID_KNOWLEDGE")
    uses = {}
    versions = set()
    seen = set()
    for path in args.workspaces:
        state = Workspace(path).read()
        require(state["project_uid"] not in seen, "DUPLICATE_PROJECT")
        seen.add(state["project_uid"])
        if args.ref in state.get("knowledge", {}):
            entry = state["knowledge"][args.ref]
            issuer = state["authority"]
            versions.add(digest([
                issuer["issuer"], issuer["public_key"], entry["procedure"], entry.get("approval_digest"),
                entry.get("review_binding"), entry["scope"], entry["expires"],
            ]))
            uses[state["project_uid"]] = {
                "revision": state["content_rev"],
                "held": args.ref in invalid_knowledge(state),
                "files": sorted((state.get("bundle") or {}).get("hashes", {})),
                "decisions": [entry["ref"] for entry in state.get("decisions", [])],
                "package_recorded": bool(state.get("package")),
            }
    conflict = len(versions) > 1
    held = sorted(uid for uid, use in uses.items() if conflict or use["held"])
    result = {
        "ref": args.ref,
        "checked": len(seen),
        "uses": uses,
        "conflicting_versions": conflict,
        "reassess": held,
        "all_active_and_accounted_for": False,
    }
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
        result["inventory"] = {
            "matched": expected == uses.keys(),
            "unchecked": sorted(expected - seen),
            "no_longer_used": sorted((expected & seen) - uses.keys()),
            "unregistered": sorted(uses.keys() - expected),
        }
        result["all_active_and_accounted_for"] = bool(uses) and result["inventory"]["matched"] and not held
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
            if token in self._reviews or not independent(author, actor.name):
                raise PermissionError("independent review of a fresh candidate required")
            self._reviews[token] = Review(actor.name, permitted, sanitized, test_ref, passed)

    def publish(self, actor, token, key):
        self._authorize(actor, "approve")
        with self._lock:
            _, author, candidate = self._queue[token]
            review = self._reviews.get(token)
            if (not review or not re.fullmatch(r"KNW-[0-9]{3,}", key) or candidate.exclusions
                    or not independent(author, review.owner, actor.name) or token in self._published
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
