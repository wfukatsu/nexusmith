"""Run from the project root with python -m checks."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

from jsonschema import Draft202012Validator
import yaml

from checks.schema import encoded, generate
from nexusmith.contracts import Action, Envelope, ID, INPUTS, REF

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "schemas/exchange-1.0.schema.json"
DOCUMENTS = {
    "CONCEPT.md": ("concept",),
    "BASIC_DESIGN.md": ("preview-pair", "ledger", "revision", "scenario", "binding"),
    "DETAILED_DESIGN.md": ("conflict", "fact", "preview", "apply", "applied", "role", "binding"),
}
REQUIRED = {
    "concept": "project_id sources evidence criteria recommendations bindings",
    "ledger": "project_uid content_rev records",
    "revision": "content_rev added_records verification",
    "scenario": "assumptions scenarios",
    "fact": "project_uid id rev type metric value unit source_ref locator confidence",
    "role": "role_id definition_version capabilities required_inputs output_schema review_policy",
    "binding": "artifact_id artifact_rev bindings baseline_ref resource_version",
}


def unique(pairs):
    result = {}
    for key, value in pairs:
        if not isinstance(key, str) or key in result:
            raise ValueError("non-string or duplicate key")
        result[key] = value
    return result


class SafeMapping(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        return unique(self.construct_pairs(node, deep=deep))


def validate(data, kind, schema):
    validator = Draft202012Validator({"$defs": schema["$defs"], "$ref": "#/$defs/" + kind})
    for error in validator.iter_errors(data):
        raise ValueError(f"{error.json_path}: {error.message}")


def excerpt(row, profile):
    if isinstance(row, list):
        for part in row:
            excerpt(part, profile)
    if not isinstance(row, dict):
        return
    for key, value in row.items():
        if key in ("rev", "content_rev", "artifact_rev") and (type(value) is not int or value <= 0):
            raise ValueError(f"invalid {key}")
        if key in ("id", "artifact_id") and not re.fullmatch(ID, value):
            raise ValueError(f"invalid {key}")
        if key.endswith(("_ref", "_refs")) and key != "account_ref":
            refs = value if key.endswith("_refs") else [value]
            pattern = ID if profile == "concept" else REF
            if not isinstance(refs, list) or any(not re.fullmatch(pattern, ref) for ref in refs):
                raise ValueError(f"invalid {key}")
        if key == "min_independence" and value not in ("L1", "L2", "L3", "L4"):
            raise ValueError("invalid independence level")
        if key == "confidence" and value not in ("high", "medium", "low"):
            raise ValueError("invalid confidence")
        excerpt(value, profile)


def check_example(data, profile, schema):
    if not isinstance(data, dict):
        raise ValueError("expected mapping")
    if profile in REQUIRED:
        for key in REQUIRED[profile].split():
            if key not in data:
                raise ValueError(f"missing {key}")
        excerpt(data, profile)
        return
    if profile in ("preview", "apply", "preview-pair"):
        request = data["request"] if profile == "preview-pair" else data
        kind = "change.apply" if profile == "apply" else "change.preview"
        validate(request, kind, schema)
        Envelope.from_validated(request)
        if profile != "preview-pair":
            return
        if set(data) != {"request", "response"} or data["response"]["operation_id"] != request["operation_id"]:
            raise ValueError("mismatched request/response")
        data = data["response"]
    validate(data, "response", schema)
    if profile == "conflict":
        if data["status"] != "conflict" or data["committed"] is not False or not data["issues"]:
            raise ValueError("expected conflict")
    else:
        if data["status"] != "ok" or data["committed"] != (profile == "applied"):
            raise ValueError("wrong commit status")
        validate(data["result"], "applied_result" if profile == "applied" else "preview_result", schema)


def check_document(name, text, schema):
    lines = text.splitlines()
    errors, profiles = [], []
    for i, line in enumerate(lines):
        if line.strip() not in ("```json", "```yaml", "```yml"):
            continue
        try:
            tag = re.fullmatch(r"<!-- example:([a-z-]+) -->", lines[i-1])
            if not tag or tag[1] not in DOCUMENTS[name]:
                raise ValueError("missing or invalid example profile")
            profile = tag[1]
            profiles.append(profile)
            end = lines.index("```", i+1)
            raw = "\n".join(lines[i+1:end])
            data = (json.loads(raw, object_pairs_hook=unique) if line.endswith("json")
                    else yaml.load(raw, Loader=SafeMapping))
            check_example(data, profile, schema)
        except (ValueError, TypeError, KeyError, yaml.YAMLError) as exc:
            errors.append(f"{name}:{i+2}: {exc}")
    if Counter(profiles) != Counter(DOCUMENTS[name]):
        errors.append(f"{name}: missing or extra examples")
    if name in ("BASIC_DESIGN.md", "DETAILED_DESIGN.md"):
        section = "3.2" if name.startswith("BASIC") else "2.2"
        current, actions = False, []
        for n, line in enumerate(lines, 1):
            if line.startswith("### "):
                current = line.startswith("### " + section + " ")
            if not current or not line.startswith("| "):
                continue
            cells = line.split("|")
            ids = re.findall(r"`([\w]+\.[\w]+)`", cells[1])
            actions.extend(ids)
            if section == "2.2" and ids:
                parts = re.findall(r"`([^`]+)`", cells[2])
                variants = tuple(p.replace("[]", "").replace(",", "") for p in parts)
                if INPUTS.get(ids[0]) != variants:
                    errors.append(f"{name}:{n}: unexpected operation or arguments: {ids[0]}")
        if sorted(actions) != sorted(Action):
            errors.append(f"{name}: operation mismatch {Counter(actions) - Counter(Action)} "
                          f"missing {Counter(Action) - Counter(actions)}")
    return errors


def check():
    schema = generate()
    Draft202012Validator.check_schema(schema)
    errors = []
    if not SCHEMA.is_file() or SCHEMA.read_text(encoding="utf-8") != encoded():
        errors.append(f"{SCHEMA.name}: generated schema out of date")
    for name in DOCUMENTS:
        errors.extend(check_document(name, (ROOT / name).read_text(encoding="utf-8"), schema))
    return errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-schema", action="store_true")
    if parser.parse_args().write_schema:
        SCHEMA.write_text(encoded(), encoding="utf-8")
    problems = check()
    if problems:
        raise SystemExit("\n".join(problems))
    print(f"Verified {len(Action)} operations and {sum(map(len, DOCUMENTS.values()))} examples.")
