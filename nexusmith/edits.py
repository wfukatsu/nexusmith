"""Element-level, copy-on-write updates of explicitly attached local artifacts."""

import json
from fractions import Fraction
from io import BytesIO

from docx import Document
from openpyxl import load_workbook
from pptx import Presentation

from .brief import decode, digest, require
from .changes import next_op, result, source_holds
from .inspection import safe_office


def elements(name, raw, updates=None):
    """Read by stable key. Never execute macros, follow external links or write to the input."""
    updates = updates or {}
    suffix = name.rsplit(".", 1)[-1]
    values = {}
    if suffix == "json":
        data = decode(raw)
        require(isinstance(data, dict) and all(isinstance(x, str) for x in data.values()))
        require(updates.keys() <= data.keys(), "MISSING_ELEMENT")
        return data, json.dumps({**data, **updates}, ensure_ascii=False, indent=2).encode()
    require(suffix in ("pptx", "xlsx", "docx"), "UNSUPPORTED_FORMAT", status="unsupported")
    safe_office(raw)
    source = BytesIO(raw)
    if suffix == "pptx":
        book = Presentation(source)
        for slide in book.slides:
            for shape in slide.shapes:
                if shape.has_text_frame and shape.text:
                    key = shape.name
                    require(key not in values, "AMBIGUOUS_ELEMENT", key)
                    values[key] = shape.text
                    if key in updates:
                        runs = shape.text_frame.paragraphs[0].runs
                        require(
                            len(shape.text_frame.paragraphs) == 1 and len(runs) == 1,
                            "COMPLEX_FORMATTING",
                            key,
                        )
                        runs[0].text = updates[key]
    elif suffix == "xlsx":
        book = load_workbook(source)
        for sheet in book:
            require(sheet.max_row * sheet.max_column <= 100000, "UNSAFE_ARCHIVE")
            for row in sheet.iter_rows(min_row=2, min_col=1, max_col=3):
                if row[0].value is None:
                    continue
                key = sheet.title + "/" + str(row[0].value).split("@")[0]
                require(key not in values, "AMBIGUOUS_ELEMENT", key)
                values[key] = row[2].value
                if key in updates:
                    require(
                        row[2].data_type == "n" and type(updates[key]) in (int, float),
                        "FORMULA_PROTECTED",
                        key,
                    )
                    row[2].value = updates[key]
    else:
        book = Document(source)
        for i, p in enumerate(book.paragraphs):
            key = f"paragraph-{i + 1}"
            values[key] = p.text
            if key in updates:
                require(len(p.runs) == 1, "COMPLEX_FORMATTING", key)
                p.runs[0].text = updates[key]
    require(updates.keys() <= values.keys(), "MISSING_ELEMENT")
    if not updates:
        return values, raw
    buf = BytesIO()
    book.save(buf)
    return values, buf.getvalue()


def bound(state, items, name):
    rows = result(state)["rows"]
    values = {}
    for item in items:
        require(set(item) == {"element", "ref"})
        key, ref = item["element"], item["ref"]
        row = rows.get(ref.split("@")[0])
        require(
            row and row["ref"] == ref and key not in values and row["exact"] is not None,
            "INVALID_REFERENCE",
        )
        if name.endswith(".xlsx"):
            require("value" in row, "FORMULA_PROTECTED")
            values[key] = float(Fraction(row["exact"]))
        else:
            values[key] = row["display"]
    require(values, "MISSING_ELEMENT")
    return values


def edit_scope(state):
    return digest([state["sources"], state.get("imports"), state.get("knowledge")])


def require_active_artifact(workspace, state, name):
    require(not source_holds(workspace, state), "SOURCE_UNVERIFIED", status="denied")
    imports = state.get("imports", {})
    linked = [item for item in imports.values() if item["file"].casefold() == name.casefold()]
    for key, pairs in workspace.prior_resources(state).items():
        if any(old.casefold() == name.casefold() for old, _ in pairs):
            require(imports[key] in linked, "SUPERSEDED_SOURCE", status="denied")


def edit(workspace, state, req):
    action = req["action"]
    attachments = state["attachments"]
    if action == "artifact.attach":
        resource = req["resource_key"]
        require(
            resource.keys() == {"project_uid", "name"} and resource["project_uid"] == state["project_uid"],
            "SCOPE_DENIED",
            status="denied",
        )
        name = resource["name"]
        require_active_artifact(workspace, state, name)
        raw = workspace.read_file(workspace.inbox, name)
        require(digest(raw) == req["current_version"], "STALE_ARTIFACT", status="conflict")
        baseline, _ = elements(name, raw)
        mapped = bound(state, req["proposed_bindings"], name)
        require(mapped.keys() <= baseline.keys(), "MISSING_ELEMENT")
        ref = f"ART-{1000 + len(attachments)}@1"
        attachments[ref] = {"name": name, "baseline": baseline, "version": digest(raw), "keys": list(mapped)}
        return {"artifact_ref": ref, "unbound": sorted(baseline.keys() - mapped.keys())}, True
    if action == "artifact.preview":
        ref = req["artifact_ref"]
        require(ref in attachments and req.get("baseline_ref", ref) == ref, "INVALID_REFERENCE")
        item = attachments[ref]
        require_active_artifact(workspace, state, item["name"])
        raw = workspace.read_file(workspace.inbox, item["name"])
        require(digest(raw) == req["expected_version"], "STALE_ARTIFACT", status="conflict")
        seen, _ = elements(item["name"], raw)
        desired = bound(state, req["bindings"], item["name"])
        require(desired.keys() <= set(item["keys"]) & seen.keys(), "MISSING_ELEMENT")
        changes = {k: v for k, v in desired.items() if v != item["baseline"][k]}
        conflicts = [k for k, v in changes.items() if seen[k] not in (item["baseline"][k], v)]
        key = f"EDT-{len(state['edits']) + 1:03}@1"
        plan = {
            "ref": ref,
            "rev": state["content_rev"],
            "scope": edit_scope(state),
            "seen": seen,
            "changes": changes,
            "conflicts": conflicts,
            "version": digest(raw),
            "op": next_op(),
            "workflow": state.get("workflow_id"),
        }
        plan["intent"] = digest(plan)
        state["edits"][key] = plan
        return {
            "edit_plan_ref": key,
            "intent_digest": plan["intent"],
            "conflicts": conflicts,
            "changes": changes,
            "proposed_operation_id": plan["op"],
        }, False
    key = req["edit_plan_ref"]
    plan = state["edits"].get(key)
    require(
        plan
        and not plan.get("done")
        and plan["rev"] == state["content_rev"]
        and plan["workflow"] == state.get("workflow_id")
        and ("scope" not in plan or plan["scope"] == edit_scope(state)),
        "STALE_REVISION",
        status="conflict",
    )
    ref = plan["ref"]
    item = attachments[ref]
    require_active_artifact(workspace, state, item["name"])
    raw = workspace.read_file(workspace.inbox, item["name"])
    proof = state["confirmations"].get(key)
    require(
        proof and proof["ref"] in req["approval_refs"] and proof["intent"] == plan["intent"],
        "APPROVAL_REQUIRED",
        key,
        "needs_approval",
    )
    updates = plan["changes"].copy()
    if action == "artifact.apply":
        require(
            not plan["conflicts"] and digest(raw) == req["expected_version"] == plan["version"],
            "MERGE_REQUIRED",
            status="conflict",
        )
        require(
            req["operation_id"] == plan["op"] and plan["intent"] == req["intent_digest"],
            "INTENT_MISMATCH",
            status="denied",
        )
        _, candidate = elements(item["name"], raw, updates)
    else:
        require(
            req["base_ref"] == ref and digest(raw) == req["merged_version"],
            "STALE_ARTIFACT",
            status="conflict",
        )
        accepted = {d["element"] for d in req["decisions"] if d.get("choice") == "accept"}
        keep = set(req["keep"])
        require(not keep & accepted and keep | accepted == set(plan["conflicts"]), "MERGE_REQUIRED")
        for k in keep:
            updates.pop(k)
        candidate = raw
    actual, _ = elements(item["name"], candidate)
    require(actual == {**plan["seen"], **updates}, "MERGE_MISMATCH", status="conflict")
    directory = workspace.write_files({item["name"]: candidate}, state["content_rev"])
    revised = f"ART-{1000 + len(attachments)}@1"
    attachments[revised] = {
        "name": item["name"], "baseline": actual, "version": digest(candidate), "keys": item["keys"]
    }
    plan["done"] = True
    return {
        "directory": directory, "artifact_ref": revised, "version": digest(candidate), "changed": list(updates)
    }, True
