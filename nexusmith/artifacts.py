"""Editable JSON fixture adapter and shared text confirmation for both hosts."""
import json
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path


def _unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("ambiguous element")
    return dict(pairs)


def _read(path):
    raw = path.read_bytes()
    elements = json.loads(raw, object_pairs_hook=_unique)
    if not isinstance(elements, dict) or not all(isinstance(v, str) for v in elements.values()):
        raise ValueError("expected a map of editable text elements")
    return sha256(raw).hexdigest(), elements


@dataclass(frozen=True)
class Baseline:
    digest: str
    elements: tuple
    bindings: tuple


@dataclass(frozen=True)
class Merge:
    base: Baseline
    file_digest: str
    existing: tuple
    changes: tuple
    conflicts: tuple


class Artifact:
    def __init__(self, path, base):
        self.path = path
        self._history = [base]
        self._plans = []

    @classmethod
    def create(cls, path, elements, bindings):
        if (not bindings or not bindings.keys() <= elements.keys() or not all(bindings.values())
                or not all(isinstance(v, str) for v in elements.values())):
            raise ValueError("missing element")
        data = json.dumps(elements, ensure_ascii=False, indent=2)
        with Path(path).open("x", encoding="utf-8") as stream:
            stream.write(data)
        doc = cls.attach(path, bindings)
        if dict(doc.base.elements) != elements:
            raise ValueError("initial readback failed")
        return doc

    @classmethod
    def attach(cls, path, bindings):
        digest, elements = _read(Path(path))
        if not bindings.keys() <= elements.keys() or not all(bindings.values()):
            raise ValueError("unresolved binding")
        return cls(Path(path), Baseline(digest, tuple(elements.items()), tuple(bindings.items())))

    @property
    def base(self):
        return self._history[-1]

    @property
    def revision(self):
        return len(self._history)

    @property
    def unbound(self):
        return tuple(sorted(dict(self.base.elements).keys() - dict(self.base.bindings).keys()))

    def inspect(self, changes):
        digest, existing = _read(self.path)
        original = dict(self.base.elements)
        if (not changes or not changes.keys() <= dict(self.base.bindings).keys()
                or not original.keys() <= existing.keys()):
            raise ValueError("unmapped or missing element")
        # If the candidate repeats the baseline while the user edited the
        # element, the user's text and the previous binding must be retained.
        updates = tuple((k, v, ref) for k, (v, ref) in changes.items()
                        if existing[k] == original[k] or v != original[k])
        conflicts = tuple(sorted(k for k, v, _ in updates if existing[k] not in (original[k], v)))
        return Merge(self.base, digest, tuple(existing.items()), updates, conflicts)

    def preview(self, changes):
        plan = self.inspect(changes)
        self._plans.append(plan)
        return plan

    def confirm_merge(self, plan, *, keep, accept=()):
        """Read the user's merged file. Never write into an existing file."""
        if (not any(plan is known for known in self._plans) or plan.base is not self.base
                or set(keep) & set(accept) or set(keep) | set(accept) != set(plan.conflicts)):
            raise ValueError("stale merge or invalid preservation list")
        expected = dict(plan.existing)
        bindings = dict(plan.base.bindings)
        for key, value, ref in plan.changes:
            if key not in keep:
                expected[key], bindings[key] = value, ref
        digest, actual = _read(self.path)
        if actual != expected:
            raise ValueError("incomplete merge or unexpected edits")
        self._history.append(Baseline(digest, tuple(actual.items()), tuple(bindings.items())))
        self._plans.clear()


@dataclass(frozen=True)
class Display:
    text: str
    file_digest: str
    baseline: str


def _value(value):
    if isinstance(value, bool):
        return "Pass" if value else "Fail"
    if value is None:
        return "Unset"
    return f"{int(value):,}" if value == int(value) else str(value)


class Confirmation:
    """One interaction per saved change. File edits require their own consent."""
    def __init__(self, project, plan, artifact, changes):
        self.project, self.plan, self.artifact = project, plan, artifact
        self.changes = dict(changes)
        self._active = None
        self._closed = False

    def _display(self):
        if self._closed:
            raise PermissionError("closed confirmation")
        self.project.check_preview(self.plan)
        edit = self.artifact.inspect(self.changes)
        lines = [f"Base revision  {self.plan.base}", "Approval covers the ledger only",
                 "This excludes recommendation approval, file updates, external delivery and sharing."]
        for row in self.plan.updates:
            if row.ref.endswith("@1"):
                lines.append(f"Add  {row.ref} {_value(row.value)}")
                if row.source:
                    lines.append(f"Source  {row.source}")
            else:
                old = self.project.current(row.key)
                if row.source:
                    lines.append(f"Source  {old.source} → {row.source}")
                lines.append(f"{old.ref} → {row.ref}  {_value(old.value)} → {_value(row.value)}")
        for key, version in self.plan.source_versions:
            lines.append(f"{key}  {version.key.provider} / {version.key.account_ref} / "
                         f"{version.key.resource_id} / {version.source_version}")
        lines.extend((
            "Retire  " + ", ".join(self.plan.removed),
            "Reassess  " + ", ".join(self.plan.review),
            "Proposed updates  " + ", ".join(self.plan.artifacts),
            "Conflicts with manual edits  " + (", ".join(edit.conflicts) or "None"),
            "Unchanged files  " + ", ".join(self.project.unchanged_artifacts(self.plan)),
            "Details / Approve / Return for revision / Hold",
        ))
        return Display("\n".join(lines), edit.file_digest, edit.base.digest)

    def show(self, host):
        if host not in ("claude-code", "codex"):
            raise ValueError("unknown host")
        display = self._display()
        if self._active != display:
            self._active = display
        return self._active

    def respond(self, actor, display, action):
        if not display or display is not self._active or display != self._display():
            raise PermissionError("review the current revision")
        if action == "details":
            return self.plan.patch, self.plan.source_versions
        if action == "approve":
            self.project.approve_change(actor, self.plan)
        elif action not in ("return", "hold"):
            raise ValueError("unknown action")
        self._closed = action != "hold"
        self._active = None
