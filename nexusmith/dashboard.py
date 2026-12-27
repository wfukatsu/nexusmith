"""Export a standalone decision dashboard. Trials on the page never reach the ledger."""

import re
from copy import deepcopy
from fractions import Fraction
from html import escape
from pathlib import Path

from .brief import (
    RATIO_UNITS,
    compute,
    decode,
    digest,
    display,
    encoded,
    numeric,
    phrase,
    require,
)
from .changes import result
from .contracts import DECIMAL
from .workspace import Workspace, read_local

SCHEMA = "nexusmith.dashboard/1"
REQUEST = "nexusmith.dashboard.request/1"
MAP = "nexusmith.evidence-map/1"
SCENARIOS = {"base": "Base", "downside": "Downside", "upside": "Upside"}
INDICATORS = {
    "payback": ("Payback period", r"payback"),
    "tco": ("TCO", r"\btco\b|total cost of ownership"),
    "roi": ("ROI", r"\broi\b|return on investment"),
    "npv": ("NPV", r"\bnpv\b|net present value"),
}
SERIES = r"Y([0-9]+) cumulative net"
MARKS = {"pass": "\u2713 Pass", "fail": "\u2717 Fail", "unknown": "? Undetermined"}
MISSING = "Not modelled"
WITHHELD = "Withheld for this audience"


def configure(commands):
    p = commands.add_parser(
        "dashboard", help="Export, check or route a trial from the local decision dashboard"
    )
    p.add_argument("project", type=Path)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path, help="New directory for the standalone dashboard")
    group.add_argument("--check", type=Path, help="Compare an exported dashboard with the ledger")
    group.add_argument(
        "--propose", type=Path, help="Preview a change request saved from the dashboard for approval"
    )
    p.add_argument("--scenarios", type=Path, help="Downside and upside input assumptions")
    p.add_argument("--audience", choices=("internal", "customer"), help="Viewer of the dashboard")
    p.set_defaults(handler=dashboard)


def stamp(state):
    """Bind a screen to the exact ledger rows and sources it was drawn from."""
    return digest(
        [state["project_uid"], state["content_rev"], state["versions"], digest(state["sources"])]
    )


def scenario_inputs(spec, raw):
    """Scenario values are hypothetical inputs. They never replace a ledger row."""
    require(isinstance(raw, dict) and raw.keys() <= {"downside", "upside"}, "INVALID_SCENARIOS")
    for name, item in raw.items():
        require(
            isinstance(item, dict)
            and {"inputs"} <= item.keys() <= {"inputs", "note"}
            and isinstance(item["inputs"], dict)
            and 1 <= len(item["inputs"]) <= 300
            and ("note" not in item or phrase(item["note"], 140)),
            "INVALID_SCENARIOS",
            name,
        )
        for key, entry in item["inputs"].items():
            node = spec["nodes"].get(key)
            require(isinstance(node, dict) and "op" not in node, "INVALID_REFERENCE", key)
            require(
                isinstance(entry, dict) and set(entry) == {"value", "basis"} and phrase(entry["basis"], 140),
                "INVALID_SCENARIOS",
                key,
            )
            numeric(entry["value"], key)
    return raw


def variants(state, definition):
    """Every scenario is evaluated by the same exact calculation as the ledger."""
    cases = {}
    for name in SCENARIOS:
        item = definition.get(name)
        if name == "base":
            report = result(state)
        else:
            spec = deepcopy(state["brief"])
            for key, entry in (item or {"inputs": {}})["inputs"].items():
                spec["nodes"][key]["value"] = entry["value"]
            report = compute(spec, state["versions"])
        cases[name] = {"report": report, "item": item or {"inputs": {}}, "defined": name == "base" or bool(item)}
    return cases


def indicators(spec, rows):
    """Name the headline measures only when the project's own model contains them."""
    found = []
    ordered = [*spec["metrics"], *(k for k in rows if k not in spec["metrics"])]
    for kind, (title, pattern) in INDICATORS.items():
        key = next(
            (
                k
                for k in ordered
                if k in rows and rows[k]["type"] != "criterion" and re.search(pattern, rows[k]["label"], re.IGNORECASE)
            ),
            None,
        )
        entry = {"kind": kind, "title": title, "key": key, "series": []}
        if kind == "payback" and not key:
            # Year-end cash-flow models carry no payback row. Read it from the
            # cumulative net rows they already calculate, without new arithmetic.
            years = {int(m[1]): k for k, r in rows.items() if (m := re.fullmatch(SERIES, r["label"]))}
            entry["series"] = [[year, years[year]] for year in sorted(years)]
        found.append(entry)
    return found


def payback(series, exact):
    for year, key in series:
        if exact[key] is None:
            return "Unverified"
        if Fraction(exact[key]) >= 0:
            return f"Year {year} (year-end)"
    return f"Not recovered within {series[-1][0]} years"


def leaves(key, rows):
    pending, seen, found = [key], set(), []
    while pending:
        item = pending.pop()
        if item in seen:
            continue
        seen.add(item)
        if "op" in rows[item]:
            pending.extend(rows[item]["inputs"])
        else:
            found.append(rows[item]["ref"])
    return sorted(found)


def model(state, definition, audience):
    spec = state["brief"]
    cases = variants(state, definition)
    base = cases["base"]["report"]
    private = set()
    if audience == "customer":
        # An imported original can narrow the scope of an existing, otherwise public ledger row.
        private = {key for item in state.get("imports", {}).values() if item.get("scope") != "customer"
                   for key in item["bindings"].values()}
        for key, row in base["rows"].items():
            # compute emits parents before their dependants.
            if row["scope"] != "customer" or private.intersection(row.get("inputs", [])):
                private.add(key)
    keys = [k for k in base["rows"] if k not in private]
    shown = set(keys)
    withheld = len(base["rows"]) - len(keys)
    # Customer rows never depend on internal ones, so the visible graph is closed.
    open_text = audience == "internal" or spec.get("scope", "internal") == "customer"
    bundle = state.get("bundle") or {}
    synced = bundle.get("rev") == state["content_rev"] and "estimate.xlsx" in bundle.get("hashes", {})
    cells = {k: f"estimate.xlsx#Cost!C{i}" for i, k in enumerate(base["rows"], 2)} if synced else {}
    rows = {}
    for key in keys:
        row = base["rows"][key]
        require(set(row.get("inputs", [])) <= shown, "SCOPE_DENIED", key, "denied")
        item = {f: row[f] for f in ("label", "unit", "type", "ref", "tax")}
        if "op" in row:
            item.update(op=row["op"], inputs=row["inputs"])
        else:
            item["source"] = row["source"]
        if key in cells:
            item["cell"] = cells[key]
        rows[key] = item
    marks = indicators(spec, rows)
    scenarios = {}
    for name, case in cases.items():
        report = case["report"]
        exact = {k: report["rows"][k]["exact"] for k in keys}
        item = {
            "label": SCENARIOS[name],
            "defined": case["defined"],
            "inputs": {k: report["rows"][k]["value"] for k in keys if "op" not in rows[k]},
            "basis": {k: v["basis"] for k, v in case["item"]["inputs"].items() if k in shown},
            "exact": exact,
            "display": {k: report["rows"][k]["display"] for k in keys},
            "criteria": {k: v for k, v in report["criteria"].items() if k in shown},
            "verdict": None if withheld else report["verdict"],
            "indicators": {
                m["kind"]: (
                    report["rows"][m["key"]]["display"]
                    if m["key"]
                    else payback(m["series"], exact)
                    if m["series"]
                    else MISSING
                )
                for m in marks
            },
        }
        if open_text and not withheld:
            item["recommendation"] = report["recommendation"]
        if open_text and "note" in case["item"] and not private.intersection(case["item"]["inputs"]):
            item["note"] = case["item"]["note"]
        scenarios[name] = item
    return {
        "schema": SCHEMA,
        "title": spec["title"] if open_text else "Decision dashboard",
        "question": spec["question"] if open_text else "",
        "project": state["project_uid"],
        "revision": state["content_rev"],
        "stamp": stamp(state),
        "audience": audience,
        "withheld": withheld,
        "ranking": bool(base.get("ranking")),
        "order": keys,
        "rows": rows,
        "metrics": [k for k in spec["metrics"] if k in shown],
        "indicators": marks,
        "ratios": sorted(RATIO_UNITS),
        "scenarios": scenarios,
    }


def difference(new, old, unit):
    """State the direction in words and symbols so that it never depends on colour."""
    if new is None or old is None:
        return "Not comparable"
    if not isinstance(new, Fraction):
        return "= No change" if new == old else "Changed"
    delta = new - old
    if not delta:
        return "= No change"
    amount = display(abs(delta), unit)
    if unit in RATIO_UNITS:
        amount = amount.replace("%", " pt")
    return ("\u25b2 +" if delta > 0 else "\u25bc \u2212") + amount + (" higher" if delta > 0 else " lower")


def headline_label(title, label):
    return title if title.lower() == label.lower() else f"{title} \u2014 {label}"


def comparison(data):
    """A plain table of ledger-exact scenario results, readable without scripts."""
    cases = data["scenarios"]
    lines = []

    def line(ident, title, unit, refs, values, deltas):
        cells = [f'<th scope="row">{escape(title)}</th>', f"<td>{escape(unit)}</td>"]
        for name in SCENARIOS:
            cells.append(f"<td>{escape(values[name])}</td>")
            if name != "base":
                cells.append(f"<td>{escape(deltas[name])}</td>")
        cells.append(f"<td>{escape(', '.join(refs))}</td>")
        lines.append(f'<tr id="compare-{escape(ident)}">{"".join(cells)}</tr>')

    def numbers(key):
        values = {n: cases[n]["exact"][key] for n in SCENARIOS}
        parsed = {n: v if v is None or type(v) is bool else Fraction(v) for n, v in values.items()}
        unit = data["rows"][key]["unit"]
        return {n: difference(parsed[n], parsed["base"], unit) for n in SCENARIOS}

    headline = set()
    for mark in data["indicators"]:
        values = {n: cases[n]["indicators"][mark["kind"]] for n in SCENARIOS}
        key = mark["key"]
        if key:
            headline.add(key)
            row = data["rows"][key]
            line(mark["kind"], headline_label(mark["title"], row["label"]), row["unit"], [row["ref"]], values, numbers(key))
        else:
            refs = [data["rows"][k]["ref"] for _, k in mark["series"]]
            deltas = {n: "= No change" if values[n] == values["base"] else "Changed" for n in SCENARIOS}
            if not refs:
                deltas = dict.fromkeys(SCENARIOS, "Not comparable")
            line(mark["kind"], mark["title"], "year" if refs else "", refs, values, deltas)
    for key in data["metrics"]:
        if key not in headline:
            row = data["rows"][key]
            values = {n: cases[n]["display"][key] for n in SCENARIOS}
            line(key, row["label"], row["unit"], [row["ref"]], values, numbers(key))
    for key in cases["base"]["criteria"]:
        row = data["rows"][key]
        values = {n: MARKS[cases[n]["criteria"][key]] for n in SCENARIOS}
        deltas = {n: "= No change" if values[n] == values["base"] else "Changed" for n in SCENARIOS}
        line(key, f"Criterion \u2014 {row['label']}", "verdict", [row["ref"]], values, deltas)
    values = {n: MARKS[cases[n]["verdict"]] if cases[n]["verdict"] else WITHHELD for n in SCENARIOS}
    deltas = {n: "= No change" if values[n] == values["base"] else "Changed" for n in SCENARIOS}
    line("verdict", "Decision", "verdict", [data["rows"][k]["ref"] for k in cases["base"]["criteria"]], values, deltas)
    return "\n".join(lines)


def evidence(data, definition):
    """Map each rendered element to ledger references for a later selective refresh."""
    rows = data["rows"]
    elements = []

    def add(ident, role, refs, inputs=(), **extra):
        elements.append({"id": ident, "file": "index.html", "selector": "#" + ident, "role": role,
                         "refs": sorted(refs), "inputs": sorted(set(inputs)), **extra})

    for key in data["order"]:
        row = rows[key]
        extra = {"cell": row["cell"]} if "cell" in row else {}
        if "op" in row:
            add("result-" + key, "output", [row["ref"]], leaves(key, rows), **extra)
        else:
            add("input-" + key, "control", [row["ref"]], **extra)
    criteria = list(data["scenarios"]["base"]["criteria"])
    for mark in data["indicators"]:
        keys = [mark["key"]] if mark["key"] else [k for _, k in mark["series"]]
        inputs = [ref for k in keys for ref in leaves(k, rows)]
        for prefix in ("indicator-", "compare-"):
            add(prefix + mark["kind"], "output", [rows[k]["ref"] for k in keys], inputs)
    for key in [k for k in data["metrics"] if k not in {m["key"] for m in data["indicators"]}] + criteria:
        add("compare-" + key, "output", [rows[key]["ref"]], leaves(key, rows))
    decision = [ref for k in criteria for ref in leaves(k, rows)]
    for ident in ("verdict", "compare-verdict"):
        add(ident, "output", [rows[k]["ref"] for k in criteria], decision)
    for name in ("downside", "upside"):
        keys = sorted(data["scenarios"][name]["basis"])
        if keys:
            add("scenario-" + name, "scenario", [rows[k]["ref"] for k in keys], source="scenarios")
    index = {}
    for item in elements:
        for ref in {*item["refs"], *item["inputs"]}:
            index.setdefault(ref, []).append(item["id"])
    return {
        "schema": MAP,
        "kind": "dashboard",
        "project": data["project"],
        "revision": data["revision"],
        "stamp": data["stamp"],
        "audience": data["audience"],
        "sources": {"scenarios": digest(definition) if definition else None},
        "elements": elements,
        "refs": {ref: sorted(ids) for ref, ids in sorted(index.items())},
    }


def build(state, definition=None, audience=None):
    """Return every output file. Reading the state is the only project access."""
    audience = audience or state.get("audience", "internal")
    require(audience in ("internal", "customer"))
    definition = scenario_inputs(state["brief"], definition or {})
    data = model(state, definition, audience)
    parts = {
        "__PAYLOAD__": encoded(data).decode().replace("<", r"\u003c"),
        "__COMPARISON__": comparison(data),
        "__TITLE__": escape(data["title"]),
    }
    page = re.sub("|".join(parts), lambda m: parts[m[0]], PAGE)
    files = {"index.html": page.encode(), "evidence.json": encoded(evidence(data, definition))}
    files["manifest.json"] = encoded({k: digest(v) for k, v in files.items()})
    return files


def propose(workspace, state, raw):
    """A trial becomes an ordinary change preview. Approval and apply stay unchanged."""
    from .service import Service, request

    req = decode(raw)
    require(
        isinstance(req, dict)
        and set(req) == {"schema", "project", "revision", "stamp", "changes"}
        and req["schema"] == REQUEST
        and isinstance(req["changes"], list)
        and 1 <= len(req["changes"]) <= 300,
        "INVALID_DASHBOARD_REQUEST",
    )
    require(req["project"] == state["project_uid"], "SCOPE_DENIED", status="denied")
    require(
        type(req["revision"]) is int and req["revision"] == state["content_rev"] and req["stamp"] == stamp(state),
        "STALE_REVISION",
        status="conflict",
    )
    changes = []
    for item in req["changes"]:
        require(
            isinstance(item, dict)
            and set(item) == {"target_ref", "value", "reason"}
            and isinstance(item["target_ref"], str)
            and phrase(item["reason"], 500)
            and isinstance(item["value"], str)
            and re.fullmatch(DECIMAL, item["value"])
            and len(item["value"]) <= 32,
            "INVALID_DASHBOARD_REQUEST",
        )
        changes.append(
            {
                "op": "replace",
                "target_ref": item["target_ref"],
                "fields": {"value": item["value"]},
                "reason": item["reason"],
            }
        )
    response = Service(workspace).invoke(
        request(state, "change.preview", changes=changes, expected_content_rev=req["revision"])
    )
    if response["status"] == "ok":
        response["result"]["next"] = "confirm " + response["result"]["change_id"]
    return response


def dashboard(args):
    from .organization import access
    from .protection import check_output, write_output

    w = Workspace(args.project)
    s = w.read()
    if args.propose:
        return propose(w, s, read_local(args.propose.parent, args.propose.name, 2_000_000))
    grant = access(s, "read" if args.check else "export")
    definition = decode(read_local(args.scenarios.parent, args.scenarios.name)) if args.scenarios else None
    files = build(s, definition, args.audience)
    if args.check:
        require({p.name for p in args.check.iterdir()} == files.keys(), "STALE_DASHBOARD", status="conflict")
        for name, data in files.items():
            require(read_local(args.check, name) == data, "STALE_DASHBOARD", name, "conflict")
        require(check_output(w, s, "read") == grant, "GRANT_CHANGED", status="denied")
    else:
        write_output(w, s, args.out, files, grant)
    return {
        "revision": s["content_rev"],
        "audience": args.audience or s.get("audience", "internal"),
        "files": list(files),
        "plaintext": True,
        "checked": bool(args.check),
    }


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>__TITLE__ - decision dashboard</title>
<style>
*{box-sizing:border-box}body{margin:auto;max-width:1240px;padding:3vw;background:#f3f5f0;color:#132f39;font:16px/1.5 system-ui}
header{border-top:5px solid #087269;padding-top:14px}h1{font-size:clamp(26px,3.4vw,44px);line-height:1.15;margin:10px 0}
h2{font-size:21px;margin:0 0 12px}section{background:#fff;border-radius:10px;padding:22px;margin-top:20px;overflow-x:auto}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}caption{text-align:left;font-weight:600;padding-bottom:8px}
th,td{border:1px solid #9db3af;padding:7px 9px;text-align:left;vertical-align:top}thead th{background:#e4ece9}
input,button,textarea{font:inherit;color:inherit;border:1px solid #5d7a76;border-radius:4px;padding:7px}
input[type=text]{width:11em}input[aria-invalid=true]{border:3px double #8a1f11}textarea{width:100%;min-height:9em;font-family:ui-monospace,monospace}
button{background:#08675f;color:#fff;cursor:pointer}button:disabled{background:#6f7f7c;cursor:not-allowed}
:focus-visible{outline:3px solid #b45309;outline-offset:2px}fieldset{border:1px solid #9db3af;border-radius:6px}
fieldset label{margin-right:18px}.error{font-weight:600}.tag{font-size:13px;border:1px solid #5d7a76;border-radius:3px;padding:0 5px;margin-left:6px}
#verdict{font-size:22px;font-weight:600}small,.hint{color:#35524d;font-size:14px}code{background:#e4ece9;padding:1px 4px}
</style></head><body>
<header><small id="edition"></small><h1>__TITLE__</h1><p id="question"></p>
<p><strong>Estimates only.</strong> Values you try on this page are not saved. They change neither the ledger, its approvals nor the spreadsheet.</p></header>
<main>
<section aria-labelledby="h-compare"><h2 id="h-compare">Scenario comparison from the ledger</h2>
<table id="comparison"><caption>Base, downside and upside results at the exported revision. Differences are against Base.</caption>
<thead><tr><th scope="col">Measure</th><th scope="col">Unit</th><th scope="col">Base</th><th scope="col">Downside</th><th scope="col">Downside difference</th><th scope="col">Upside</th><th scope="col">Upside difference</th><th scope="col">Evidence version</th></tr></thead>
<tbody>
__COMPARISON__
</tbody></table></section>
<section aria-labelledby="h-inputs"><h2 id="h-inputs">Try assumptions</h2>
<fieldset><legend>Starting scenario</legend><span id="scenarios"></span></fieldset>
<p class="hint" id="limits">Enter plain decimal numbers with at most 15 significant digits, for example 1200 or 0.05. Leave a field empty to see the effect of a missing value.</p>
<table><caption>Inputs for the trial. Each row names its unit, ledger value, evidence version and source.</caption>
<thead><tr><th scope="col">Input</th><th scope="col">Trial value</th><th scope="col">Unit</th><th scope="col">Ledger value</th><th scope="col">Evidence version and source</th><th scope="col">Scenario range</th><th scope="col">State</th></tr></thead>
<tbody id="inputs"></tbody></table>
<p><button type="button" id="reset">Restore the starting scenario</button></p></section>
<section aria-labelledby="h-results"><h2 id="h-results">Trial results</h2>
<p id="verdict" role="status"></p>
<ul id="notices" aria-live="polite"></ul>
<p><label><input type="checkbox" id="steps"> Show every calculation step</label></p>
<table><caption>Trial results beside the ledger. Status and difference are written out in words.</caption>
<thead><tr><th scope="col">Result</th><th scope="col">Ledger</th><th scope="col">Starting scenario</th><th scope="col">Trial</th><th scope="col">Difference from ledger</th><th scope="col">Status</th><th scope="col">Evidence version</th></tr></thead>
<tbody id="results"></tbody></table></section>
<section aria-labelledby="h-request"><h2 id="h-request">Send a trial for approval</h2>
<p>This page cannot change the project. To adopt trial values, save a change request and pass it through the usual preview, confirmation and apply steps. A request from an older revision is refused.</p>
<p><label for="reason">Reason for the change</label><br><input type="text" id="reason" maxlength="300" style="width:100%" aria-describedby="request-state"></p>
<p><button type="button" id="prepare">Prepare change request</button> <a id="download" download="dashboard-request.json" hidden>Download dashboard-request.json</a></p>
<p id="request-state" role="alert"></p>
<p><label for="request">Change request</label><br><textarea id="request" readonly></textarea></p>
<ol><li><code>nexusmith dashboard PROJECT --propose dashboard-request.json</code></li><li><code>nexusmith confirm PROJECT CHG-NNN</code></li><li><code>nexusmith apply PROJECT CHG-NNN</code></li><li>Export a new dashboard for the new revision.</li></ol></section>
</main>
<script type="application/json" id="data">__PAYLOAD__</script>
<script>
"use strict";
/*core:start*/
const Core=(()=>{
const DEC=/^-?[0-9]+(?:\.[0-9]+)?$/, LIMIT=10n**15n;
const MARKS={pass:"\u2713 Pass",fail:"\u2717 Fail",unknown:"? Undetermined"};
const abs=n=>n<0n?-n:n;
function gcd(a,b){a=abs(a);b=abs(b);while(b){[a,b]=[b,a%b]}return a}
function frac(n,d=1n){if(d<0n){n=-n;d=-d}const g=gcd(n,d)||1n;return{n:n/g,d:d/g}}
// Mirrors the ledger's decimal rule so that a trial value is also a valid proposal.
function parse(text){
 text=String(text??"").trim();
 if(text==="")return{value:null,error:null};
 if(!DEC.test(text)||text.length>32)return{value:null,error:"Enter a plain decimal number such as 1200 or 0.05."};
 if(text.replace(".","").replace(/^[-0]+/,"").length>15)return{value:null,error:"Use at most 15 significant digits."};
 const [whole,part=""]=text.replace("-","").split(".");
 const v=frac(BigInt(whole+part),10n**BigInt(part.length));
 return{value:text[0]==="-"?frac(-v.n,v.d):v,error:null};
}
const cmp=(a,b)=>{const x=a.n*b.d-b.n*a.d;return x<0n?-1:x>0n?1:0};
const same=(a,b)=>a===null||b===null?a===b:typeof a==="boolean"||typeof b==="boolean"?a===b:cmp(a,b)===0;
const exact=v=>v===null||typeof v==="boolean"?v:v.d===1n?String(v.n):v.n+"/"+v.d;
function calculate(op,a,b){
 switch(op){
 case"copy":return a;
 case"ceil":{let q=a.n/a.d;if(a.n%a.d!==0n&&a.n>0n)q+=1n;return frac(q)}
 case"add":return frac(a.n*b.d+b.n*a.d,a.d*b.d);
 case"subtract":return frac(a.n*b.d-b.n*a.d,a.d*b.d);
 case"multiply":return frac(a.n*b.n,a.d*b.d);
 case"divide":return frac(a.n*b.d,a.d*b.n);
 case"le":return cmp(a,b)<=0;case"lt":return cmp(a,b)<0;
 case"ge":return cmp(a,b)>=0;case"gt":return cmp(a,b)>0;case"eq":return cmp(a,b)===0;
 }
 throw new Error("unsupported operation");
}
// Exact rational arithmetic in ledger order. Missing values propagate explicitly.
function evaluate(data,inputs){
 const values={},notes={};
 for(const k of data.order){
  const r=data.rows[k];let v;
  if(!r.op){v=inputs[k]??null;if(v===null)notes[k]="missing"}
  else{
   const args=r.inputs.map(p=>values[p]);
   if(args.includes(null)){v=null;notes[k]=notes[r.inputs[args.indexOf(null)]].replace(/^own-/,"")}
   else if(r.op==="divide"&&args[1].n===0n){v=null;notes[k]="own-zero"}
   else{
    v=calculate(r.op,...args);
    if(typeof v!=="boolean"&&(abs(v.n)>=LIMIT*v.d||v.d.toString(2).length>=1024)){v=null;notes[k]="own-range"}
    else if(typeof v==="boolean"&&cmp(args[0],args[1])===0)notes[k]="boundary";
   }
  }
  values[k]=v;
 }
 return{values,notes};
}
function fixed(v,places,group=true){
 const scale=10n**BigInt(places),n=abs(v.n);
 let q=n*scale/v.d;const twice=2n*(n*scale%v.d);
 if(twice>v.d||(twice===v.d&&q%2n===1n))q+=1n;
 const whole=group?(q/scale).toString().replace(/\B(?=(\d{3})+(?!\d))/g,","):(q/scale).toString();
 return(v.n<0n?"-":"")+whole+(places?"."+(q%scale).toString().padStart(places,"0"):"");
}
// The ledger formats a binary double. Round to the same double before choosing digits.
function nearest(v){
 if(v.n===0n)return v;
 const n=abs(v.n),bits=x=>BigInt(x.toString(2).length);
 let shift=bits(v.d)-bits(n)+55n;if(shift<0n)shift=0n;
 let q=(n<<shift)/v.d;const sticky=(n<<shift)%v.d!==0n,extra=bits(q)-53n;
 const half=1n<<(extra-1n),rest=q&((1n<<extra)-1n);q>>=extra;
 if(rest>half||(rest===half&&(sticky||q&1n)))q+=1n;
 return frac((v.n<0n?-q:q)<<extra,1n<<shift);
}
function show(data,v,unit){
 if(v===null)return"Unverified";
 if(typeof v==="boolean")return v?"Pass":"Fail";
 if(data.ratios.includes(unit)){const d=nearest(v);return fixed(nearest(frac(d.n*100n,d.d)),2,false)+"%"}
 const text=v.d===1n?fixed(v,0):fixed(nearest(v),2),cut=unit.indexOf("/");
 let first=cut<0?unit:unit.slice(0,cut);const rest=cut<0?"":unit.slice(cut);
 if(["order","day","month","year"].includes(first)&&!(abs(v.n)===1n&&v.d===1n))first+="s";
 return text+" "+first+rest;
}
function difference(data,now,old,unit){
 if(now===null||old===null)return"Not comparable";
 if(typeof now!=="object")return now===old?"= No change":"Changed";
 const c=cmp(now,old);if(c===0)return"= No change";
 const d=calculate("subtract",now,old);let amount=show(data,frac(abs(d.n),d.d),unit);
 if(data.ratios.includes(unit))amount=amount.replace("%"," pt");
 return(c>0?"\u25b2 +":"\u25bc \u2212")+amount+(c>0?" higher":" lower");
}
function payback(series,values){
 for(const [year,key] of series){
  if(values[key]===null)return"Unverified";
  if(values[key].n>=0n)return"Year "+year+" (year-end)";
 }
 return"Not recovered within "+series[series.length-1][0]+" years";
}
function decide(data,run){
 const marks=data.order.filter(k=>data.rows[k].type==="criterion").map(k=>run.values[k]);
 if(data.withheld)return null;
 if(data.order.some(k=>run.values[k]===null))return"unknown";
 return marks.includes(false)?"fail":"pass";
}
function status(data,key,run){
 const v=run.values[key],note=run.notes[key];
 if(v===null)return{"own-zero":"Undefined: division by zero","zero":"Unverified: depends on a division by zero",
  "own-range":"Outside the supported range","range":"Unverified: depends on a value outside the supported range"}[note]??"Unverified: an input is missing";
 if(typeof v==="boolean")return(v?MARKS.pass:MARKS.fail)+(note==="boundary"?" (exactly at the threshold)":"");
 return"Calculated";
}
function leafValues(data,texts){
 const out={};
 for(const k of data.order)if(!data.rows[k].op)out[k]=parse(texts[k]).value;
 return out;
}
// The whole screen as plain data: every state is text, never colour alone.
function view(data,name,edits){
 const sc=data.scenarios[name],base=data.scenarios.base,texts={},fields=[],notices=[];
 const ledgerRun=evaluate(data,leafValues(data,base.inputs)),startRun=evaluate(data,leafValues(data,sc.inputs));
 for(const k of data.order){
  const r=data.rows[k];if(r.op)continue;
  const text=k in edits?String(edits[k]):sc.inputs[k]??"",p=parse(text),ledger=ledgerRun.values[k];
  const known=Object.values(data.scenarios).map(s=>parse(s.inputs[k]).value).filter(v=>v!==null).sort(cmp);
  const outside=p.value!==null&&known.length>0&&(cmp(p.value,known[0])<0||cmp(p.value,known[known.length-1])>0);
  const changed=!p.error&&!same(p.value,ledger);
  texts[k]=p.error?"":text;
  fields.push({key:k,id:"input-"+k,label:r.label,unit:r.unit,tax:r.tax,text,error:p.error,missing:!p.error&&p.value===null,
   changed,outside,ledger:base.display[k],ref:r.ref,source:r.source,cell:r.cell??null,basis:sc.basis[k]??null,
   range:known.length?show(data,known[0],r.unit)+" to "+show(data,known[known.length-1],r.unit):"No value in any scenario",
   state:p.error?"Error: "+p.error:p.value===null?"Missing: dependent results are unverified":
    (changed?"Changed from ledger ("+difference(data,p.value,ledger,r.unit)+")":"Same as ledger")+(outside?"; outside the scenario range":"")});
 }
 const run=evaluate(data,leafValues(data,texts)),results=[];
 for(const m of data.indicators){
  const item={id:"indicator-"+m.kind,label:m.title,headline:true,ledger:base.indicators[m.kind],start:sc.indicators[m.kind],ref:""};
  if(m.key){
   const r=data.rows[m.key];
   Object.assign(item,{label:m.title.toLowerCase()===r.label.toLowerCase()?m.title:m.title+" \u2014 "+r.label,trial:show(data,run.values[m.key],r.unit),ref:r.ref,
    difference:difference(data,run.values[m.key],ledgerRun.values[m.key],r.unit),status:status(data,m.key,run)});
  }else if(m.series.length){
   const trial=payback(m.series,run.values);
   Object.assign(item,{trial,ref:m.series.map(s=>data.rows[s[1]].ref).join(", "),
    difference:trial===item.ledger?"= No change":"Changed",status:trial==="Unverified"?"Unverified: an input is missing":"Read from cumulative net cash flow"});
  }else Object.assign(item,{trial:item.ledger,difference:"Not comparable",status:"Not modelled in this project"});
  results.push(item);
 }
 for(const k of data.order){
  const r=data.rows[k];if(!r.op)continue;
  results.push({id:"result-"+k,key:k,label:r.label,headline:data.metrics.includes(k)||r.type==="criterion",criterion:r.type==="criterion",
   ledger:base.display[k],start:sc.display[k],trial:show(data,run.values[k],r.unit),exact:exact(run.values[k]),
   difference:difference(data,run.values[k],ledgerRun.values[k],r.unit),status:status(data,k,run),ref:r.ref,cell:r.cell??null});
 }
 const dirty=fields.some(f=>f.changed||f.error),verdict=decide(data,run),ledgerVerdict=base.verdict;
 const count=(test)=>fields.filter(test).length,note=kind=>data.order.filter(k=>data.rows[k].op&&run.notes[k]===kind).map(k=>data.rows[k].label);
 notices.push(dirty?"Unapproved trial estimate. The ledger still holds revision "+data.revision+" values.":"Showing ledger values at revision "+data.revision+".");
 if(!sc.defined)notices.push("No "+sc.label+" assumptions were supplied. This scenario starts from the ledger values.");
 if(sc.note)notices.push(sc.label+": "+sc.note);
 if(count(f=>f.error))notices.push(count(f=>f.error)+" input(s) have errors and are treated as missing.");
 if(count(f=>f.missing))notices.push(count(f=>f.missing)+" input(s) are missing. Results that depend on them are unverified.");
 if(note("own-zero").length)notices.push("Division by zero, result undefined: "+note("own-zero").join(", ")+".");
 if(note("own-range").length)notices.push("Outside the supported range (magnitude below 10^15): "+note("own-range").join(", ")+".");
 if(note("boundary").length)notices.push("Exactly at the threshold, so any change can alter the result: "+note("boundary").join(", ")+".");
 if(count(f=>f.outside))notices.push(count(f=>f.outside)+" input(s) lie outside the range covered by the scenarios.");
 if(data.ranking)notices.push("Offer ranking is not re-evaluated here. Use a change preview to review the selection.");
 if(data.withheld)notices.push(data.withheld+" ledger row(s) are withheld for this audience. The overall decision needs the full ledger.");
 const changes=fields.filter(f=>f.changed&&!f.missing).map(f=>({target_ref:f.ref,value:f.text.trim()}));
 const blocked=count(f=>f.error)?"Correct the input errors first.":count(f=>f.changed&&f.missing)?"A missing value cannot be proposed. Enter a number or restore the ledger value.":
  changes.length?null:"Nothing differs from the ledger.";
 return{fields,results,notices,dirty,verdict,
  verdictText:"Trial decision: "+(verdict?MARKS[verdict]:"Withheld for this audience")+
   (ledgerVerdict?". Ledger decision: "+MARKS[ledgerVerdict]+(verdict===ledgerVerdict?" (= no change)":" (changed)"):"")+".",
  recommendation:dirty?null:sc.recommendation??null,changes,blocked};
}
function request(data,model,reason){
 reason=String(reason).trim();
 if(model.blocked)return{error:model.blocked};
 if(!reason)return{error:"Enter the reason for the change."};
 return{request:{schema:"nexusmith.dashboard.request/1",project:data.project,revision:data.revision,stamp:data.stamp,
  changes:model.changes.map(c=>({...c,reason}))}};
}
return{parse,evaluate,view,request,show,exact};
})();
/*core:end*/
if(typeof document!=="undefined"){
const data=JSON.parse(document.getElementById("data").textContent);
const el=id=>document.getElementById(id);
function add(parent,tag,text,attrs){const n=document.createElement(tag);if(text!=null)n.textContent=text;for(const k in attrs||{})n.setAttribute(k,attrs[k]);parent.append(n);return n}
let scenario="base",edits={},link=null;
function clearRequest(){
 if(link)URL.revokeObjectURL(link);
 link=null;el("download").hidden=true;el("download").removeAttribute("href");
 el("request").value="";el("request-state").textContent="";
}
el("reason").oninput=clearRequest;
el("edition").textContent="NEXUSMITH / DECISION DASHBOARD / REVISION "+data.revision+" / "+data.audience.toUpperCase()+" VIEW";
el("question").textContent=data.question;
for(const name of Object.keys(data.scenarios)){
 const label=add(el("scenarios"),"label",null),radio=add(label,"input",null,{type:"radio",name:"scenario",value:name});
 label.append(" "+data.scenarios[name].label+(data.scenarios[name].defined?"":" (not supplied)"));
 radio.checked=name===scenario;radio.onchange=()=>{scenario=name;edits={};inputs()};
}
function inputs(){
 clearRequest();
 const body=el("inputs");body.replaceChildren();
 for(const f of Core.view(data,scenario,edits).fields){
  const row=add(body,"tr",null,{id:"row-"+f.key});
  add(add(row,"th",null,{scope:"row"}),"label",f.label,{for:f.id});
  const field=add(add(row,"td",null),"input",null,{type:"text",inputmode:"decimal",id:f.id,autocomplete:"off","aria-describedby":"limits state-"+f.key});
  field.value=f.text;field.oninput=()=>{clearRequest();edits[f.key]=field.value;refresh()};
  add(row,"td",f.unit+(f.tax?" ("+f.tax+" tax)":""));
  add(row,"td",f.ledger);
  add(row,"td",f.ref+(f.cell?" / "+f.cell:"")+" / "+f.source+(f.basis?" / Scenario basis: "+f.basis:""));
  add(row,"td",f.range);
  add(add(row,"td",null),"span","",{id:"state-"+f.key});
 }
 refresh();
}
function refresh(){
 const m=Core.view(data,scenario,edits),body=el("results"),all=el("steps").checked;
 for(const f of m.fields){
  const field=el(f.id),state=el("state-"+f.key);
  if(f.error)field.setAttribute("aria-invalid","true");else field.removeAttribute("aria-invalid");
  state.className=f.error?"error":"";
  if(f.error)state.setAttribute("role","alert");else state.removeAttribute("role");
  if(state.textContent!==f.state)state.textContent=f.state;
 }
 body.replaceChildren();
 for(const r of m.results){
  if(!r.headline&&!all)continue;
  const row=add(body,"tr",null,{id:r.id}),head=add(row,"th",r.label,{scope:"row"});
  if(r.criterion)add(head,"span","criterion",{class:"tag"});
  for(const text of [r.ledger,r.start,r.trial,r.difference,r.status,r.ref+(r.cell?" / "+r.cell:"")])add(row,"td",text);
 }
 el("verdict").textContent=m.verdictText+(m.recommendation?" "+m.recommendation:"");
 el("notices").replaceChildren();for(const text of m.notices)add(el("notices"),"li",text);
 return m;
}
el("steps").onchange=refresh;
el("reset").onclick=()=>{edits={};inputs();el("verdict").focus?.()};
el("prepare").onclick=()=>{
 const out=Core.request(data,refresh(),el("reason").value);
 clearRequest();
 el("request-state").textContent=out.error??"Change request prepared for revision "+data.revision+". Nothing has been applied.";
 el("request").value=out.error?"":JSON.stringify(out.request,null,2);
 el("download").hidden=!!out.error;
 if(!out.error){link=URL.createObjectURL(new Blob([el("request").value],{type:"application/json"}));el("download").href=link}
};
inputs();
}
</script></body></html>
"""
