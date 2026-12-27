import argparse
import json
import shutil
import stat
import subprocess
import unittest
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory

from nexusmith.brief import Problem, decode, digest, encoded
from nexusmith.ux_trial import UNTESTED, build, configure

FIXTURE = Path(__file__).resolve().parents[1] / "nexusmith" / "examples" / "ux-trial.json"
NODE = shutil.which("node")
RUNNER = r"""
const fs=require("fs"),html=fs.readFileSync(process.argv[2],"utf8");
const def=JSON.parse(/<script type="application\/json" id="data">(.*?)<\/script>/s.exec(html)[1]);
const Core=new Function(/\/\*core:start\*\/(.*?)\/\*core:end\*\//s.exec(html)[1]+";return Core")();
const input=JSON.parse(fs.readFileSync(0,"utf8"));
if(input.check)console.log(JSON.stringify(input.check.map(d=>Core.check(d===null?def:d,def))));
else{
 let now=1000,s=Core.start(def,now);const views=[Core.view(def,s)];
 for(const ev of input.events){now+=500;s=Core.reduce(def,s,ev,now);views.push(Core.view(def,s))}
 console.log(JSON.stringify({views,record:Core.record(def,s,now),definition:def.definition}));
}
"""


def trial(*args):
    root = argparse.ArgumentParser()
    configure(root.add_subparsers(dest="command", required=True))
    parsed = root.parse_args(["ux-trial", *map(str, args)])
    return parsed.handler(parsed)


class Static(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.controls, self.labels, self.ids, self.live = [], set(), set(), []
        self.feed(page.decode())

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.add(attrs["id"])
        if tag in ("input", "select", "textarea"):
            self.controls.append(attrs["id"])
        if tag == "label":
            self.labels.add(attrs["for"])
        if attrs.get("role") in ("alert", "status"):
            self.live.append((attrs["id"], attrs["role"]))


class UxTrial(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.raw = FIXTURE.read_bytes()

    def study(self):
        return decode(self.raw)

    def refuse(self, code, change):
        data = self.study()
        change(data)
        with self.assertRaisesRegex(Problem, f"^{code}$"):
            build(encoded(data))

    def run_page(self, page, payload):
        runner = self.root / "runner.js"
        runner.write_text(RUNNER)
        html = self.root / "page.html"
        html.write_bytes(page)
        done = subprocess.run(
            [NODE, str(runner), str(html)], input=json.dumps(payload), capture_output=True, text=True, timeout=60, check=False
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_findings_map_users_goals_pains_changes_and_measures(self):
        files, summary = build(self.raw)
        self.assertEqual(summary["observations"], ["UX-001@1", "UX-002@1"])
        self.assertEqual(summary["hypotheses"], ["UX-003@1"])
        report = decode(files["checks.json"])
        rows = {row["ref"]: row for row in report["trace"]}
        self.assertEqual(
            rows["UX-001@1"],
            {
                "ref": "UX-001@1",
                "kind": "observation",
                "source": "S-01",
                "validated_with_users": True,
                "user": "U-member",
                "goal": "Borrow a tool for a weekend project without a second visit.",
                "pain": "The loan period limit is only written on the back of the paper sheet.",
                "improvement": "State the 1 to 14 day limit next to the field and check it before the next step.",
                "metric": "M-03",
                "screens": ["request"],
                "checks": ["CK-01"],
            },
        )
        self.assertEqual(
            [rows["UX-003@1"][k] for k in ("kind", "source", "validated_with_users", "screens", "checks")],
            ["hypothesis", None, False, ["approve"], ["CK-03"]],
        )
        for row in rows.values():
            self.assertTrue(all(row[k] for k in ("user", "goal", "pain", "improvement", "metric", "screens", "checks")))
        self.refuse("INVALID_UX_INPUT", lambda d: d["findings"][0].pop("pain"))
        self.refuse("INVALID_UX_INPUT", lambda d: d["findings"][0].update(metric="M-99"))
        self.refuse("INVALID_UX_INPUT", lambda d: d["findings"][0].update(user="U-nobody"))
        self.refuse("INVALID_UX_INPUT", lambda d: d["findings"][0].update(severity="high"))
        self.refuse("UNMAPPED_FINDING", lambda d: d["checks"].pop(2))
        self.refuse("UNMAPPED_FINDING", lambda d: d["flow"]["screens"][0]["fields"][1].pop("findings"))

    def test_hypotheses_are_never_presented_as_user_statements(self):
        files, _ = build(self.raw)
        screens = decode(files["screens.json"])
        notes = {r["ref"]: r for s in screens["screens"] for r in s["rationale"]}
        self.assertEqual(notes["UX-001@1"]["label"], "Observed fact (S-01, support log, 2026-11-02)")
        self.assertEqual(notes["UX-001@1"]["quote"], "Nobody told me two weeks was the maximum.")
        self.assertEqual(notes["UX-003@1"]["label"], "Hypothesis, not validated with users")
        self.assertNotIn("quote", notes["UX-003@1"])
        self.assertIn("test", notes["UX-003@1"])
        self.assertNotIn("quote", notes["UX-002@1"])
        self.refuse("HYPOTHESIS_QUOTED", lambda d: d["findings"][2].update(quote="I would approve it myself."))
        self.refuse("HYPOTHESIS_AS_OBSERVATION", lambda d: d["findings"][2].update(session="S-01"))
        self.refuse("INVALID_UX_INPUT", lambda d: d["findings"][2].pop("test"))
        self.refuse("INVALID_UX_INPUT", lambda d: d["findings"][0].pop("session"))
        self.refuse("OBSERVATION_WITHOUT_SOURCE", lambda d: d["findings"][0].update(session="S-09"))
        self.refuse("QUOTE_WITHOUT_SPEAKER", lambda d: d["findings"][1].update(quote="I gave up on page two."))
        self.refuse("USER_TESTING_NOT_CONDUCTED", lambda d: d["research"]["sessions"][0].update(method="usability_test"))
        tested = self.study()
        tested["research"]["user_testing"] = "conducted"
        tested["research"]["sessions"][0]["method"] = "usability_test"
        files, summary = build(encoded(tested))
        # Earlier research never makes the freshly built prototype a tested one.
        self.assertEqual((summary["user_testing"], summary["prototype_user_testing"]), ("conducted", "not_conducted"))
        self.assertEqual(decode(files["screens.json"])["notices"][0], UNTESTED)

    def test_only_fictional_material_from_one_subject_is_accepted(self):
        self.refuse("FICTIONAL_SUBJECT_REQUIRED", lambda d: d["subject"].update(fictional=False))
        self.refuse("FICTIONAL_SUBJECT_REQUIRED", lambda d: d["subject"].update(fictional="yes"))
        for place in (
            lambda d: d["findings"][1],
            lambda d: d["checks"][0],
            lambda d: d["users"][0],
            lambda d: d["metrics"][0],
            lambda d: d["research"]["sessions"][0],
            lambda d: d["flow"]["screens"][1],
            lambda d: d["flow"]["screens"][0]["fields"][0],
        ):
            self.refuse("FOREIGN_MATERIAL", lambda d, place=place: place(d).update(subject="clinic-intake"))
        same = self.study()
        same["findings"][1]["subject"] = "tool-loan"
        self.assertEqual(build(encoded(same))[0]["screens.json"], build(self.raw)[0]["screens.json"])
        self.refuse("INVALID_UX_INPUT", lambda d: d["checks"][0].update(findings=["UX-777"]))
        self.refuse("INVALID_UX_INPUT", lambda d: d["checks"][0].update(screens=["billing"]))
        self.refuse("INVALID_UX_INPUT", lambda d: d["flow"]["screens"][0].update(findings=["UX-777"]))
        self.refuse("INVALID_UX_INPUT", lambda d: d.update(customer="Real Co"))
        with self.assertRaises(Problem):
            build(self.raw.replace(b'"schema"', b'"schema": "x", "schema"', 1))

    def test_required_routes_are_proven_from_the_definition(self):
        files, summary = build(self.raw)
        self.assertEqual(set(summary["paths"].values()), {True})
        paths = decode(files["checks.json"])["paths"]
        self.assertEqual(paths["normal_completion"], {"roles": ["steward"], "screens": ["request", "safety", "approve"]})
        self.assertIn({"screen": "request", "field": "days", "rule": "required"}, paths["input_error"])
        self.assertEqual(paths["permission_denied"], [{"screen": "approve", "role": "member"}])
        self.assertEqual(paths["cancel_resume"], ["request", "safety", "approve"])
        self.assertEqual(decode(files["screens.json"])["paths"], paths)

        def open_all(d):
            d["flow"]["screens"][2]["roles"] = ["member", "steward"]

        def split(d):
            d["flow"]["screens"][0]["roles"] = ["member"]

        def relax(d):
            for screen in d["flow"]["screens"]:
                for field in screen["fields"]:
                    field["required"] = False
                    if field["type"] in ("text", "number"):
                        field["type"] = "text"
                        field.pop("min", None)
                        field.pop("max", None)

        self.refuse("PATH_MISSING", open_all)
        self.refuse("PATH_MISSING", split)
        self.refuse("PATH_MISSING", relax)
        self.refuse("INVALID_REFERENCE", lambda d: d["flow"]["screens"][2].update(next="request"))
        self.refuse("UNREACHABLE_SCREEN", lambda d: d["flow"]["screens"][0].update(next="approve"))
        self.refuse("INVALID_UX_INPUT", lambda d: d["flow"]["screens"][0]["fields"][0].update(label=""))
        self.refuse("INVALID_UX_INPUT", lambda d: d["flow"]["screens"][0]["fields"][0].update(type="password"))
        self.refuse("INVALID_UX_INPUT", lambda d: d["flow"]["screens"][0]["fields"][0].update(pattern="(a+)+$"))

    def test_page_is_local_labelled_and_says_it_is_untested(self):
        hostile = self.study()
        hostile["flow"]["screens"][0]["title"] = "Request </script><img src=x onerror=alert(1)>"
        files, _ = build(encoded(hostile))
        html = files["index.html"]
        self.assertNotIn(b"</script><img", html)
        self.assertNotIn(b"innerHTML", html)
        self.assertNotIn(b"eval(", html)
        self.assertIn(b"default-src 'none'", html)
        self.assertIn(b"form-action 'none'", html)
        self.assertNotRegex(html, rb"https?://|fetch\(|XMLHttpRequest|WebSocket|sendBeacon|localStorage|sessionStorage|document\.cookie")
        page = Static(html)
        self.assertEqual(set(page.controls), page.labels)
        self.assertEqual(set(page.live), {("live", "status"), ("edit-state", "alert")})
        script = html[html.index(b"/*core:end*/"):]
        for needed in (b'role:"alert"', b'"aria-invalid"', b'"aria-describedby"', b'"aria-required"', b'tabindex:"-1"',
                       b'e.key!=="Escape"', b".focus()", b'type:a.event.type==="next"?"submit":"button"', b"{for:f.id}"):
            self.assertIn(needed, script)
        report = decode(files["checks.json"])
        self.assertEqual((report["prototype_user_testing"], report["user_testing"]), ("not_conducted", "not_conducted"))
        self.assertEqual(report["statement"], UNTESTED)
        self.assertEqual([a["id"] for a in report["accessibility"]], ["keyboard", "focus", "labels", "errors"])
        self.assertEqual({a["manual"] for a in report["accessibility"]}, {"not_run"})
        self.assertEqual({i["status"] for i in report["items"]}, {"not_run"})
        screens = decode(files["screens.json"])
        self.assertIn(UNTESTED, screens["notices"])
        self.assertIn("No user testing has been conducted. Every hypothesis below is unvalidated.", screens["notices"])
        manifest = decode(files["manifest.json"])
        self.assertEqual(manifest, {k: digest(v) for k, v in files.items() if k != "manifest.json"})

    def test_evidence_links_screens_fields_and_checks_to_finding_versions(self):
        files, _ = build(self.raw)
        links = decode(files["evidence.json"])
        by_id = {e["id"]: e for e in links["elements"]}
        self.assertEqual(by_id["screen-request"]["refs"], ["UX-001@1", "UX-002@1"])
        self.assertEqual(by_id["field-request-days"]["refs"], ["UX-001@1"])
        self.assertEqual(by_id["field-request-tool"]["refs"], ["UX-002@1"])
        self.assertEqual(by_id["check-CK-03"]["refs"], ["UX-003@1"])
        self.assertEqual(links["refs"]["UX-001@1"], ["check-CK-01", "field-request-days", "screen-request"])
        screens = decode(files["screens.json"])
        report = decode(files["checks.json"])
        for item in links["elements"]:
            name, pointer = item["pointer"].split("#/")
            target = {"screens.json": screens, "checks.json": report}[name]
            for part in pointer.split("/"):
                target = target[int(part)] if part.isdigit() else target[part]
            self.assertEqual(target["id"], item["id"].split("-", 2)[-1] if item["role"] == "field" else item["id"].split("-", 1)[1])
        self.assertEqual(links["findings"]["UX-002"]["version"], 1)

    def test_corrected_finding_names_screens_and_checks_to_revisit(self):
        first, _ = build(self.raw)
        earlier = first["evidence.json"]
        edited = self.study()
        edited["findings"][0]["statement"] = "9 of 40 logged requests were returned because the loan period was missing."
        with self.assertRaisesRegex(Problem, "VERSION_REQUIRED"):
            build(encoded(edited), earlier)
        edited["findings"][0]["version"] = 2
        files, summary = build(encoded(edited), earlier)
        effect = decode(files["impact.json"])
        self.assertEqual(summary["impact"], effect)
        self.assertEqual(
            effect,
            {
                "subject": "tool-loan",
                "changed": [{"id": "UX-001", "from": "UX-001@1", "to": "UX-001@2", "kind": ["observation", "observation"]}],
                "removed": [],
                "added": [],
                "screens": ["screen-request"],
                "fields": ["field-request-days"],
                "checks": ["check-CK-01"],
                "unchanged_screens": ["screen-approve", "screen-safety"],
            },
        )
        items = {i["id"]: i for i in decode(files["checks.json"])["items"]}
        self.assertEqual({k: v["recheck"] for k, v in items.items()}, {"CK-01": True, "CK-02": False, "CK-03": False})
        self.assertEqual(items["CK-01"]["findings"], ["UX-001@2"])
        before, after = decode(first["screens.json"]), decode(files["screens.json"])
        self.assertEqual(before["screens"][1:], after["screens"][1:])
        self.assertNotEqual(before["screens"][0], after["screens"][0])

        _, summary = build(self.raw, earlier)
        self.assertEqual(
            [summary["impact"][k] for k in ("changed", "screens", "fields", "checks")], [[], [], [], []]
        )
        bumped = self.study()
        bumped["findings"][1]["version"] = 2
        # A re-issued finding counts as changed even when its wording is the same.
        self.assertEqual(build(encoded(bumped), earlier)[1]["impact"]["checks"], ["check-CK-02"])
        # A hypothesis that was later observed is a correction of its own.
        observed = self.study()
        observed["findings"][2] = {
            **{k: v for k, v in observed["findings"][2].items() if k != "test"}, "kind": "observation",
            "session": "S-01", "version": 2,
        }
        effect = build(encoded(observed), earlier)[1]["impact"]
        self.assertEqual(effect["changed"][0]["kind"], ["hypothesis", "observation"])
        self.assertEqual((effect["screens"], effect["checks"]), (["screen-approve"], ["check-CK-03"]))
        removed = self.study()
        removed["findings"].pop(2)
        removed["flow"]["screens"][2]["findings"] = ["UX-002"]
        removed["checks"].pop(2)
        effect = build(encoded(removed), earlier)[1]["impact"]
        self.assertEqual((effect["removed"], effect["screens"], effect["checks"]), (["UX-003@1"], ["screen-approve"], ["check-CK-03"]))

        other = self.study()
        other["subject"].update(id="clinic-intake", name="Clinic intake")
        with self.assertRaisesRegex(Problem, "SUBJECT_MISMATCH"):
            build(encoded(other), earlier)
        renamed = self.study()
        renamed["subject"]["organization"] = "Another customer (fictional)"
        with self.assertRaisesRegex(Problem, "SUBJECT_MISMATCH"):
            build(encoded(renamed), earlier)
        with self.assertRaisesRegex(Problem, "INVALID_PREVIOUS"):
            build(self.raw, encoded({"schema": "nexusmith.evidence-map/1", "kind": "dashboard"}))

    def test_output_directory_is_new_private_and_complete(self):
        out = self.root / "prototype"
        summary = trial(FIXTURE, "--out", out)
        self.assertEqual(summary["files"], ["index.html", "screens.json", "checks.json", "evidence.json", "manifest.json"])
        self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o700)
        for name in summary["files"]:
            self.assertEqual(stat.S_IMODE((out / name).stat().st_mode), 0o600)
        self.assertEqual(FIXTURE.read_bytes(), self.raw)
        with self.assertRaisesRegex(Problem, "DIRECTORY_NOT_EMPTY"):
            trial(FIXTURE, "--out", out)
        bad = self.root / "bad.json"
        bad.write_bytes(self.raw.replace(b'"fictional": true', b'"fictional": false'))
        with self.assertRaisesRegex(Problem, "FICTIONAL_SUBJECT_REQUIRED"):
            trial(bad, "--out", self.root / "refused")
        link = self.root / "link.json"
        link.symlink_to(FIXTURE)
        with self.assertRaises(OSError):
            trial(link, "--out", self.root / "refused")
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["bad.json", "link.json", "prototype"])
        edited = self.study()
        edited["findings"][0].update(version=2, pain="The limit is printed only on the back of the sheet.")
        source = self.root / "edited.json"
        source.write_bytes(encoded(edited))
        summary = trial(source, "--out", self.root / "second", "--previous", out)
        self.assertEqual(summary["impact"]["checks"], ["check-CK-01"])
        self.assertTrue((self.root / "second" / "impact.json").is_file())

    @unittest.skipUnless(NODE, "Node.js runs the page logic")
    def test_routes_focus_labels_errors_and_session_record(self):
        page = build(self.raw)[0]["index.html"]

        def enter(field, value):
            return {"type": "input", "field": field, "value": value}

        events = [
            {"type": "next"},                                  # 1 input error on two fields
            enter("tool", "Cordless drill"), enter("days", "20"),
            {"type": "next"},                                  # 4 out of range
            {"type": "lost"},                                  # 5 hesitation
            enter("days", "7"), {"type": "next"},              # 7 safety
            {"type": "cancel"}, {"type": "keep"},              # 8 confirm, 9 back to safety
            {"type": "cancel"}, {"type": "confirm"},           # 11 cancelled
            {"type": "resume"},                                # 12 draft restored
            {"type": "back"},                                  # 13 rework to request
            {"type": "next"},                                  # 14 safety
            enter("briefed", True), {"type": "role", "role": "member"},
            {"type": "next"},                                  # 17 member is refused at approve
            {"type": "next"},                                  # 18 still refused
            {"type": "role", "role": "steward"},               # 19 allowed again
            {"type": "next"},                                  # 20 required select missing
            enter("condition", "Ready"), {"type": "next"},     # 22 done
        ]
        result = self.run_page(page, {"events": events})
        views = result["views"]
        start = views[0]
        self.assertEqual((start["mode"], start["screen"], start["focus"], start["progress"]), ("active", "request", "heading", "Step 1 of 3"))
        self.assertEqual([a["label"] for a in start["actions"]], ["Continue", "Cancel", "I am not sure what to do"])
        self.assertEqual(
            [(f["id"], f["label"], f["describedby"]) for f in start["fields"]],
            [
                ("field-request-tool", "Tool name (required)", "field-request-tool-hint"),
                ("field-request-days", "Loan period in days (required)", "field-request-days-hint"),
                ("field-request-purpose", "Purpose (optional)", None),
            ],
        )
        self.assertEqual(start["fields"][1]["hint"], "Whole number from 1 up to 14.")
        self.assertEqual(start["rationale"][0]["label"], "Observed fact (S-01, support log, 2026-11-02)")

        empty = views[1]
        self.assertEqual(empty["focus"], "field-request-tool")
        self.assertEqual(empty["errors"], [
            {"field": "field-request-tool", "text": "Enter Tool name."},
            {"field": "field-request-days", "text": "Enter Loan period in days."},
        ])
        tool = empty["fields"][0]
        self.assertEqual((tool["error"], tool["errorId"]), ("Enter Tool name.", "field-request-tool-error"))
        self.assertEqual(tool["describedby"], "field-request-tool-hint field-request-tool-error")
        ranged = views[4]
        self.assertEqual(ranged["focus"], "field-request-days")
        self.assertEqual(ranged["errors"], [{"field": "field-request-days", "text": "Loan period in days must be between 1 and 14."}])
        self.assertEqual(ranged["fields"][0]["value"], "Cordless drill")
        self.assertEqual((views[5]["focus"], views[5]["help"]), ("help", "Enter the tool name and a loan period from 1 to 14 days, then choose Continue."))

        self.assertEqual((views[7]["screen"], views[7]["focus"], views[7]["errors"]), ("safety", "heading", []))
        confirm = views[8]
        self.assertEqual((confirm["mode"], confirm["focus"], confirm["heading"]), ("confirm", "action-keep", "Cancel this task?"))
        self.assertEqual([a["id"] for a in confirm["actions"]], ["action-keep", "action-confirm"])
        self.assertEqual((views[9]["mode"], views[9]["screen"]), ("active", "safety"))
        cancelled = views[11]
        self.assertEqual((cancelled["mode"], cancelled["focus"]), ("cancelled", "heading"))
        self.assertEqual([a["label"] for a in cancelled["actions"]], ["Resume draft", "Discard and start over"])
        resumed = views[12]
        self.assertEqual((resumed["mode"], resumed["screen"], resumed["announce"]), ("active", "safety", "Draft restored."))
        back = views[13]
        self.assertEqual([f["value"] for f in back["fields"]], ["Cordless drill", "7", ""])

        denied = views[17]
        self.assertEqual((denied["mode"], denied["screen"], denied["focus"]), ("denied", "approve", "heading"))
        self.assertEqual(denied["heading"], "You do not have permission for this step")
        self.assertIn("is for: Tool steward. You are acting as Workshop member.", denied["body"])
        self.assertEqual((denied["fields"], [a["label"] for a in denied["actions"]]), ([], ["Back", "Cancel"]))
        self.assertEqual(views[18]["mode"], "denied")
        self.assertEqual((views[19]["mode"], views[19]["focus"]), ("active", "role"))
        self.assertEqual(views[19]["rationale"][0]["label"], "Hypothesis, not validated with users")
        self.assertNotIn("quote", views[19]["rationale"][0])
        self.assertEqual(views[20]["errors"], [{"field": "field-approve-condition", "text": "Choose Tool condition."}])
        self.assertEqual(views[19]["actions"][0]["label"], "Submit")
        done = views[22]
        self.assertEqual((done["mode"], done["heading"], done["focus"]), ("done", "Loan request completed", "heading"))
        self.assertIn({"label": "Loan period in days", "value": "7"}, done["entries"])
        self.assertIn({"label": "Purpose", "value": "Not entered"}, done["entries"])

        # Every focus target is an element the view also renders.
        for view in views:
            targets = {"heading", "role", "help", *(f["id"] for f in view["fields"]), *(a["id"] for a in view["actions"])}
            self.assertIn(view["focus"], targets)
            for field in view["fields"]:
                self.assertTrue(field["label"].strip())
                self.assertEqual(bool(field["error"]), bool(field["errorId"]))

        record = result["record"]
        self.assertEqual(
            record["summary"],
            {"completed": 1, "hesitations": 4, "rework": 2, "input_errors": 3, "permission_denied": 1, "cancelled": 1,
             "duration_ms": 500 * len(events)},
        )
        self.assertEqual((record["prototype_user_testing"], record["participant"]), ("not_conducted", "rehearsal"))
        self.assertEqual(record["definition"], result["definition"])
        self.assertEqual(record["definition"], digest(build(self.raw)[0]["screens.json"]))
        self.assertEqual(
            [e["type"] for e in record["events"]],
            ["start", "input_error", "input_error", "hesitation", "advance", "cancel", "resume", "back", "advance",
             "role", "advance", "denied", "role", "input_error", "complete"],
        )
        self.assertNotIn("Cordless drill", json.dumps(record))
        self.assertEqual(record["events"][1]["fields"], ["tool", "days"])

    @unittest.skipUnless(NODE, "Node.js runs the page logic")
    def test_cancel_dialog_rechecks_the_acting_role_before_returning(self):
        page = build(self.raw)[0]["index.html"]
        events = [
            {"type": "input", "field": "tool", "value": "Drill"},
            {"type": "input", "field": "days", "value": "5"}, {"type": "next"},
            {"type": "input", "field": "briefed", "value": True}, {"type": "next"},
            {"type": "cancel"}, {"type": "role", "role": "member"}, {"type": "keep"},
            {"type": "input", "field": "condition", "value": "Ready"}, {"type": "next"},
            {"type": "cancel"}, {"type": "role", "role": "steward"}, {"type": "keep"},
            {"type": "next"}, {"type": "input", "field": "condition", "value": "Ready"},
            {"type": "next"}, {"type": "role", "role": "member"},
        ]
        result = self.run_page(page, {"events": events})
        views = result["views"]
        self.assertEqual((views[5]["screen"], views[5]["mode"]), ("approve", "active"))
        for i in (8, 9, 10):
            self.assertEqual((views[i]["mode"], views[i]["fields"]), ("denied", []))
        self.assertEqual(views[13]["mode"], "active")
        self.assertEqual(views[14]["focus"], "field-approve-condition")
        self.assertEqual((views[-1]["mode"], views[-1]["role"]), ("done", "steward"))
        self.assertEqual(result["record"]["summary"]["permission_denied"], 1)
        self.assertEqual(result["record"]["summary"]["completed"], 1)

    @unittest.skipUnless(NODE, "Node.js runs the page logic")
    def test_edited_definition_cannot_swap_customer_findings_or_testing_status(self):
        files, _ = build(self.raw)
        changes = [
            lambda d: d.pop("subject"),
            lambda d: d["subject"].update(id="different-flow"),
            lambda d: d["subject"].update(organization="Another fictional organization"),
            lambda d: d["subject"].update(fictional=False),
            lambda d: d["screens"][0]["fields"][0].update(subject="foreign"),
            lambda d: d["screens"][0]["rationale"][0].update(statement="Substituted finding"),
            lambda d: d.update(prototype_user_testing="conducted"),
            lambda d: d.update(notices=[]),
        ]
        edits = []
        for change in changes:
            source = decode(files["screens.json"])
            change(source)
            edits.append(source)
        messages = self.run_page(files["index.html"], {"check": edits})
        self.assertEqual(len(messages), len(changes))
        self.assertTrue(all(messages), messages)

    @unittest.skipUnless(NODE, "Node.js runs the page logic")
    def test_edited_definition_is_checked_before_use(self):
        files, _ = build(self.raw)
        good = decode(files["screens.json"])
        retitled = json.loads(json.dumps(good))
        retitled["screens"][0]["title"] = "Borrow a tool"
        finding = retitled["screens"][0]["rationale"][0]
        retitled["screens"][0]["rationale"][0] = dict(reversed(finding.items()))
        retitled["screens"][0]["fields"].append({"id": "phone", "label": "Phone", "type": "text", "required": False})
        unlabelled = json.loads(json.dumps(good))
        del unlabelled["screens"][0]["fields"][0]["label"]
        looped = json.loads(json.dumps(good))
        looped["screens"][2]["next"] = "request"
        unknown = json.loads(json.dumps(good))
        unknown["screens"][0]["fields"][0]["type"] = "html"
        stranger = json.loads(json.dumps(good))
        stranger["screens"][1]["roles"] = ["admin"]
        answers = self.run_page(files["index.html"], {"check": [None, good, retitled, unlabelled, looped, unknown, stranger, [], "x"]})
        self.assertEqual(answers[:3], [None, None, None])
        self.assertEqual(answers[3], "Field request.tool needs a label.")
        self.assertEqual(answers[4], "The steps must lead from the start to done without a loop.")
        self.assertEqual(answers[5], "Field request.tool has an unknown type.")
        self.assertEqual(answers[6], "Screen safety names an unknown role.")
        self.assertEqual(answers[7:], ["The file is not a screen definition."] * 2)


if __name__ == "__main__":
    unittest.main()
