"""Immutable records and deterministic, side-effect free change planning."""
from dataclasses import dataclass, replace
from fractions import Fraction
from graphlib import TopologicalSorter
import json
import operator
import re

from .sources import Version

FOLLOW = {"CALC", "E", "CR"}
REVIEW = {"REC", "ART"}
WRITABLE = {"F", "AS"}
BINARY = {
    "CALC": {"multiply": operator.mul, "divide": operator.truediv,
             "add": operator.add, "subtract": operator.sub},
    "CR": {"le": operator.le, "lt": operator.lt, "ge": operator.ge,
           "gt": operator.gt, "eq": operator.eq},
}


@dataclass(frozen=True)
class Record:
    ref: str
    inputs: tuple[str, ...] = ()
    value: int | Fraction | bool | None = None
    op: str = ""
    source: str = ""
    author: str = ""

    def __post_init__(self):
        if not re.fullmatch(r"[A-Z]+-[0-9]{3,}@[1-9][0-9]*", self.ref):
            raise ValueError(self.ref)
        if not isinstance(self.inputs, tuple):
            raise TypeError("inputs must be immutable")

    @property
    def key(self):
        return self.ref.split("@")[0]

    @property
    def kind(self):
        return self.key.split("-")[0]

    @property
    def next_ref(self):
        return f"{self.key}@{int(self.ref.split('@')[1]) + 1}"


@dataclass(frozen=True)
class Plan:
    editor: str
    base: int
    patch: str
    updates: tuple[Record, ...]
    removed: tuple[str, ...]
    replacements: tuple[tuple[str, str], ...]
    review: tuple[str, ...]
    artifacts: tuple[str, ...]
    source_versions: tuple[tuple[str, Version], ...] = ()


def order(records):
    """Stable logical edges still reach a pinned REC after multiple corrections."""
    graph = {}
    for key in sorted(records):
        record = records[key]
        parents = []
        for ref in record.inputs:
            parent = ref.split("@")[0]
            if parent not in records:
                raise ValueError(f"unresolved reference: {ref}")
            if record.kind in FOLLOW and records[parent].ref != ref:
                raise ValueError(f"stale input: {ref}")
            parents.append(parent)
        graph[key] = parents
    return tuple(TopologicalSorter(graph).static_order())


def evaluate(record, records):
    if record.kind not in FOLLOW:
        return record
    values = [records[ref.split("@")[0]].value for ref in record.inputs]
    if any(type(v) not in (int, Fraction) for v in values):
        raise ValueError("numeric inputs required")
    if record.kind == "E" and len(values) == 1:
        return replace(record, value=values[0])
    op = BINARY.get(record.kind, {}).get(record.op)
    if not op or len(values) != 2:
        raise ValueError("unsupported calculation or arity")
    return replace(record, value=op(*map(Fraction, values)))


def calculate(records):
    result = {}
    for key in order(records):
        result[key] = evaluate(records[key], result)
    return result


def affected(records, roots):
    """Reverse index by stable ID, never use it for historical evaluations."""
    children = {}
    for record in records.values():
        for ref in record.inputs:
            children.setdefault(ref.split("@")[0], set()).add(record.key)
    seen = set(roots)
    todo = list(seen)
    while todo:
        new = children.get(todo.pop(), set()) - seen
        todo.extend(new)
        seen.update(new)
    return seen


def parse_patch(patch):
    # The dispatch boundary is fail-closed, including unknown fields on add.
    if not isinstance(patch, list) or not patch:
        raise ValueError("empty patch")
    for change in patch:
        if not isinstance(change, dict):
            raise ValueError("invalid change")
        op = change.get("op")
        ref = change.get("target_ref", "")
        if op == "add":
            keys = {"op", "temp_id", "type", "fields"}
            kind = change.get("type")
        elif op in ("replace", "retire"):
            keys = {"op", "target_ref", "reason"}
            if op == "replace":
                keys.add("fields")
            kind = ref.split("-")[0] if isinstance(ref, str) else None
        else:
            raise PermissionError("unsupported operation")
        if kind not in WRITABLE or set(change) != keys:
            raise PermissionError("dedicated write path required")
        if op != "retire":
            fields = change["fields"]
            allowed = {"value", "source"} if op == "add" and kind == "F" else {"value"}
            if not isinstance(fields, dict) or set(fields) != allowed:
                raise PermissionError("field not writable")
            if not isinstance(fields["value"], str) or not re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", fields["value"]):
                raise ValueError("expected decimal text")
        if op != "add" and (not isinstance(change["reason"], str) or not change["reason"].strip()):
            raise ValueError("missing reason")
    return json.dumps(patch, sort_keys=True, allow_nan=False)


def plan_changes(editor, base, patch, records, history, sources):
    encoded = parse_patch(patch)
    next_records = records.copy()
    replacements = {}
    removed, roots, updates = set(), set(), []
    for change in patch:
        if change["op"] == "add":
            kind = change["type"]
            prefix = kind + "-"
            maximum = max((int(r.key[len(prefix):]) for r in (*history.values(), *updates)
                           if r.kind == kind), default=0)
            ref = f"{prefix}{maximum + 1:03}@1"
            temporary = change["temp_id"]
            if not isinstance(temporary, str) or not temporary or "@" in temporary or temporary in replacements:
                raise ValueError("invalid temporary ID")
            fields = change["fields"]
            source = fields.get("source", "")
            if kind == "F" and not re.fullmatch(r"SRC-[0-9]{3,}@[1-9][0-9]*", source):
                raise ValueError("fact requires a source")
            row = Record(ref, value=Fraction(fields["value"]), source=source)
            replacements[temporary] = ref
        else:
            ref = change["target_ref"]
            key = ref.split("@")[0]
            if key in roots or key not in records or records[key].ref != ref:
                raise ValueError("stale or duplicate change")
            current = records[key]
            if change["op"] == "retire":
                removed.add(key)
                roots.add(key)
                del next_records[key]
                continue
            row = replace(current, ref=current.next_ref, value=Fraction(change["fields"]["value"]),
                          source=sources.get(key, current.source))
            replacements[ref] = row.ref
        roots.add(row.key)
        updates.append(row)
        next_records[row.key] = row

    # Build the revision map in input order; a diamond produces one revision.
    impacted = affected(records, roots)
    for key in order(records):
        if key not in impacted or records[key].kind not in FOLLOW:
            continue
        old = records[key]
        inputs = tuple(replacements.get(ref, ref) for ref in old.inputs)
        if inputs == old.inputs:
            continue
        node = evaluate(replace(old, ref=old.next_ref, inputs=inputs), next_records)
        next_records[key] = node
        replacements[old.ref] = node.ref
        updates.append(node)
    order(next_records)  # Includes dangling references after retirement.
    def targets(kind):
        return tuple(sorted(k for k in impacted if k in records and records[k].kind == kind))
    return Plan(editor, base, encoded, tuple(updates), tuple(sorted(removed)),
                tuple(replacements.items()), targets("REC"), targets("ART"))
