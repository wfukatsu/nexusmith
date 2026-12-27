import argparse
import json
import re
import shutil
import stat
import subprocess
import unittest
from copy import deepcopy
from fractions import Fraction
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import load_workbook

from nexusmith.brief import (
    ROOT,
    Problem,
    compute,
    decode,
    display,
    encoded,
    formula,
    numeric,
)
from nexusmith.dashboard import MISSING, WITHHELD, build, configure, stamp
from nexusmith.finance import scenario
from nexusmith.service import Service, request
from nexusmith.workspace import Workspace
from tests.test_operations import command

FIXTURES = Path(__file__).resolve().parents[1] / "nexusmith" / "examples"
NODE = shutil.which("node")
RUNNER = r"""
const fs=require("fs"),html=fs.readFileSync(process.argv[2],"utf8");
const data=JSON.parse(/<script type="application\/json" id="data">(.*?)<\/script>/s.exec(html)[1]);
const Core=new Function(/\/\*core:start\*\/(.*?)\/\*core:end\*\//s.exec(html)[1]+";return Core")();
const steps=JSON.parse(fs.readFileSync(0,"utf8"));
console.log(JSON.stringify(steps.map(s=>{
 if(s.show)return s.show.map(([n,d,unit])=>Core.show(data,{n:BigInt(n),d:BigInt(d)},unit));
 const m=Core.view(data,s.scenario,s.edits||{});
 return{...m,request:Core.request(data,m,s.reason??"")};
})));
"""


def dash(*args):
    root = argparse.ArgumentParser()
    configure(root.add_subparsers(dest="command", required=True))
    parsed = root.parse_args(["dashboard", *map(str, args)])
    return parsed.handler(parsed)


def payload(page):
    return json.loads(re.search(rb'<script type="application/json" id="data">(.*?)</script>', page, re.DOTALL)[1])


class Page(HTMLParser):
    """Collect what assistive technology needs from the static markup."""

    def __init__(self, page):
        super().__init__()
        self.tables, self.controls, self.labels, self.ids, self.cells = [], [], set(), set(), {}
        self.row = self.cell = None
        self.feed(page.decode())

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.add(attrs["id"])
        if tag == "table":
            self.tables.append({"caption": False, "unscoped": 0, "headers": 0})
        elif tag == "caption":
            self.tables[-1]["caption"] = True
        elif tag == "th":
            self.tables[-1]["headers"] += 1
            self.tables[-1]["unscoped"] += attrs.get("scope") not in ("row", "col")
        elif tag in ("input", "textarea", "select"):
            self.controls.append(attrs)
        elif tag == "label" and "for" in attrs:
            self.labels.add(attrs["for"])
        if tag == "tr" and attrs.get("id", "").startswith("compare-"):
            self.row = self.cells.setdefault(attrs["id"], [])
        elif tag in ("th", "td") and self.row is not None:
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("th", "td") and self.cell is not None:
            self.row.append("".join(self.cell))
            self.cell = None
        elif tag == "tr":
            self.row = None


class Dashboard(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.case = self.root / "project"
        source = decode((ROOT / "examples/cash-flows.json").read_bytes())
        self.spec = scenario(source, "Base", source["scenarios"]["Base"])
        brief = self.root / "brief.json"
        brief.write_bytes(encoded(self.spec))
        created = command(
            "run", brief, "--customer", "test", "--project", "alpha", "--mode", "Auto", "--out", self.case
        )
        self.assertEqual(created["status"], "ok", created)
        self.w = Workspace(self.case)
        self.scenarios = FIXTURES / "dashboard-scenarios.json"
        self.definition = decode(self.scenarios.read_bytes())

    def expected(self, name, edits=None):
        """The ledger calculation for a scenario with optional trial values."""
        spec = deepcopy(self.spec)
        for key, item in self.definition.get(name, {"inputs": {}})["inputs"].items():
            spec["nodes"][key]["value"] = item["value"]
        for key, text in (edits or {}).items():
            try:
                numeric(text, key)
            except Problem:
                # The ledger refuses this text, so the page must treat it as missing.
                text = None
            spec["nodes"][key]["value"] = text or None
        return compute(spec)

    def run_page(self, page, steps):
        runner = self.root / "runner.js"
        runner.write_text(RUNNER)
        html = self.root / "page.html"
        html.write_bytes(page)
        done = subprocess.run(
            [NODE, str(runner), str(html)], input=json.dumps(steps), capture_output=True, text=True, timeout=60, check=False
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_fixture_names_the_inputs_it_overrides(self):
        labels = {k: self.spec["nodes"][k]["label"] for k in ("AS-002", "AS-008", "AS-016")}
        self.assertEqual(
            labels,
            {"AS-002": "Annual discount rate", "AS-008": "Y1 gross benefit", "AS-016": "Y2 gross benefit"},
        )

    def test_known_example_matches_workbook_and_independent_check(self):
        state = self.w.read()
        files = build(state, self.definition)
        data = payload(files["index.html"])
        base = data["scenarios"]["base"]
        key = {row["label"]: k for k, row in data["rows"].items()}
        # Independent check from the published inputs: 100 upfront, 10% discount,
        # two year-end flows of 75 benefit and 10 cost.
        flows = [Fraction(75) - 10, Fraction(75) - 10]
        rate = Fraction(1, 10)
        npv = -100 + sum(flow / (1 + rate) ** year for year, flow in enumerate(flows, 1))
        tco = Fraction(100 + 10 + 10)
        roi = (sum(flows) - 100) / tco
        self.assertEqual(npv, Fraction(1550, 121))
        self.assertEqual(base["exact"][key["NPV"]], "1550/121")
        self.assertEqual(base["exact"][key["TCO"]], str(tco))
        self.assertEqual(base["exact"][key["ROI on total cost"]], str(roi))
        self.assertEqual(base["display"][key["NPV"]], f"{float(npv):,.2f} JPY")
        self.assertEqual(base["display"][key["ROI on total cost"]], "25.00%")
        self.assertEqual(base["indicators"], {
            "payback": "Year 2 (year-end)", "tco": "120 JPY", "roi": "25.00%", "npv": "12.81 JPY"
        })
        self.assertEqual((base["criteria"], base["verdict"]), ({"CR-001": "pass"}, "pass"))
        # Downside: flows of 45 never recover 100. Upside: no discounting gives 30.
        self.assertEqual(data["scenarios"]["downside"]["exact"][key["NPV"]], str(-100 + 45 / (1 + rate) + 45 / (1 + rate) ** 2))
        self.assertEqual(data["scenarios"]["downside"]["verdict"], "fail")
        self.assertEqual(data["scenarios"]["downside"]["indicators"]["payback"], "Not recovered within 2 years")
        self.assertEqual(data["scenarios"]["upside"]["exact"][key["NPV"]], "30")

        book = self.w.files(state["bundle"])["estimate.xlsx"]
        values = load_workbook(BytesIO(book), data_only=True)["Cost"]
        formulas = load_workbook(BytesIO(book))["Cost"]
        cells = {str(c.value).split("@")[0]: f"C{c.row}" for c in values["A"][1:]}
        links = {e["id"]: e for e in decode(files["evidence.json"])["elements"]}
        for name, row in data["rows"].items():
            cell = row["cell"].removeprefix("estimate.xlsx#Cost!")
            self.assertEqual(values[cell.replace("C", "A")].value, row["ref"])
            self.assertEqual(values[cell.replace("C", "D")].value, row["unit"])
            exact = base["exact"][name]
            cached = values[cell].value
            if type(exact) is bool:
                self.assertIs(cached, exact)
            else:
                self.assertEqual(cached, float(Fraction(exact)))
                # The sheet rounds with its number format. The page shows the same digits.
                shown = f"{cached:.2%}" if row["unit"] == "ratio" else f"{cached:,.2f}"
                self.assertIn(base["display"][name].split(" ")[0], (shown, shown.removesuffix(".00")))
            if "op" in row:
                self.assertEqual(formulas[cell].value, formula(row, cells))
                self.assertEqual(links["result-" + name]["cell"], row["cell"])
        self.assertEqual(formulas[cells["CR-001"]].value, f"={cells[key['NPV']]}>={cells['AS-004']}")

    def test_scenarios_units_and_evidence_versions_are_traceable(self):
        state = self.w.read()
        files = build(state, self.definition)
        page = Page(files["index.html"])
        self.assertEqual(
            page.cells["compare-npv"],
            ["NPV", "JPY", "12.81 JPY", "-21.90 JPY", "\u25bc \u221234.71 JPY lower", "30 JPY",
             "\u25b2 +17.19 JPY higher", "CALC-022@1"],
        )
        self.assertEqual(page.cells["compare-roi"][1:5], ["ratio", "25.00%", "-8.33%", "\u25bc \u221233.33 pt lower"])
        self.assertEqual(page.cells["compare-tco"][4], "= No change")
        self.assertEqual(page.cells["compare-payback"][2:5], ["Year 2 (year-end)", "Not recovered within 2 years", "Changed"])
        self.assertEqual(page.cells["compare-verdict"][2:5], ["\u2713 Pass", "\u2717 Fail", "Changed"])
        data = payload(files["index.html"])
        self.assertEqual((data["revision"], data["stamp"]), (state["content_rev"], stamp(state)))
        self.assertEqual(data["scenarios"]["downside"]["basis"]["AS-008"], "Fictional demand floor, year 1")
        self.assertEqual(data["rows"]["AS-001"]["source"], self.spec["nodes"]["AS-001"]["source"])
        links = decode(files["evidence.json"])
        self.assertEqual((links["revision"], links["stamp"]), (state["content_rev"], stamp(state)))
        by_id = {e["id"]: e for e in links["elements"]}
        self.assertEqual(by_id["input-AS-002"]["refs"], ["AS-002@1"])
        self.assertIn("AS-002@1", by_id["indicator-npv"]["inputs"])
        self.assertNotIn("AS-002@1", by_id["indicator-tco"]["inputs"])
        self.assertEqual(by_id["scenario-downside"]["refs"], ["AS-008@1", "AS-016@1"])
        self.assertIn("compare-npv", links["refs"]["AS-002@1"])
        self.assertNotIn("compare-tco", links["refs"]["AS-002@1"])
        static = {e["id"] for e in links["elements"] if e["id"].startswith(("compare-", "verdict"))}
        self.assertLessEqual(static, page.ids)
        manifest = decode(files["manifest.json"])
        self.assertEqual(set(manifest), {"index.html", "evidence.json"})

    def test_missing_measures_and_scenarios_are_stated_not_zero(self):
        spec = decode((ROOT / "examples/maintenance.json").read_bytes())
        spec["nodes"]["F-012"]["value"] = None
        state = {"brief": spec, "versions": dict.fromkeys(spec["nodes"], 1), "project_uid": "p", "content_rev": 1,
                 "sources": {}}
        files = build(state)
        data = payload(files["index.html"])
        base = data["scenarios"]["base"]
        self.assertEqual(set(base["indicators"].values()), {MISSING})
        self.assertEqual(base["display"]["E-003"], "Unverified")
        self.assertIsNone(base["exact"]["E-003"])
        self.assertEqual(base["verdict"], "unknown")
        self.assertFalse(data["scenarios"]["downside"]["defined"])
        page = Page(files["index.html"])
        self.assertEqual(page.cells["compare-npv"][2:5], [MISSING, MISSING, "Not comparable"])
        self.assertEqual(page.cells["compare-E-003"][2:5], ["Unverified", "Unverified", "Not comparable"])
        self.assertEqual(page.cells["compare-verdict"][2], "? Undetermined")
        for bad in (
            {"other": {"inputs": {"F-012": {"value": "1", "basis": "x"}}}},
            {"downside": {"inputs": {"CALC-001": {"value": "1", "basis": "x"}}}},
            {"downside": {"inputs": {"F-012": {"value": "1e3", "basis": "x"}}}},
            {"downside": {"inputs": {"F-012": {"value": "1"}}}},
        ):
            with self.assertRaises(Problem):
                build(state, bad)

    def test_customer_view_embeds_no_internal_evidence(self):
        spec = decode((ROOT / "examples/maintenance.json").read_bytes())
        spec["scope"] = "customer"
        spec["nodes"]["F-013"]["scope"] = "internal"
        state = {"brief": spec, "versions": dict.fromkeys(spec["nodes"], 1), "project_uid": "p", "content_rev": 1,
                 "sources": {}, "audience": "customer"}
        definition = {"downside": {"inputs": {
            "F-013": {"value": "500000001", "basis": "Internal ceiling under review"},
            "F-012": {"value": "130000000", "basis": "Fictional renewal uplift"},
        }}}
        files = build(state, definition)
        blob = b"".join(files.values())
        for secret in (b"550000000", b"550,000,000", b"500000001", b"Budget limit", b"Sample budget plan",
                       b"Internal ceiling", b"Budget remaining", b"Within budget", b"F-013", b"CR-001"):
            self.assertNotIn(secret, blob)
        data = payload(files["index.html"])
        self.assertEqual(sorted(data["order"]), ["AS-001", "CALC-001", "E-003", "F-012"])
        self.assertEqual(data["withheld"], 3)
        self.assertIsNone(data["scenarios"]["base"]["verdict"])
        self.assertNotIn("recommendation", data["scenarios"]["base"])
        self.assertEqual(data["scenarios"]["downside"]["display"]["E-003"], "650,000,000 JPY")
        self.assertEqual(Page(files["index.html"]).cells["compare-verdict"][2], WITHHELD)
        inside = build(dict(state, audience="internal"), definition)
        self.assertIn(b"Sample budget plan", inside["index.html"])
        self.assertEqual(payload(inside["index.html"])["scenarios"]["base"]["verdict"], "fail")
        spec["scope"] = "internal"
        hidden = build(state)
        self.assertNotIn(spec["title"].encode(), b"".join(hidden.values()))
        self.assertEqual(payload(hidden["index.html"])["order"], [])

    def test_tables_are_readable_without_colour(self):
        files = build(self.w.read(), self.definition)
        html = files["index.html"]
        page = Page(html)
        self.assertEqual(len(page.tables), 3)
        for table in page.tables:
            self.assertTrue(table["caption"] and table["headers"])
            self.assertEqual(table["unscoped"], 0)
        for control in page.controls:
            self.assertIn(control["id"], page.labels | {"steps"})
        self.assertIn(b'<label><input type="checkbox" id="steps">', html)
        # Results and differences carry words and symbols. No rule colours a pass or a fail.
        for row in page.cells.values():
            for text in (row[4], row[6]):
                self.assertRegex(text, r"higher|lower|No change|Changed|Not comparable")
        style = re.search(rb"<style>(.*?)</style>", html, re.DOTALL)[1]
        self.assertNotRegex(style, rb"pass|fail|higher|lower|positive|negative")
        script = html[html.index(b"/*core:start*/"):]
        for word in (b'"\\u2713 Pass"', b'"\\u2717 Fail"', b'" higher"', b'" lower"', b"aria-invalid", b"aria-describedby"):
            self.assertIn(word, script)
        self.assertIn(b"default-src 'none'", html)
        self.assertNotRegex(html, rb"https?://|fetch\(|XMLHttpRequest|WebSocket|sendBeacon|localStorage|document\.cookie")
        self.assertIn(b"Estimates only.", html)

    def test_export_is_private_new_and_read_only_for_the_project(self):
        before = (self.w.read(), self.w.history())
        out = self.root / "screen"
        report = dash(self.case, "--out", out, "--scenarios", self.scenarios)
        self.assertEqual(report["files"], ["index.html", "evidence.json", "manifest.json"])
        self.assertEqual((self.w.read(), self.w.history()), before)
        self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o700)
        for name in report["files"]:
            self.assertEqual(stat.S_IMODE((out / name).stat().st_mode), 0o600)
        self.assertTrue(dash(self.case, "--check", out, "--scenarios", self.scenarios)["checked"])
        with self.assertRaisesRegex(Problem, "DIRECTORY_NOT_EMPTY"):
            dash(self.case, "--out", out)
        with self.assertRaisesRegex(Problem, "STALE_DASHBOARD"):
            dash(self.case, "--check", out)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["brief.json", "project", "screen"])

    def change(self, state, **fields):
        body = {
            "schema": "nexusmith.dashboard.request/1",
            "project": state["project_uid"],
            "revision": state["content_rev"],
            "stamp": stamp(state),
            "changes": [{"target_ref": "AS-001@1", "value": "130", "reason": "Fictional revised quote"}],
        }
        body.update(fields)
        path = self.root / "request.json"
        path.write_bytes(encoded(body))
        return path

    def test_trial_reaches_the_ledger_only_through_change_approval(self):
        state = self.w.read()
        out = self.root / "screen"
        dash(self.case, "--out", out)
        reply = dash(self.case, "--propose", self.change(state))
        self.assertEqual(reply["status"], "ok", reply)
        cid = reply["result"]["change_id"]
        self.assertEqual(reply["result"]["next"], "confirm " + cid)
        self.assertEqual(reply["result"]["criterion"], {"id": "CR-001", "before": "pass", "after": "fail"})
        pending = self.w.read()
        self.assertEqual((pending["content_rev"], pending["brief"]), (state["content_rev"], state["brief"]))
        self.assertEqual(pending["confirmations"], state["confirmations"])
        refused = command("apply", self.case, cid)
        self.assertEqual(refused["issues"][0]["code"], "APPROVAL_REQUIRED")
        self.assertEqual(self.w.read()["brief"], state["brief"])
        api = Service(self.w, confirm=lambda *_: True)
        approved = api.invoke(request(self.w.read(), "approval.record", challenge_id=cid, response="approve"))
        self.assertEqual(approved["status"], "ok", approved)
        applied = command("apply", self.case, cid)
        self.assertEqual(applied["status"], "ok", applied)
        current = self.w.read()
        self.assertEqual(current["content_rev"], state["content_rev"] + 1)
        self.assertEqual(current["brief"]["nodes"]["AS-001"]["value"], "130")

        # The earlier screen and its request now describe an old revision.
        for stale in (self.change(state), self.change(current, revision=state["content_rev"]),
                      self.change(current, stamp=stamp(state))):
            with self.assertRaisesRegex(Problem, "STALE_REVISION"):
                dash(self.case, "--propose", stale)
        with self.assertRaisesRegex(Problem, "STALE_DASHBOARD"):
            dash(self.case, "--check", out)
        self.assertEqual(self.w.read(), current)
        with self.assertRaisesRegex(Problem, "SCOPE_DENIED"):
            dash(self.case, "--propose", self.change(current, project="another-project"))
        for bad in ({"changes": []}, {"changes": [{"target_ref": "AS-001@2", "value": "1e2", "reason": "x"}]},
                    {"schema": "other"}):
            with self.assertRaisesRegex(Problem, "INVALID_DASHBOARD_REQUEST"):
                dash(self.case, "--propose", self.change(current, **bad))
        old_ref = dash(self.case, "--propose", self.change(current))
        self.assertEqual((old_ref["status"], old_ref["issues"][0]["code"]), ("conflict", "INVALID_REFERENCE"))
        derived = self.change(current, changes=[{"target_ref": "CALC-022@2", "value": "1", "reason": "x"}])
        self.assertNotEqual(dash(self.case, "--propose", derived)["status"], "ok")
        self.assertEqual(self.w.read()["brief"], current["brief"])

    @unittest.skipUnless(NODE, "Node.js runs the page logic")
    def test_prepared_request_is_discarded_when_the_trial_or_reason_changes(self):
        # Run the page's own handlers without a browser or any network access.
        runner = r"""
const fs=require("fs"),assert=require("assert/strict");
const html=fs.readFileSync(0,"utf8"),nodes={},radios=[];
class Element {
 setAttribute(k,v){this[k]=v;if(k==="id")nodes[v]=this;if(k==="type"&&v==="radio")radios.push(this)}
 removeAttribute(k){delete this[k]}
 append(){}
 replaceChildren(){}
}
const get=id=>nodes[id]??=new Element();
const document={createElement:()=>new Element(),getElementById:get};
get("data").textContent=/<script type="application\/json" id="data">(.*?)<\/script>/s.exec(html)[1];
let count=0;
const URL={createObjectURL(){count++;return "blob:request"},revokeObjectURL(){count--}};
new Function("document","URL",/<script>(.*?)<\/script>/s.exec(html)[1])(document,URL);
function edit(id,value){const el=get(id);el.value=value;el.oninput()}
for(const change of [()=>edit("input-AS-001","110"),()=>edit("reason","New reason"),
                     ()=>get("reset").onclick(),()=>radios.find(r=>r.value==="downside").onchange()]){
 edit("input-AS-001","130");edit("reason","Revised research");get("prepare").onclick();
 assert.equal(count,1);assert.equal(get("download").hidden,false);
 assert.equal(JSON.parse(get("request").value).changes[0].value,"130");
 change();
 assert.equal(count,0);assert.equal(get("download").href,undefined);assert.equal(get("download").hidden,true);
 assert.equal(get("request").value,"");assert.equal(get("request-state").textContent,"");
}
"""
        page = build(self.w.read(), self.definition)["index.html"]
        done = subprocess.run([NODE, "-e", runner], input=page, capture_output=True, timeout=60, check=False)
        self.assertEqual(done.returncode, 0, done.stderr.decode())

    @unittest.skipUnless(NODE, "Node.js runs the page logic")
    def test_page_logic_agrees_with_the_ledger_calculation(self):
        state = self.w.read()
        page = build(state, self.definition)["index.html"]
        steps = [
            {"scenario": "base"},
            {"scenario": "downside"},
            {"scenario": "upside"},
            {"scenario": "base", "edits": {"AS-001": "99.99", "AS-002": "0.0375"}},
            {"scenario": "base", "edits": {"AS-007": "10.005", "AS-008": "74.999999999999"}},
            {"scenario": "downside", "edits": {"AS-008": "123456789012345", "AS-015": "0.125"}},
            {"scenario": "upside", "edits": {"AS-001": "130"}},
            {"scenario": "base", "edits": {"AS-002": "-1"}},
            {"scenario": "base", "edits": {"AS-001": ""}},
            {"scenario": "base", "edits": {"AS-002": "ten", "AS-008": "1234567890123456"}},
        ]
        views = self.run_page(page, steps)
        for step, view in zip(steps, views, strict=True):
            report = self.expected(step["scenario"], step.get("edits"))
            rows = {r["key"]: r for r in view["results"] if "key" in r}
            self.assertEqual(set(rows), {k for k, r in report["rows"].items() if "op" in r})
            for key, row in rows.items():
                self.assertEqual((row["exact"], row["trial"]), (report["rows"][key]["exact"], report["rows"][key]["display"]), (step, key))
            self.assertEqual(view["verdict"], report["verdict"], step)
        base, down, up, _, _, _, edge, zero, missing, invalid = views
        self.assertFalse(base["dirty"])
        self.assertEqual(base["notices"], ["Showing ledger values at revision 1."])
        self.assertIn("NPV meets the floor", base["recommendation"])
        self.assertEqual(base["request"], {"error": "Nothing differs from the ledger."})
        self.assertIn("\u2717 Fail", down["verdictText"])
        self.assertIn("(changed)", down["verdictText"])
        self.assertIn("Downside: Fictional lower demand in both years", down["notices"])
        self.assertIsNone(down["recommendation"])
        by_id = {r["id"]: r for r in down["results"]}
        self.assertEqual(
            [by_id["indicator-npv"][f] for f in ("ledger", "start", "trial", "difference", "status")],
            ["12.81 JPY", "-21.90 JPY", "-21.90 JPY", "\u25bc \u221234.71 JPY lower", "Calculated"],
        )
        self.assertEqual(by_id["indicator-payback"]["trial"], "Not recovered within 2 years")
        self.assertEqual(by_id["result-CR-001"]["status"], "\u2717 Fail")
        field = {f["key"]: f for f in up["fields"]}["AS-002"]
        self.assertEqual((field["range"], field["basis"]), ("0.00% to 10.00%", "Fictional treasury guidance, no discounting"))
        self.assertEqual((field["ref"], field["id"]), ("AS-002@1", "input-AS-002"))
        self.assertRegex(field["state"], r"^Changed from ledger \(\u25bc \u221210\.00 pt lower\)$")
        # Zero discount and 130 upfront leave NPV exactly on its floor.
        crit = {r["id"]: r for r in edge["results"]}["result-CR-001"]
        self.assertEqual(crit["status"], "\u2713 Pass (exactly at the threshold)")
        self.assertTrue(any("Exactly at the threshold" in n for n in edge["notices"]))
        self.assertTrue(any("outside the range covered" in n for n in edge["notices"]))
        zero_rows = {r["id"]: r for r in zero["results"]}
        self.assertEqual(zero_rows["result-CALC-013"]["status"], "Undefined: division by zero")
        self.assertEqual(zero_rows["indicator-npv"]["status"], "Unverified: depends on a division by zero")
        self.assertEqual(zero_rows["indicator-npv"]["trial"], "Unverified")
        self.assertIn("Division by zero, result undefined: Y1 present value, Y2 present value.", zero["notices"])
        self.assertIn("? Undetermined", zero["verdictText"])
        lost = {r["id"]: r for r in missing["results"]}
        self.assertEqual(
            [lost["indicator-tco"][f] for f in ("trial", "difference", "status")],
            ["Unverified", "Not comparable", "Unverified: an input is missing"],
        )
        self.assertEqual(lost["indicator-payback"]["trial"], "Unverified")
        self.assertIn("1 input(s) are missing. Results that depend on them are unverified.", missing["notices"])
        self.assertEqual(missing["request"]["error"], "A missing value cannot be proposed. Enter a number or restore the ledger value.")
        wrong = {f["key"]: f for f in invalid["fields"]}
        self.assertEqual(wrong["AS-002"]["state"], "Error: Enter a plain decimal number such as 1200 or 0.05.")
        self.assertEqual(wrong["AS-008"]["state"], "Error: Use at most 15 significant digits.")
        self.assertEqual(invalid["request"], {"error": "Correct the input errors first."})
        for view in views:
            for row in view["results"]:
                self.assertTrue(all(row[f] for f in ("label", "trial", "difference", "status")), row)
                self.assertNotIn("NaN", row["trial"])
        asked = self.run_page(page, [{"scenario": "base", "edits": {"AS-001": " 130 "}, "reason": " Fictional revised quote "},
                                     {"scenario": "base", "edits": {"AS-001": "130"}}])
        self.assertEqual(asked[1]["request"], {"error": "Enter the reason for the change."})
        self.assertEqual(asked[0]["request"]["request"], decode(self.change(state).read_bytes()))
        reply = dash(self.case, "--propose", self.change(state, **asked[0]["request"]["request"]))
        self.assertEqual(reply["status"], "ok", reply)

    @unittest.skipUnless(NODE, "Node.js runs the page logic")
    def test_page_rounds_like_the_ledger_and_the_sheet(self):
        ties = [(1, 8), (3, 8), (5, 8), (7, 8), (2675, 1000), (1005, 1000), (1, 3), (-1, 3), (2, 3), (-1, 1000),
                (1, 1000), (5, 1000), (15, 1000), (25, 1000), (12345, 100000), (1, 200000), (10**15 - 1, 7),
                (123456789012345, 1000), (-999999999999999, 2), (1234567890123350, 11), (0, 1), (1, 1), (-1, 1),
                (2, 1), (3, 2), (1234567, 1), (-1234567, 1), (999999999999999, 1), (1, 7 * 10**20)]
        units = ["JPY", "ratio", "month", "order/day", "JPY/year"]
        cases = [(n, d, unit) for n, d in ties for unit in units]
        page = build(self.w.read())["index.html"]
        shown = self.run_page(page, [{"show": [[str(n), str(d), unit] for n, d, unit in cases]}])[0]
        self.assertEqual(shown, [display(Fraction(n, d), unit) for n, d, unit in cases])
        self.assertIn("0.12 JPY", shown)
        self.assertIn("-0.00 JPY", shown)
        self.assertIn("1 month", shown)
        self.assertIn("1.50 months", shown)


if __name__ == "__main__":
    unittest.main()
