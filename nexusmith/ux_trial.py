"""Turn UX findings for a fictional workflow into an editable, local-only prototype."""

import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from .brief import decode, digest, encoded, phrase, require
from .workspace import read_local

INPUT = "nexusmith.ux-trial/1"
SCREENS = "nexusmith.ux-screens/1"
CHECKS = "nexusmith.ux-checks/1"
MAP = "nexusmith.evidence-map/1"
NAME = r"[a-z][a-z0-9-]{0,30}"
SPOKEN = {"interview", "usability_test", "survey", "support_log"}
METHODS = SPOKEN | {"observation", "analytics"}
COMMON = {"id", "version", "kind", "statement", "user", "goal", "pain", "improvement", "metric"}
UNTESTED = "This prototype has not been tested with users. Sessions recorded here are rehearsals, not research."
ACCESSIBILITY = (
    ("keyboard", "Every step, role switch, cancel and resume works with Tab, Enter, Space and Escape."),
    ("focus", "Focus moves to the heading after a screen change and to the first invalid field after an error."),
    ("labels", "Every field has a visible label bound to its control, and required fields say so in text."),
    ("errors", "Errors are announced in an alert summary and described next to the field, not by colour alone."),
)


def configure(commands):
    p = commands.add_parser(
        "ux-trial", help="Build a local workflow prototype and check list from UX findings"
    )
    p.add_argument("input", type=Path)
    p.add_argument("--out", type=Path, required=True, help="New directory for the prototype")
    p.add_argument("--previous", type=Path, help="Earlier output, to list what a corrected finding affects")
    p.set_defaults(handler=ux_trial)


def named(value, pattern=NAME):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def listed(values, known, least=0):
    return (
        isinstance(values, list)
        and least <= len(values) <= 50
        and len(set(values)) == len(values)
        and set(values) <= set(known)
    )


def parse(raw):
    """Fail closed on unknown fields, unresolved links and material from another subject."""
    data = decode(raw)
    require(
        isinstance(data, dict)
        and set(data) == {"schema", "subject", "research", "users", "metrics", "findings", "flow", "checks"}
        and data["schema"] == INPUT,
        "INVALID_UX_INPUT",
    )
    subject = data["subject"]
    require(
        isinstance(subject, dict)
        and set(subject) == {"id", "name", "organization", "fictional"}
        and named(subject["id"])
        and phrase(subject["name"], 80)
        and phrase(subject["organization"], 80),
        "INVALID_UX_INPUT",
        "subject",
    )
    # Real customer material belongs in a project workspace with its own grants.
    require(subject["fictional"] is True, "FICTIONAL_SUBJECT_REQUIRED", "subject", "denied")

    def own(item, path):
        require(isinstance(item, dict), "INVALID_UX_INPUT", path)
        require(item.get("subject", subject["id"]) == subject["id"], "FOREIGN_MATERIAL", path, "denied")
        return {k: v for k, v in item.items() if k != "subject"}

    def table(key, pattern, limit=50):
        rows = data[key]
        require(isinstance(rows, list) and 1 <= len(rows) <= limit, "INVALID_UX_INPUT", key)
        rows = [own(row, key) for row in rows]
        ids = [row.get("id") for row in rows]
        require(all(named(i, pattern) for i in ids) and len(set(ids)) == len(ids), "INVALID_UX_INPUT", key)
        return {row["id"]: row for row in rows}

    research = data["research"]
    require(
        isinstance(research, dict)
        and set(research) == {"user_testing", "sessions"}
        and research["user_testing"] in ("not_conducted", "conducted")
        and isinstance(research["sessions"], list)
        and len(research["sessions"]) <= 50,
        "INVALID_UX_INPUT",
        "research",
    )
    sessions = {}
    for item in research["sessions"]:
        item = own(item, "research")
        require(
            set(item) == {"id", "method", "date", "note"}
            and named(item["id"], r"S-[0-9]{2,3}")
            and item["id"] not in sessions
            and item["method"] in METHODS
            and named(item["date"], r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
            and phrase(item["note"], 140),
            "INVALID_UX_INPUT",
            "research",
        )
        require(
            item["method"] != "usability_test" or research["user_testing"] == "conducted",
            "USER_TESTING_NOT_CONDUCTED",
            item["id"],
        )
        sessions[item["id"]] = item
    flow = data["flow"]
    require(
        isinstance(flow, dict) and set(flow) == {"roles", "start", "screens", "done"}, "INVALID_UX_INPUT", "flow"
    )
    data["flow"] = flow = dict(flow)
    roles = {}
    require(isinstance(flow["roles"], list) and 1 <= len(flow["roles"]) <= 8, "INVALID_UX_INPUT", "roles")
    for item in flow["roles"]:
        require(
            isinstance(item, dict)
            and set(item) == {"id", "label"}
            and named(item["id"])
            and item["id"] not in roles
            and phrase(item["label"], 40),
            "INVALID_UX_INPUT",
            "roles",
        )
        roles[item["id"]] = item
    users = table("users", r"U-[a-z0-9-]{1,30}", 12)
    for key, item in users.items():
        require(
            set(item) == {"id", "name", "role"} and phrase(item["name"], 60) and item["role"] in roles,
            "INVALID_UX_INPUT",
            key,
        )
    metrics = table("metrics", r"M-[0-9]{2,3}", 20)
    for key, item in metrics.items():
        require(
            set(item) == {"id", "name", "measure", "target"}
            and all(phrase(item[f], 140) for f in ("name", "measure", "target")),
            "INVALID_UX_INPUT",
            key,
        )
    findings = table("findings", r"UX-[0-9]{3}")
    for key, item in findings.items():
        kind = item.get("kind")
        require(kind in ("observation", "hypothesis"), "INVALID_UX_INPUT", key)
        # An untested idea carries no session and no quotation. It is never a user's words.
        require(kind == "observation" or "quote" not in item, "HYPOTHESIS_QUOTED", key)
        require(kind == "observation" or "session" not in item, "HYPOTHESIS_AS_OBSERVATION", key)
        extra = {"session", "quote"} if kind == "observation" else {"test"}
        needed = COMMON | ({"session"} if kind == "observation" else {"test"})
        require(needed <= set(item) <= COMMON | extra, "INVALID_UX_INPUT", key)
        require(
            type(item["version"]) is int
            and 1 <= item["version"] <= 9999
            and all(phrase(item[f], 240) for f in ("statement", "goal", "pain", "improvement"))
            and item["user"] in users
            and item["metric"] in metrics,
            "INVALID_UX_INPUT",
            key,
        )
        if kind == "hypothesis":
            require(phrase(item["test"], 240), "INVALID_UX_INPUT", key)
        else:
            require(item["session"] in sessions, "OBSERVATION_WITHOUT_SOURCE", key)
            if "quote" in item:
                require(phrase(item["quote"], 240), "INVALID_UX_INPUT", key)
                require(sessions[item["session"]]["method"] in SPOKEN, "QUOTE_WITHOUT_SPEAKER", key)
    screens = {}
    require(
        isinstance(flow["screens"], list) and 1 <= len(flow["screens"]) <= 12, "INVALID_UX_INPUT", "screens"
    )
    for item in flow["screens"]:
        item = own(item, "screens")
        key = item.get("id")
        require(
            named(key)
            and key not in screens
            and key != "done"
            and {"id", "title", "roles", "findings", "fields", "next"} <= set(item)
            and set(item) <= {"id", "title", "roles", "findings", "fields", "next", "intro", "help"}
            and phrase(item["title"], 80)
            and all(phrase(item[f], 240) for f in ("intro", "help") if f in item)
            and listed(item["roles"], roles, 1)
            and listed(item["findings"], findings)
            and named(item["next"])
            and isinstance(item["fields"], list)
            and len(item["fields"]) <= 12,
            "INVALID_UX_INPUT",
            str(key),
        )
        seen = set()
        fields = []
        for field in item["fields"]:
            field = own(field, key)
            kind = field.get("type")
            optional = {
                "text": {"min", "max"}, "number": {"min", "max"}, "select": {"options"}, "checkbox": set()
            }.get(kind)
            require(
                optional is not None
                and {"id", "label", "type", "required"} <= set(field)
                and set(field) <= {"id", "label", "type", "required", "hint", "error", "findings"} | optional
                and named(field["id"])
                and field["id"] not in seen
                and phrase(field["label"], 60)
                and type(field["required"]) is bool
                and all(phrase(field[f], 140) for f in ("hint", "error") if f in field)
                and listed(field.get("findings", []), findings)
                and all(type(field[f]) is int and abs(field[f]) <= 10**9 for f in ("min", "max") if f in field)
                and field.get("min", 0) <= field.get("max", 10**9)
                and (kind != "text" or 0 <= field.get("min", 0) and field.get("max", 1) >= 1)
                and (
                    kind != "select"
                    or isinstance(field.get("options"), list)
                    and 1 <= len(field["options"]) <= 30
                    and all(phrase(o, 60) for o in field["options"])
                    and len(set(field["options"])) == len(field["options"])
                ),
                "INVALID_UX_INPUT",
                f"{key}.{field.get('id')}",
            )
            seen.add(field["id"])
            fields.append(field)
        screens[key] = dict(item, fields=fields)
    done = flow["done"]
    require(
        isinstance(done, dict)
        and set(done) == {"title", "message"}
        and phrase(done["title"], 80)
        and phrase(done["message"], 240),
        "INVALID_UX_INPUT",
        "done",
    )
    require(flow["start"] in screens, "INVALID_REFERENCE", "start")
    chain = []
    step = flow["start"]
    while step != "done":
        require(step in screens and step not in chain, "INVALID_REFERENCE", str(step))
        chain.append(step)
        step = screens[step]["next"]
    require(set(chain) == set(screens), "UNREACHABLE_SCREEN", ", ".join(sorted(set(screens) - set(chain))))
    checks = table("checks", r"CK-[0-9]{2,3}")
    for key, item in checks.items():
        require(
            set(item) == {"id", "question", "findings", "screens", "metric"}
            and phrase(item["question"], 240)
            and listed(item["findings"], findings, 1)
            and listed(item["screens"], screens, 1)
            and item["metric"] in metrics,
            "INVALID_UX_INPUT",
            key,
        )
    for key in findings:
        on_screen = any(
            key in s["findings"] or any(key in f.get("findings", []) for f in s["fields"])
            for s in screens.values()
        )
        require(on_screen and any(key in c["findings"] for c in checks.values()), "UNMAPPED_FINDING", key)
    return {
        "subject": subject,
        "research": {"user_testing": research["user_testing"], "sessions": sessions},
        "roles": roles,
        "users": users,
        "metrics": metrics,
        "findings": findings,
        "screens": [screens[k] for k in chain],
        "start": flow["start"],
        "done": done,
        "checks": checks,
    }


def rule(field):
    """The first constraint that the prototype can violate to show an input error."""
    if field["required"]:
        return "required"
    if field["type"] == "number":
        return "whole number" + (" in range" if {"min", "max"} & set(field) else "")
    if field["type"] == "text" and ("max" in field or field.get("min")):
        return "length"
    return None


def routes(study):
    """Prove from the definition that each required route exists before building anything."""
    screens = study["screens"]
    complete = [r for r in study["roles"] if all(r in s["roles"] for s in screens)]
    require(complete, "PATH_MISSING", "normal_completion")
    errors = [
        {"screen": s["id"], "field": f["id"], "rule": rule(f)} for s in screens for f in s["fields"] if rule(f)
    ]
    require(errors, "PATH_MISSING", "input_error")
    denied = [{"screen": s["id"], "role": r} for s in screens for r in study["roles"] if r not in s["roles"]]
    require(denied, "PATH_MISSING", "permission_denied")
    return {
        "normal_completion": {"roles": complete, "screens": [s["id"] for s in screens]},
        "input_error": errors,
        "permission_denied": denied,
        "cancel_resume": [s["id"] for s in screens],
    }


def reference(study, key):
    return f"{key}@{study['findings'][key]['version']}"


def rationale(study, keys):
    """Label every statement as observed or assumed. Only observations may quote."""
    items = []
    for key in keys:
        finding = study["findings"][key]
        user = study["users"][finding["user"]]
        metric = study["metrics"][finding["metric"]]
        item = {
            "ref": reference(study, key),
            "kind": finding["kind"],
            "statement": finding["statement"],
            "user": user["name"],
            "goal": finding["goal"],
            "pain": finding["pain"],
            "improvement": finding["improvement"],
            "metric": f"{metric['name']}: {metric['measure']} (target {metric['target']})",
        }
        if finding["kind"] == "observation":
            session = study["research"]["sessions"][finding["session"]]
            method = session["method"].replace("_", " ")
            item["label"] = f"Observed fact ({session['id']}, {method}, {session['date']})"
            if "quote" in finding:
                item["quote"] = finding["quote"]
        else:
            item["label"] = "Hypothesis, not validated with users"
            item["test"] = finding["test"]
        items.append(item)
    return items


def linked(screen):
    return sorted({*screen["findings"], *(k for f in screen["fields"] for k in f.get("findings", []))})


def definition(study, paths):
    screens = []
    for screen in study["screens"]:
        item = {k: v for k, v in screen.items() if k != "findings"}
        item["fields"] = [{k: v for k, v in f.items() if k != "findings"} for f in screen["fields"]]
        item["rationale"] = rationale(study, linked(screen))
        screens.append(item)
    tested = study["research"]["user_testing"] == "conducted"
    return {
        "schema": SCREENS,
        "subject": study["subject"],
        "notices": [
            UNTESTED,
            "The business and every name on these screens are fictional.",
            "Earlier user research informs the observed facts below."
            if tested
            else "No user testing has been conducted. Every hypothesis below is unvalidated.",
            "Nothing entered here leaves this page.",
        ],
        "prototype_user_testing": "not_conducted",
        "roles": list(study["roles"].values()),
        "start": study["start"],
        "screens": screens,
        "done": study["done"],
        "paths": paths,
    }


def trace(study):
    """One row per finding: who, what for, where it hurts, the change and how to judge it."""
    rows = []
    for key, finding in study["findings"].items():
        rows.append(
            {
                "ref": reference(study, key),
                "kind": finding["kind"],
                "source": finding.get("session"),
                "validated_with_users": finding["kind"] == "observation",
                "user": finding["user"],
                "goal": finding["goal"],
                "pain": finding["pain"],
                "improvement": finding["improvement"],
                "metric": finding["metric"],
                "screens": [s["id"] for s in study["screens"] if key in linked(s)],
                "checks": [c["id"] for c in study["checks"].values() if key in c["findings"]],
            }
        )
    return rows


def evidence(study):
    """Bind screens, fields and check items to finding versions for selective refresh."""
    elements = []

    def add(ident, file, role, keys, **extra):
        elements.append(
            {"id": ident, "file": file, "role": role, "refs": [reference(study, k) for k in sorted(keys)], **extra}
        )

    for i, screen in enumerate(study["screens"]):
        add("screen-" + screen["id"], "index.html", "screen", linked(screen),
            selector=f'[data-screen="{screen["id"]}"]', pointer=f"screens.json#/screens/{i}",
            digest=digest(screen))
        for j, field in enumerate(screen["fields"]):
            add(f"field-{screen['id']}-{field['id']}", "index.html", "field",
                field.get("findings", []) or screen["findings"],
                selector=f"#field-{screen['id']}-{field['id']}",
                pointer=f"screens.json#/screens/{i}/fields/{j}")
    for i, check in enumerate(study["checks"].values()):
        add("check-" + check["id"], "checks.json", "check", check["findings"],
            pointer=f"checks.json#/items/{i}", screens=check["screens"])
    index = {}
    for item in elements:
        for ref in item["refs"]:
            index.setdefault(ref, []).append(item["id"])
    return {
        "schema": MAP,
        "kind": "ux-trial",
        "subject": {"id": study["subject"]["id"], "digest": digest(study["subject"])},
        "findings": {
            key: {"version": item["version"], "kind": item["kind"], "digest": digest(item)}
            for key, item in study["findings"].items()
        },
        "elements": elements,
        "refs": {ref: sorted(ids) for ref, ids in sorted(index.items())},
    }


def impact(study, current, earlier):
    """Name the screens and check items to revisit after a finding is corrected."""
    require(
        isinstance(earlier, dict)
        and earlier.get("schema") == MAP
        and earlier.get("kind") == "ux-trial"
        and isinstance(earlier.get("findings"), dict)
        and isinstance(earlier.get("elements"), list),
        "INVALID_PREVIOUS",
    )
    # An earlier output for another workflow or customer is never merged or compared.
    require(earlier.get("subject") == current["subject"], "SUBJECT_MISMATCH", status="denied")
    old, new = earlier["findings"], current["findings"]
    changed = []
    for key in sorted(old.keys() & new.keys()):
        if old[key]["digest"] != new[key]["digest"]:
            require(new[key]["version"] > old[key]["version"], "VERSION_REQUIRED", key)
            changed.append(key)
    removed, added = sorted(old.keys() - new.keys()), sorted(new.keys() - old.keys())
    touched = {*changed, *removed, *added}
    hit = {}
    for source in (earlier, current):
        for item in source["elements"]:
            if {ref.split("@")[0] for ref in item["refs"]} & touched:
                hit[item["id"]] = item["role"]
    names = {role: sorted(k for k, v in hit.items() if v == role) for role in ("screen", "field", "check")}
    before = {i["id"]: i.get("digest") for i in earlier["elements"] if i["role"] == "screen"}
    return {
        "subject": study["subject"]["id"],
        "changed": [
            {"id": k, "from": f"{k}@{old[k]['version']}", "to": f"{k}@{new[k]['version']}",
             "kind": [old[k]["kind"], new[k]["kind"]]}
            for k in changed
        ],
        "removed": [f"{k}@{old[k]['version']}" for k in removed],
        "added": [f"{k}@{new[k]['version']}" for k in added],
        "screens": names["screen"],
        "fields": names["field"],
        "checks": names["check"],
        "unchanged_screens": sorted(
            i["id"]
            for i in current["elements"]
            if i["role"] == "screen" and i["id"] not in hit and before.get(i["id"]) == i["digest"]
        ),
    }


def build(raw, previous=None):
    """Return every output file and the summary. No file or network access happens here."""
    study = parse(raw)
    paths = routes(study)
    screens = definition(study, paths)
    links = evidence(study)
    effect = impact(study, links, decode(previous)) if previous is not None else None
    recheck = set(effect["checks"]) if effect else set()
    items = [
        {
            **check,
            "findings": [reference(study, k) for k in check["findings"]],
            "status": "not_run",
            "recheck": "check-" + check["id"] in recheck,
        }
        for check in study["checks"].values()
    ]
    report = {
        "schema": CHECKS,
        "subject": study["subject"]["id"],
        "user_testing": study["research"]["user_testing"],
        "prototype_user_testing": "not_conducted",
        "statement": UNTESTED,
        "trace": trace(study),
        "paths": paths,
        "accessibility": [
            {"id": key, "check": text, "automated": "definition and page logic", "manual": "not_run"}
            for key, text in ACCESSIBILITY
        ],
        "items": items,
    }
    text = encoded(screens)
    page = PAGE.replace(
        "__PAYLOAD__", encoded(dict(screens, definition=digest(text))).decode().replace("<", r"\u003c")
    )
    files = {
        "index.html": page.encode(),
        "screens.json": text,
        "checks.json": encoded(report),
        "evidence.json": encoded(links),
    }
    if effect:
        files["impact.json"] = encoded(effect)
    files["manifest.json"] = encoded({k: digest(v) for k, v in files.items()})
    summary = {
        "subject": study["subject"]["id"],
        "user_testing": study["research"]["user_testing"],
        "prototype_user_testing": "not_conducted",
        "observations": sorted(reference(study, k) for k, f in study["findings"].items() if f["kind"] == "observation"),
        "hypotheses": sorted(reference(study, k) for k, f in study["findings"].items() if f["kind"] == "hypothesis"),
        "paths": {k: bool(v) for k, v in paths.items()},
        "files": list(files),
        "plaintext": True,
    }
    if effect:
        summary["impact"] = effect
    return files, summary


def write_new(directory, files):
    """Publish a complete private directory or nothing. Existing paths are never touched."""
    require(not os.path.lexists(directory), "DIRECTORY_NOT_EMPTY")
    with TemporaryDirectory(dir=directory.parent) as scratch:
        stage = Path(scratch) / "files"
        stage.mkdir(mode=0o700)
        for name, data in files.items():
            require(Path(name).name == name and name not in ("", ".", ".."), "INVALID_REFERENCE")
            fd = os.open(stage / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
        require(not os.path.lexists(directory), "DIRECTORY_NOT_EMPTY")
        stage.rename(directory)


def ux_trial(args):
    raw = read_local(args.input.parent, args.input.name, 2_000_000)
    previous = read_local(args.previous, "evidence.json", 2_000_000) if args.previous else None
    files, summary = build(raw, previous)
    write_new(args.out, files)
    return summary


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Workflow prototype</title>
<style>
*{box-sizing:border-box}body{margin:auto;max-width:980px;padding:3vw;background:#f3f5f0;color:#132f39;font:17px/1.5 system-ui}
header{border-top:5px solid #087269;padding-top:12px}h1{font-size:30px;line-height:1.2;margin:8px 0}h2{font-size:20px;margin:0 0 10px}
section,main{background:#fff;border-radius:10px;padding:22px;margin-top:18px}#banner{border:2px solid #132f39;border-radius:8px;padding:10px 14px;background:#fff}
label{display:block;font-weight:600;margin-top:14px}.check label{display:inline;font-weight:400}
input[type=text],select,textarea{display:block;width:100%;font:inherit;color:inherit;border:1px solid #5d7a76;border-radius:4px;padding:8px;margin-top:4px}
[aria-invalid=true]{border:3px double #8a1f11!important}.error{font-weight:600;margin:4px 0 0}.error::before{content:"Error: "}
button{font:inherit;color:#fff;background:#08675f;border:1px solid #08675f;border-radius:4px;padding:8px 14px;margin:16px 8px 0 0;cursor:pointer}
button.plain{background:#fff;color:#132f39;border-color:#5d7a76}:focus-visible{outline:3px solid #b45309;outline-offset:2px}
#errors:not(:empty){border:2px solid #8a1f11;border-radius:6px;padding:8px 14px;margin:12px 0}
.hint,small{color:#35524d;font-size:15px}textarea{min-height:9em;font-family:ui-monospace,monospace;font-size:14px}
dl{display:grid;grid-template-columns:max-content 1fr;gap:4px 16px}dt{font-weight:600}dd{margin:0}
blockquote{margin:6px 0;padding-left:12px;border-left:4px solid #45978c}.kind{font-weight:600}
</style></head><body>
<header><small id="edition"></small>
<div id="banner" role="note" aria-label="Status of this prototype"><ul id="notices"></ul></div>
<p><label for="role">Acting role (simulated, no sign-in)</label><select id="role"></select></p></header>
<main id="app" aria-labelledby="heading"></main>
<p id="live" role="status" aria-live="polite"></p>
<section aria-labelledby="h-why"><h2 id="h-why">Why this screen looks this way</h2><div id="why"></div></section>
<section aria-labelledby="h-record"><h2 id="h-record">Session record</h2>
<dl id="summary"></dl>
<p><button type="button" id="export" class="plain">Show session record</button> <a id="download" download="ux-session.json" hidden>Download ux-session.json</a></p>
<p><label for="record">Record (stays on this device)</label><textarea id="record" readonly></textarea></p></section>
<section aria-labelledby="h-edit"><h2 id="h-edit">Try an edited definition</h2>
<p class="hint" id="edit-hint">Edit screens.json in any text editor and load it here. The file is read locally and never uploaded.</p>
<p><label for="load">Load screens.json</label><input type="file" id="load" accept="application/json,.json" aria-describedby="edit-hint edit-state"></p>
<p id="edit-state" role="alert"></p></section>
<script type="application/json" id="data">__PAYLOAD__</script>
<script>
"use strict";
/*core:start*/
const Core=(()=>{
const NAME=/^[a-z][a-z0-9-]{0,30}$/;
const text=(v,limit)=>typeof v==="string"&&v.trim().length>0&&v.length<=limit;
// Research rows are flat records. Reordering JSON keys does not change a finding.
function sameFindings(rows,expected){
 return Array.isArray(rows)&&rows.length===expected.length&&rows.every((row,i)=>
  row&&typeof row==="object"&&Object.keys(row).length===Object.keys(expected[i]).length&&
  Object.entries(expected[i]).every(([key,value])=>row[key]===value));
}
// A hand-edited definition is data only. Reject anything the screens cannot show safely.
function check(def,original){
 if(!def||typeof def!=="object"||!Array.isArray(def.roles)||!Array.isArray(def.screens)||!def.done)return"The file is not a screen definition.";
 if(!def.subject||def.subject.fictional!==true||Object.keys(def.subject).length!==4||
    ["id","organization","name","fictional"].some(k=>def.subject[k]!==original.subject[k]))
  return"Use the same fictional workflow and organization as this prototype.";
 if(def.schema!==original.schema||def.prototype_user_testing!=="not_conducted"||
    JSON.stringify(def.notices)!==JSON.stringify(original.notices))
  return"Keep the original schema and research notices.";
 const foreign=item=>item&&"subject" in Object(item)&&item.subject!==original.subject.id;
 if(def.roles.some(foreign)||foreign(def.done))return"Material belongs to another workflow.";
 if(!def.roles.length||!def.roles.every(r=>r&&NAME.test(r.id)&&text(r.label,40)))return"Every role needs an id and a label.";
 if(!def.screens.length||def.screens.length>12)return"Use between 1 and 12 screens.";
 const ids=new Set(),roles=new Set(def.roles.map(r=>r.id));
 for(const s of def.screens){
  if(!s||!NAME.test(s.id)||ids.has(s.id)||s.id==="done")return"Every screen needs a unique id.";
  if(foreign(s))return"Material belongs to another workflow.";
  const originalScreen=original.screens.find(item=>item.id===s.id);
  if(!sameFindings(s.rationale??[],originalScreen?.rationale??[]))
   return"Change research findings in the study and rebuild the prototype.";
  ids.add(s.id);
  if(!text(s.title,80))return"Screen "+s.id+" needs a title.";
  if(!Array.isArray(s.roles)||!s.roles.length||!s.roles.every(r=>roles.has(r)))return"Screen "+s.id+" names an unknown role.";
  if(!Array.isArray(s.fields)||s.fields.length>12)return"Screen "+s.id+" needs a list of at most 12 fields.";
  const seen=new Set();
  for(const f of s.fields){
   if(!f||!NAME.test(f.id)||seen.has(f.id))return"Screen "+s.id+" has a field without a unique id.";
   if(foreign(f))return"Material belongs to another workflow.";
   seen.add(f.id);
   if(!text(f.label,60))return"Field "+s.id+"."+f.id+" needs a label.";
   if(!["text","number","select","checkbox"].includes(f.type))return"Field "+s.id+"."+f.id+" has an unknown type.";
   if(f.type==="select"&&!(Array.isArray(f.options)&&f.options.length&&f.options.every(o=>text(o,60))))return"Field "+s.id+"."+f.id+" needs options.";
   for(const k of ["min","max"])if(k in f&&!Number.isSafeInteger(f[k]))return"Field "+s.id+"."+f.id+" has an invalid "+k+".";
  }
 }
 const seen=new Set();let step=def.start;
 while(step!=="done"){
  const s=def.screens.find(x=>x.id===step);
  if(!s||seen.has(step))return"The steps must lead from the start to done without a loop.";
  seen.add(step);step=s.next;
 }
 if(seen.size!==def.screens.length)return"Every screen must be on the way from the start to done.";
 if(!text(def.done.title,80)||!text(def.done.message,240))return"The final screen needs a title and a message.";
 return null;
}
const screenOf=(def,id)=>def.screens.find(s=>s.id===id);
const before=(def,id)=>def.screens.find(s=>s.next===id)??null;
const note=(s,now,type,detail)=>({...s,events:[...s.events,{t:now-s.started,type,screen:s.screen,role:s.role,...detail}]});
function enter(def,s,now){
 const allowed=screenOf(def,s.screen).roles.includes(s.role);
 s={...s,mode:allowed?"active":"denied",errors:{},focus:"heading",announce:""};
 return allowed?s:note(s,now,"denied",{});
}
function start(def,now){
 return note(enter(def,{role:def.roles[0].id,screen:def.start,mode:"active",values:{},errors:{},events:[],started:now,focus:"heading",announce:""},now),now,"start",{});
}
function validate(screen,values){
 const errors={};
 for(const f of screen.fields){
  const v=values[f.id],empty=f.type==="checkbox"?v!==true:v===undefined||String(v).trim()==="";
  let problem=null;
  if(empty){if(f.required)problem=f.type==="checkbox"?"Confirm: "+f.label+".":f.type==="select"?"Choose "+f.label+".":"Enter "+f.label+"."}
  else if(f.type==="number"){
   const t=String(v).trim();
   if(!/^-?[0-9]{1,12}$/.test(t))problem=f.label+" must be a whole number.";
   else if(("min" in f&&Number(t)<f.min)||("max" in f&&Number(t)>f.max))
    problem=f.label+" must be "+("min" in f&&"max" in f?"between "+f.min+" and "+f.max:"min" in f?f.min+" or more":f.max+" or less")+".";
  }else if(f.type==="text"){
   const n=String(v).trim().length;
   if("max" in f&&n>f.max)problem=f.label+" must be "+f.max+" characters or fewer.";
   else if("min" in f&&n<f.min)problem=f.label+" must be at least "+f.min+" characters.";
  }else if(f.type==="select"&&!f.options.includes(v))problem="Choose "+f.label+".";
  if(problem)errors[f.id]=problem===("Enter "+f.label+".")&&f.error?f.error:problem;
 }
 return errors;
}
const fieldId=(screen,field)=>"field-"+screen+"-"+field;
// Every transition is explicit so that the same routes can be replayed and checked.
function reduce(def,s,ev,now){
 const screen=screenOf(def,s.screen);
 switch(ev.type){
 case"input":return s.mode==="active"?{...s,values:{...s.values,[s.screen]:{...s.values[s.screen],[ev.field]:ev.value}}}:s;
 case"role":{
  if(s.mode==="done"||!def.roles.some(r=>r.id===ev.role)||ev.role===s.role)return s;
  s=note({...s,role:ev.role},now,"role",{});
  return s.mode==="active"||s.mode==="denied"?{...enter(def,s,now),focus:"role"}:s;
 }
 case"next":{
  if(s.mode!=="active")return s;
  const errors=validate(screen,s.values[s.screen]??{}),bad=Object.keys(errors);
  if(bad.length)return note({...s,errors,focus:fieldId(s.screen,bad[0]),announce:""},now,"input_error",{fields:bad});
  if(screen.next==="done")return note({...s,mode:"done",errors:{},focus:"heading",announce:""},now,"complete",{});
  return enter(def,note({...s,screen:screen.next},now,"advance",{}),now);
 }
 case"back":{
  const prev=before(def,s.screen);
  if(!prev||(s.mode!=="active"&&s.mode!=="denied"))return s;
  return enter(def,note({...s,screen:prev.id},now,"back",{}),now);
 }
 case"lost":
  if(s.mode!=="active")return s;
  return note({...s,focus:"help",announce:screen.help??"Fill in the fields marked required, then choose Continue. Choose Cancel to stop and keep a draft."},now,"hesitation",{});
 case"cancel":
  if(s.mode!=="active"&&s.mode!=="denied")return s;
  return{...s,held:s.mode,mode:"confirm",focus:"action-keep",announce:""};
 case"keep":
  if(s.mode!=="confirm")return s;
  if(screen.roles.includes(s.role)!==(s.held==="active"))return enter(def,s,now);
  return{...s,mode:s.held,focus:"heading"};
 case"confirm":
  if(s.mode!=="confirm")return s;
  return note({...s,mode:"cancelled",focus:"heading",announce:"Cancelled. Your draft is kept until this page is closed."},now,"cancel",{});
 case"resume":
  if(s.mode!=="cancelled")return s;
  return{...enter(def,note(s,now,"resume",{}),now),announce:"Draft restored."};
 case"restart":
  if(s.mode!=="cancelled"&&s.mode!=="done")return s;
  return enter(def,note({...s,screen:def.start,values:{}},now,"restart",{}),now);
 }
 return s;
}
function summary(s,now){
 const count=(...types)=>s.events.filter(e=>types.includes(e.type)).length;
 return{completed:count("complete"),hesitations:count("hesitation","input_error"),rework:count("back","resume","restart"),
  input_errors:count("input_error"),permission_denied:count("denied"),cancelled:count("cancel"),duration_ms:now-s.started};
}
function record(def,s,now){
 return{schema:"nexusmith.ux-session/1",subject:def.subject?.id??null,definition:def.definition??"edited-locally",
  prototype_user_testing:"not_conducted",participant:"rehearsal",
  note:"Rehearsal on an untested prototype. Not evidence of user behaviour. Entered values are not recorded.",
  summary:summary(s,now),events:s.events};
}
// The screen as plain data. Each field carries its label, description and error links.
function view(def,s){
 const screen=screenOf(def,s.screen),index=def.screens.indexOf(screen)+1,prev=before(def,s.screen);
 const roleLabel=id=>def.roles.find(r=>r.id===id)?.label??id;
 const base={mode:s.mode,screen:s.screen,role:s.role,focus:s.focus,announce:s.announce,fields:[],errors:[],entries:[],
  progress:"Step "+index+" of "+def.screens.length,rationale:screen.rationale??[],help:null};
 const action=(id,label,type,primary=false)=>({id:"action-"+id,label,event:{type},primary});
 if(s.mode==="done"){
  for(const sc of def.screens)for(const f of sc.fields){
   const v=(s.values[sc.id]??{})[f.id];
   base.entries.push({label:f.label,value:f.type==="checkbox"?(v===true?"Yes":"No"):v===undefined||v===""?"Not entered":String(v)});
  }
  return{...base,heading:def.done.title,body:def.done.message,progress:"Completed",actions:[action("restart","Start a new session","restart",true)]};
 }
 if(s.mode==="cancelled")return{...base,heading:"Cancelled",body:"Nothing was submitted. Your draft is kept until this page is closed.",
  actions:[action("resume","Resume draft","resume",true),action("restart","Discard and start over","restart")]};
 if(s.mode==="confirm")return{...base,heading:"Cancel this task?",body:"Your entries are kept as a draft. You can resume or discard them next.",
  actions:[action("keep","Keep working","keep",true),action("confirm","Cancel and keep draft","confirm")]};
 if(s.mode==="denied")return{...base,heading:"You do not have permission for this step",
  body:"\u201c"+screen.title+"\u201d is for: "+screen.roles.map(roleLabel).join(", ")+". You are acting as "+roleLabel(s.role)+". Change the acting role above, go back, or cancel. Entries so far are kept.",
  actions:[...(prev?[action("back","Back","back",true)]:[]),action("cancel","Cancel","cancel")]};
 const values=s.values[s.screen]??{};
 for(const f of screen.fields){
  const id=fieldId(s.screen,f.id),error=s.errors[f.id]??null,hints=[];
  if(f.hint)hints.push(f.hint);
  if(f.type==="number"&&("min" in f||"max" in f))hints.push("Whole number"+("min" in f?" from "+f.min:"")+("max" in f?" up to "+f.max:"")+".");
  if(f.type==="text"&&"max" in f)hints.push("Up to "+f.max+" characters.");
  base.fields.push({id,key:f.id,type:f.type,label:f.label+(f.required?" (required)":" (optional)"),required:f.required,options:f.options??[],
   value:values[f.id]??(f.type==="checkbox"?false:""),hint:hints.join(" ")||null,hintId:hints.length?id+"-hint":null,error,errorId:error?id+"-error":null,
   describedby:[hints.length?id+"-hint":null,error?id+"-error":null].filter(Boolean).join(" ")||null});
  if(error)base.errors.push({field:id,text:error});
 }
 const last=screen.next==="done";
 return{...base,heading:screen.title,body:screen.intro??null,help:s.focus==="help"?s.announce:null,
  actions:[action("next",last?"Submit":"Continue","next",true),...(prev?[action("back","Back","back")]:[]),action("cancel","Cancel","cancel"),action("lost","I am not sure what to do","lost")]};
}
return{check,start,reduce,view,summary,record,validate};
})();
/*core:end*/
if(typeof document!=="undefined"){
const original=JSON.parse(document.getElementById("data").textContent);
let def=original,state=Core.start(def,Date.now()),link=null;
const el=id=>document.getElementById(id);
function add(parent,tag,text,attrs){const n=document.createElement(tag);if(text!=null)n.textContent=text;for(const k in attrs||{})if(attrs[k]!=null)n.setAttribute(k,attrs[k]);parent.append(n);return n}
function clearRecord(){
 if(link)URL.revokeObjectURL(link);
 link=null;el("download").hidden=true;el("download").removeAttribute("href");el("record").value="";
}
function send(event){clearRecord();state=Core.reduce(def,state,event,Date.now());if(event.type!=="input")render()}
function setup(){
 el("edition").textContent="NEXUSMITH / WORKFLOW PROTOTYPE / "+(def.subject?.name??"Edited definition")+" / "+(def.subject?.organization??"");
 el("notices").replaceChildren();for(const text of def.notices??["This prototype has not been tested with users."])add(el("notices"),"li",text);
 el("role").replaceChildren();for(const r of def.roles)add(el("role"),"option",r.label,{value:r.id});
}
function render(){
 const v=Core.view(def,state),app=el("app");app.replaceChildren();app.setAttribute("data-screen",v.screen);app.setAttribute("data-mode",v.mode);
 el("role").value=v.role;el("role").disabled=v.mode==="done";
 add(app,"p",v.progress,{class:"hint"});
 add(app,"h1",v.heading,{id:"heading",tabindex:"-1"});
 if(v.body)add(app,"p",v.body);
 const errors=add(app,"div",null,{id:"errors",role:"alert"});
 if(v.errors.length){
  add(errors,"p",v.errors.length===1?"There is 1 problem to fix.":"There are "+v.errors.length+" problems to fix.");
  const list=add(errors,"ul",null);
  for(const e of v.errors)add(add(list,"li",null),"a",e.text,{href:"#"+e.field});
 }
 const form=add(app,"form",null,{novalidate:""});form.onsubmit=e=>{e.preventDefault();send({type:"next"})};
 for(const f of v.fields){
  const common={id:f.id,"aria-describedby":f.describedby,"aria-invalid":f.error?"true":null,"aria-required":f.required?"true":null};
  let control;
  if(f.type==="checkbox"){
   const wrap=add(form,"p",null,{class:"check"});
   control=add(wrap,"input",null,{...common,type:"checkbox"});control.checked=f.value===true;
   wrap.append(" ");add(wrap,"label",f.label,{for:f.id});
   control.onchange=()=>send({type:"input",field:f.key,value:control.checked});
   if(f.hint)add(form,"p",f.hint,{id:f.hintId,class:"hint"});
  }else{
   add(form,"label",f.label,{for:f.id});
   if(f.hint)add(form,"p",f.hint,{id:f.hintId,class:"hint"});
   if(f.type==="select"){
    control=add(form,"select",null,common);add(control,"option","Choose an option",{value:""});
    for(const o of f.options)add(control,"option",o,{value:o});
   }else control=add(form,"input",null,{...common,type:"text",inputmode:f.type==="number"?"numeric":null,autocomplete:"off"});
   control.value=f.value;
   control.oninput=()=>send({type:"input",field:f.key,value:control.value});
  }
  if(f.error)add(form,"p",f.error,{id:f.errorId,class:"error"});
 }
 if(v.help)add(form,"p",v.help,{id:"help",tabindex:"-1"});
 for(const a of v.actions){
  const button=add(form,"button",a.label,{id:a.id,type:a.event.type==="next"?"submit":"button",class:a.primary?null:"plain"});
  if(a.event.type!=="next")button.onclick=()=>send(a.event);
 }
 if(v.entries.length){
  const list=add(app,"dl",null);
  for(const e of v.entries){add(list,"dt",e.label);add(list,"dd",e.value)}
 }
 el("live").textContent=v.announce;
 const why=el("why");why.replaceChildren();
 if(!v.rationale.length)add(why,"p","No finding is linked to this screen.");
 for(const r of v.rationale){
  const item=add(why,"article",null);
  add(item,"p",r.label+" \u2014 "+r.ref,{class:"kind"});
  add(item,"p",r.statement);
  if(r.quote)add(item,"blockquote","\u201c"+r.quote+"\u201d");
  const list=add(item,"dl",null);
  for(const [k,t] of [["user","User"],["goal","Goal"],["pain","Current difficulty"],["improvement","Proposed change"],["metric","Measure"],["test","How to validate"]])
   if(r[k]){add(list,"dt",t);add(list,"dd",r[k])}
 }
 const s=Core.summary(state,Date.now()),sum=el("summary");sum.replaceChildren();
 for(const [k,t] of [["completed","Completed tasks"],["hesitations","Hesitations (help requests and input errors)"],["rework","Rework (back, resume, start over)"],["permission_denied","Permission refusals"],["cancelled","Cancellations"]]){add(sum,"dt",t);add(sum,"dd",String(s[k]))}
 (el(v.focus)??el("heading")).focus();
}
el("role").onchange=()=>send({type:"role",role:el("role").value});
document.addEventListener("keydown",e=>{
 if(e.key!=="Escape")return;
 if(state.mode==="confirm")send({type:"keep"});else if(state.mode==="active"||state.mode==="denied")send({type:"cancel"});
});
el("export").onclick=()=>{
 el("record").value=JSON.stringify(Core.record(def,state,Date.now()),null,2);
 if(link)URL.revokeObjectURL(link);
 link=URL.createObjectURL(new Blob([el("record").value],{type:"application/json"}));
 el("download").href=link;el("download").hidden=false;el("record").focus();
};
el("load").onchange=()=>{
 const file=el("load").files[0];if(!file)return;
 if(file.size>2000000){el("edit-state").textContent="The file is too large.";return}
 const reader=new FileReader();
 reader.onload=()=>{
  let next;try{next=JSON.parse(reader.result)}catch{el("edit-state").textContent="The file is not valid JSON.";return}
  const problem=Core.check(next,original);
  if(problem){el("edit-state").textContent=problem+" The current definition is unchanged.";return}
  clearRecord();delete next.definition;def=next;state=Core.start(def,Date.now());setup();render();
  el("edit-state").textContent="Loaded the edited definition. Records now say it was edited locally.";
 };
 reader.readAsText(file);
};
setup();render();
}
</script></body></html>
"""
