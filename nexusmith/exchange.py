"""Generate the portable request/response contract from the implementation registry."""
import json
from dataclasses import fields

from nexusmith.contracts import DECIMAL, ID, INPUTS, REF, VERSION, Action, Envelope
from nexusmith.ledger import WRITABLE

TEXT = {"type": "string", "minLength": 1}
NUMBER = {"type": "integer", "minimum": 1}
OBJECT = {"type": "object"}
REFERENCE = {"type": "string", "pattern": REF}
IDENTIFIER = {"type": "string", "pattern": ID}
AMOUNT = {"type": "string", "pattern": DECIMAL}
DIGEST = {"type": "string", "pattern": "^v1:sha256:[0-9a-f]{64}$"}
UID = {"type": "string", "pattern": "^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$"}
OP = {"type": "string", "pattern": "^OP-[0-9]{3,}$"}
ACTION = {"enum": sorted(Action)}
MODE = {"enum": ["Auto", "Guided", "Strict"]}


def array(item):
    return {"type": "array", "items": item}


def obj(props, optional=()):
    return {"type": "object", "properties": props, "additionalProperties": False,
            "required": [k for k in props if k not in optional]}


def link(name):
    return {"$ref": "#/$defs/" + name}


SOURCE = {"provider": TEXT, "account_ref": TEXT, "resource_id": TEXT}
CANDIDATE = obj(dict(**SOURCE, source_version=TEXT, locator=TEXT, value=AMOUNT, unit=TEXT))
REVISION = {"type": "string", "pattern": "^(F|AS)-[0-9]{3,}@[1-9][0-9]*$"}
VALUE = obj({"value": AMOUNT})
CHANGE = {"oneOf": [
    obj({"op": {"const": "replace"}, "target_ref": REVISION, "fields": VALUE, "reason": TEXT}),
    obj({"op": {"const": "retire"}, "target_ref": REVISION, "reason": TEXT}),
    *(obj({"op": {"const": "add"}, "type": {"const": kind}, "temp_id": TEXT,
               "fields": VALUE if kind == "AS" else obj({"value": AMOUNT, "source": REFERENCE})})
      for kind in sorted(WRITABLE)),
]}

TYPES = {
    "mode": MODE, "requested_mode": MODE, "project_uid": UID, "operation_id": OP,
    "initial_policy": OBJECT, "purpose": TEXT, "expected_content_rev": NUMBER,
    "source_key": obj(dict(project_uid=UID, **SOURCE)), "candidate": CANDIDATE,
    "changes": {**array(CHANGE), "minItems": 1}, "intent_digest": DIGEST,
    "response": {"enum": ["approve", "reject", "return"]},
    "change_id": {"type": "string", "pattern": "^CHG-[0-9]{3,}$"},
    "min_independence": {"enum": ["L1", "L2", "L3", "L4"]},
    "workflow_id": {"type": "string", "pattern": "^WFL-[0-9]{3,}$"},
    "policy_ref": {"type": "string", "pattern": "^POL-[0-9]{3,}@[1-9][0-9]*$"},
    "approval_refs": array({"type": "string", "pattern": "^APR-[0-9]{3,}@[1-9][0-9]*$"}),
}
for name in ("budget", "budget_request", "constraints", "production_spec", "resource_key"):
    TYPES[name] = OBJECT
for name in (
    "required_outputs", "locators", "stage_names", "capability_requirements",
    "outputs", "revisit_if", "keep", "checks", "required_files",
):
    TYPES[name] = array(TEXT)
for name in ("bindings", "proposed_bindings", "decisions"):
    TYPES[name] = array(OBJECT)


def field_type(name):
    if name in TYPES:
        return TYPES[name]
    if name.endswith("_refs"):
        return array(REFERENCE)
    if name.endswith("_ref"):
        return REFERENCE
    return TEXT


def request(action):
    common = [f.name for f in fields(Envelope)]
    optional = {"workflow_id", "policy_ref", "expected_content_rev"}
    if action != Action.CREATE:
        common.append("project_uid")
    if action == Action.OPEN:
        optional.add("project_uid")
    if action in (Action.PREVIEW, Action.APPLY, Action.DECIDE):
        optional -= {"policy_ref", "expected_content_rev"}
        common.extend(("policy_ref", "expected_content_rev"))
    variants = []
    for alternative in INPUTS[action]:
        names = set(common) | optional
        allowed = optional.copy()
        for key in alternative.split():
            names.add(key.rstrip("?"))
            if key.endswith("?"):
                allowed.add(key[:-1])
            else:
                allowed.discard(key)
        types = {name: link("field." + name) for name in sorted(names)}
        types.update(action={"const": action}, schema_version={"const": VERSION})
        variants.append(obj(types, allowed))
    return variants[0] if len(variants) == 1 else {"oneOf": variants}


def generate():
    if set(INPUTS) != set(Action):
        raise ValueError("action implementation and exchange types differ")
    requests = {a: request(a) for a in Action}
    names = set()
    for schema in requests.values():
        for branch in schema.get("oneOf", [schema]):
            names.update(branch["properties"])
    verdict = {"enum": ["pass", "fail", "unknown", "not_applicable"]}
    criterion = obj({"id": IDENTIFIER, "before": verdict, "after": verdict})
    ranking = obj({"rule": {"const": "lowest_eligible"}, "order": array(array(IDENTIFIER)),
                       "eligible": array(IDENTIFIER), "lowest": array(IDENTIFIER),
                       "status": {"enum": ["current", "reselect", "review", "tie", "none", "unknown"]}})
    shared = {"change_id": TYPES["change_id"], "criterion": criterion, "review_required": array(IDENTIFIER),
                  "conflicts": array(TEXT), "unchanged": array(IDENTIFIER), "ranking": ranking}
    preview = obj(dict(**shared, intent_digest=DIGEST, proposed_action={"const": "change.apply"},
                       proposed_operation_id=OP), ("ranking",))
    applied = obj(dict(**shared, commit_id=TEXT, applied_approval_ref=REFERENCE,
                       changed_refs=array(REFERENCE), verified_refs=array(REFERENCE),
                       pending_artifacts=array(IDENTIFIER),
                       replacement_map={"type": "object", "propertyNames": REFERENCE,
                                        "additionalProperties": REFERENCE}), ("ranking",))
    issue = obj({"code": TEXT, "path": TEXT, "affected_refs": array(REFERENCE), "next_action": ACTION,
                     "retry": {"enum": ["never", "after_input", "after_refresh", "after_reconcile"]}}, ("path",))
    response = obj({"operation_id": OP, "status": {"enum": [
        "ok", "partial", "needs_input", "needs_approval", "denied", "conflict", "unsupported", "failed", "unknown"]},
        "committed": {"type": ["boolean", "null"]}, "content_rev": NUMBER, "workflow_rev": NUMBER,
        "result": {"type": ["object", "null"]}, "issues": array(issue)}, ("content_rev", "workflow_rev"))
    definitions = {"field." + key: field_type(key) for key in sorted(names - {"schema_version", "action"})}
    definitions.update(requests)
    definitions.update(response=response, preview_result=preview, applied_result=applied)
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "$defs": definitions,
            "oneOf": [link(a) for a in Action] + [link("response")]}


def encoded():
    """Keep each field definition and each operation on one diffable line."""
    data = generate()
    definitions = data.pop("$defs")
    rows = ['    ' + json.dumps(k) + ': ' + json.dumps(v) for k, v in definitions.items()]
    return json.dumps(data, indent=2)[:-2] + ',\n  "$defs": {\n' + ',\n'.join(rows) + '\n  }\n}\n'
