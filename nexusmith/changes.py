"""Local quote observations, versioned change plans, and their approval scope."""

from copy import deepcopy
from fractions import Fraction
import re
from secrets import randbits

from .brief import Problem, compute, decode, digest, numeric, phrase, require
from .ledger import parse_patch


def next_op():
    return f"OP-{randbits(96):030d}"


def result(state):
    require(state.get("brief"), "BRIEF_REQUIRED")
    report = compute(state["brief"], state["versions"])
    if state.get("template"):
        report["template"] = state["template"]
    if state.get("imports"):
        from .resources import citations

        report["citations"] = citations(state)
    return report


def observe(workspace, state, item):
    """Only named local extracts in this project's inbox can be resolved."""
    key = item["key"]
    data = decode(workspace.read_file(workspace.inbox, key["resource_id"], 2_000_000))
    require(
        isinstance(data, dict)
        and set(data) == {"project_uid", "version", "quotes"}
        and data["project_uid"] == state["project_uid"]
        and phrase(data["version"])
        and isinstance(data["quotes"], dict)
        and data["quotes"],
        "INVALID_SOURCE",
    )
    for k, q in data["quotes"].items():
        require(
            re.fullmatch(r"F-[0-9]{3,6}", k)
            and isinstance(q, dict)
            and set(q) == {"value", "unit", "tax", "locator"}
            and phrase(q["locator"])
            and phrase(q["unit"])
            and q["tax"] in (None, "including", "excluding")
            and numeric(q["value"], k) is not None,
            "INVALID_SOURCE",
        )
    return data


def source_action(workspace, state, req):
    sources = state["sources"]
    if req["action"] == "source.register":
        key = req["source_key"]
        require(
            key["project_uid"] == state["project_uid"] and req["source_policy_ref"] == state["policy_ref"],
            "SCOPE_DENIED",
            status="denied",
        )
        require(
            key["provider"] == "local" and key["account_ref"] == "inbox",
            "UNSUPPORTED_PROVIDER",
            status="unsupported",
        )
        require(not any(v["key"] == key for v in sources.values()), "DUPLICATE_SOURCE", status="conflict")
        source_id = f"SRC-{len(sources) + 1:03}"
        item = {"key": key, "versions": []}
        data = observe(workspace, state, item)
        require(data["version"] == req["source_version"], "STALE_SOURCE", status="conflict")
        sources[source_id] = item
    else:
        source_id = req["source_ref"].split("@")[0]
        item = sources.get(source_id)
        require(item and item["ref"] == req["source_ref"], "INVALID_REFERENCE")
        try:
            data = observe(workspace, state, item)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, Problem):
            item["unverified"] = True
            invalidate(state)
            return {"source_ref": item["ref"], "status": "unverified", "held": True}, True
    versions = item["versions"]
    seen = next((v for v in versions if v["version"] == data["version"]), None)
    if seen and seen != data:
        item["unverified"] = True
        invalidate(state)
        return {"source_ref": item["ref"], "status": "version_conflict", "held": True}, True
    if not seen:
        versions.append(data)
    prior = item.get("observed", [])
    item["observed"] = sorted(set(prior) | data["quotes"].keys())
    item["ref"] = f"{source_id}@{versions.index(data) + 1}"
    item["unverified"] = False
    holds = source_holds(workspace, state)
    if holds:
        invalidate(state)
    return {
        "source_ref": item["ref"],
        "status": "conflict" if holds else "matched",
        "checked": list(data["quotes"]),
        "held": bool(holds),
        "affected": holds,
    }, True


def invalidate(state):
    state.update(review=None, package=None, confirmations={}, submissions={}, executions={})


def current(item):
    return item["versions"][int(item["ref"].split("@")[1]) - 1]


def source_holds(workspace, state, *, allow_pending=False):
    from .resources import holds
    from .organization import invalid_knowledge

    held = set(holds(workspace, state, allow_pending=allow_pending)) | set(invalid_knowledge(state))
    for item in state["sources"].values():
        try:
            known = current(item)
            require(not item["unverified"] and observe(workspace, state, item) == known, "STALE_SOURCE")
            for k in item["observed"]:
                node = (state.get("brief") or {}).get("nodes", {}).get(k)
                if not node:
                    continue
                quote = known["quotes"].get(k)
                if (
                    not quote
                    or any(quote[f] != node.get(f) for f in ("unit", "tax"))
                    or (node["value"] is None or Fraction(quote["value"]) != Fraction(node["value"]))
                ):
                    held.add(k)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, Problem):
            held.add(item["ref"])
    return sorted(held)


def preview(workspace, state, req):
    old = result(state)
    spec = deepcopy(state["brief"])
    nodes = spec["nodes"]
    versions = dict(state["versions"])
    changes = req.get("changes")
    if not changes:
        key = req["target_ref"].split("@")[0]
        c = req["candidate"]
        candidate = next(
            (
                item
                for item in state["sources"].values()
                if all(item["key"][f] == c[f] for f in ("provider", "account_ref", "resource_id"))
            ),
            None,
        )
        require(candidate and not candidate["unverified"] and key in nodes, "INVALID_REFERENCE")
        data = observe(workspace, state, candidate)
        quote = data["quotes"].get(key)
        require(
            data == current(candidate)
            and data["version"] == c["source_version"]
            and quote
            and all(quote[f] == c[f] for f in ("locator", "unit", "value"))
            and nodes[key]["unit"] == quote["unit"]
            and nodes[key].get("tax") == quote["tax"],
            "STALE_SOURCE",
            status="conflict",
        )
        changes = [
            {
                "op": "replace",
                "target_ref": req["target_ref"],
                "fields": {"value": c["value"]},
                "reason": "Corrected using a verified source",
            }
        ]
        nodes[key]["source"] = candidate["ref"] + " " + quote["locator"]
    parse_patch(changes)
    cid = f"CHG-{len(state['changes']) + 1:03}"
    changed, assigned = set(), {}
    for change in changes:
        if change["op"] == "add":
            kind = change["type"]
            label = change["temp_id"]
            require(phrase(label, 28) and label not in assigned, "INVALID_REFERENCE")
            seq = max([int(k.split("-")[1]) for k in versions if k.startswith(kind + "-")] or [0]) + 1
            key = f"{kind}-{seq:03}"
            fields = change["fields"]
            if kind == "F":
                item = next((s for s in state["sources"].values() if s["ref"] == fields["source"]), None)
                require(
                    item and not item["unverified"] and observe(workspace, state, item) == current(item),
                    "INVALID_REFERENCE",
                )
                q = current(item)["quotes"].get(key)
                require(q and q["value"] == fields["value"], "INVALID_REFERENCE")
                nodes[key] = dict(fields, label=label, unit=q["unit"], tax=q["tax"])
            else:
                nodes[key] = dict(fields, label=label, unit="ratio", source="Additional assumption")
            versions[key] = 1
            assigned[label] = key + "@1"
        else:
            ref = change["target_ref"]
            key = ref.split("@")[0]
            require(
                key not in changed and key in old["rows"] and old["rows"][key]["ref"] == ref,
                "INVALID_REFERENCE",
                status="conflict",
            )
            if change["op"] == "retire":
                del nodes[key]
            else:
                nodes[key]["value"] = change["fields"]["value"]
                if req.get("changes") and nodes[key].get("source"):
                    # Do not cite the original quote as the source of a manual correction.
                    reason = " ".join(change["reason"].split())
                    nodes[key]["source"] = f"{cid} / correction of {ref} / {reason}"[:140]
                versions[key] += 1
        changed.add(key)
    # Bind the approval to the exact receipt and directly edited ledger rows.
    # A recalculated dependent or an unrelated edit cannot clear a source hold.
    reviews = [
        dict(ref=item["ref"], version=item["version"], targets=sorted(targets))
        for item in state.get("imports", {}).values()
        if (targets := changed.intersection(item.get("pending_targets", [])))
    ]
    for key, row in old["rows"].items():
        if changed.intersection(row.get("inputs", [])):
            changed.add(key)
            versions[key] += 1
    new = compute(spec, versions)
    operation = next_op()
    criterion = next((k for k in old["criteria"] if k in changed), next(iter(old["criteria"])))
    impacts = {k: [old["criteria"][k], new["criteria"][k]] for k in old["criteria"] if k in changed}
    payload = dict(
        id=cid,
        base=state["content_rev"],
        scope=digest(state["sources"]),
        changes=changes,
        spec=spec,
        versions=versions,
        operation=operation,
        affected=sorted(changed),
        assigned=assigned,
        impacts=impacts,
        workflow=state.get("workflow_id"),
    )
    response = dict(
        change_id=cid,
        criterion=dict(id=criterion, before=old["criteria"][criterion], after=new["criteria"][criterion]),
        review_required=["REC-001"] if impacts else [],
        conflicts=[],
        unchanged=["ART-004"],
    )
    if reviews:
        payload["source_reviews"] = response["source_reviews"] = reviews
    state["changes"][cid] = dict(payload, intent=digest(payload), response=response)
    return dict(
        response,
        intent_digest=digest(payload),
        proposed_action="change.apply",
        proposed_operation_id=operation,
    ), False


def revise(workspace, state, patch, reason):
    """Preview prose changes without granting the model permission to edit ledger values."""
    from .service import request

    require(
        isinstance(patch, dict)
        and patch
        and patch.keys() <= {"title", "flow", "pass", "fail", "challenge", "alternative", "next"},
        "INVALID_REVISION",
    )
    require(phrase(reason, 500) and state.get("workflow_id"), "INVALID_REVISION")

    def prepare(s, r):
        require(
            not any(a["status"] == "running" for a in s.get("executions", {}).values()),
            "SPECIALIST_RUNNING",
        )
        spec = deepcopy(s["brief"])
        edits = {k: {"before": spec[k], "after": v} for k, v in patch.items() if spec[k] != v}
        require(edits, "UNCHANGED")
        spec.update(patch)
        compute(spec, s["versions"])
        cid = f"CHG-{len(s['changes']) + 1:03}"
        changes = dict(
            reason=reason,
            edits=edits,
            objections=[o["id"] for o in s.get("objections", []) if not o.get("resolved")],
        )
        payload = dict(
            id=cid,
            base=s["content_rev"],
            scope=digest(s["sources"]),
            spec=spec,
            workflow=s["workflow_id"],
            versions=s["versions"],
            operation=next_op(),
            affected=[],
            changes=changes,
            notes=digest(s["submissions"]),
        )
        response = dict(change_id=cid, **changes, review_required=["Q01", "Q04"])
        s["changes"][cid] = dict(payload, intent=digest(payload), response=response)
        return dict(
            response, intent_digest=digest(payload), proposed_operation_id=payload["operation"]
        ), False

    return workspace.transact(request(state, "prose.preview", patch=patch, reason=reason), prepare)


def apply(workspace, state, req):
    plan = state["changes"].get(req["change_id"])
    require(
        plan
        and plan["base"] == state["content_rev"]
        and plan["scope"] == digest(state["sources"])
        and plan["workflow"] == state.get("workflow_id"),
        "STALE_REVISION",
        status="conflict",
    )
    require(
        plan["operation"] == req["operation_id"] and plan["intent"] == req["intent_digest"],
        "INTENT_MISMATCH",
        status="denied",
    )
    proof = state["confirmations"].get(plan["id"])
    require(
        proof and proof["ref"] in req["approval_refs"] and proof["intent"] == plan["intent"],
        "APPROVAL_REQUIRED",
        plan["id"],
        "needs_approval",
    )
    prev = result(state)
    if "notes" in plan:
        require(plan["notes"] == digest(state["submissions"]), "STALE_REVIEW", status="conflict")
        require(
            not any(a["status"] == "running" for a in state.get("executions", {}).values()),
            "SPECIALIST_RUNNING",
        )
    state.update(brief=plan["spec"], versions=plan["versions"], content_rev=state["content_rev"] + 1)
    for review in plan.get("source_reviews", []):
        for item in state.get("imports", {}).values():
            if item["ref"] == review["ref"] and item["version"] == review["version"]:
                item["pending_targets"] = sorted(set(item["pending_targets"]) - set(review["targets"]))
    # A multi-row change may take several approvals. Other holds still block
    # every edit, and any outstanding review still prevents build and delivery.
    require(
        not source_holds(workspace, state, allow_pending=bool(plan.get("source_reviews"))),
        "SOURCE_UNVERIFIED",
        status="conflict",
    )
    new = result(state)
    if new.get("comparison") and prev["rows"] != new["rows"]:
        state["comparison_review"] = dict(
            change=plan["id"],
            before=prev["comparison"],
            after=new["comparison"],
            review=["decision", "option ranking", "benefits", "risks", "title", "process", "next step"],
        )
    elif "notes" in plan:
        state.pop("comparison_review", None)
    if new["rows"] != prev["rows"] or "notes" in plan:
        for item in state.get("objections", []):
            if not item.get("resolved"):
                item.setdefault("corrections", []).append(
                    dict(
                        change=plan["id"],
                        revision=state["content_rev"],
                        approval=proof["ref"],
                        changes=plan["changes"],
                    )
                )
    invalidate(state)
    state["last_change"] = plan["id"]
    return dict(
        plan["response"],
        commit_id=f"CMT-{state['content_rev']:03}",
        applied_approval_ref=proof["ref"],
        changed_refs=[new["rows"][k]["ref"] for k in plan["affected"] if k in new["rows"]],
        verified_refs=[],
        pending_artifacts=["ART-001", "ART-002", "ART-003", "ART-005", "ART-006", "ART-007"],
        replacement_map={
            prev["rows"][k]["ref"]: new["rows"][k]["ref"]
            for k in plan["affected"]
            if k in prev["rows"] and k in new["rows"]
        },
    ), True
