"""Independent element-level answer key for the fictional 30% to 25% margin correction."""

import shutil
import tempfile
import unittest
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from docx import Document
from pptx import Presentation

from nexusmith.brief import ROOT, Problem, compute, decode, digest, encoded
from nexusmith.changes import result
from nexusmith.inspection import inspect
from nexusmith.media_set import elements, impact
from nexusmith.render import ledger, narrative, render
from nexusmith.service import Service, request, verify
from nexusmith.workspace import Workspace
from tests.test_operations import command

METRICS = {"E-001", "E-002", "CALC-009"}
DECISIONS = {"CR-001", "CR-002"}
DERIVED = METRICS | DECISIONS | {"CALC-001", "CALC-002", "CALC-004", "CALC-005", "CALC-007", "CALC-008"}


def answer_key():
    affected = {
        "analysis.md", "analysis.md#assessment-and-recommendation", "analysis.md#calculation-inputs",
        "qa.md", "qa.md#calculation-inputs", "qa.md#what-supports-this-decision",
        "proposal.docx", "proposal.docx#inputs/AS-002", "proposal.pptx#input.AS-002", "proposal.pptx#REC-001",
        "comparison.mp4#shot-1", "comparison.mp4#shot-2",
        "comparison.vtt#00:00:00.000-00:00:03.000", "comparison.vtt#00:00:03.000-00:00:06.000",
    }
    affected.update(f"estimate.xlsx#Cost!C{n}" for n in (3, 10, *range(12, 22)))
    affected.update("index.html#" + k for k in DERIVED | {"AS-002"})
    affected.update("dashboard.html#result-" + k for k in DERIVED)
    affected.update("dashboard.html#" + k for k in (
        "input-AS-002", "indicator-payback", "compare-payback", "compare-E-002", "compare-CALC-009",
        "compare-CR-001", "compare-CR-002", "verdict", "compare-verdict",
    ))
    for key in METRICS:
        affected.update({"model.obj#" + key, "scene.json#" + key})
    for key in METRICS | DECISIONS:
        affected.update({"proposal.pptx#" + key, "proposal.docx#table/" + key})
    marks = {"1.difference", "1.operands", "2.CALC-009.ref", "3.CR-001", "3.CR-002", "7.response"}
    marks.update(f"1.{kind}-{state}" for kind in ("count", "label") for state in ("pass", "fail", "unknown"))
    marks.update(f"3.{k}.{part}" for k in DECISIONS for part in ("scale", "value", "target"))
    marks.update(f"2.{k}.{part}" for k in ("E-001", "E-002")
                 for part in ("actual", "limit", "limit-label", "rail", "ref"))
    affected.update("proposal.pptx#visual.page-" + k for k in marks)
    return affected


class MediaRevision(unittest.TestCase):
    def test_technical_trace_locations_follow_the_rendered_formulas(self):
        spec = dict(decode((ROOT / "examples/bakery.json").read_bytes()), profile="technical")
        report = compute(spec)
        files = render(spec, report, 1)
        self.assertFalse(inspect(files, spec, report, 1))
        entries = decode(files["ledger.json"])["entries"]
        slides = Presentation(BytesIO(files["proposal.pptx"])).slides
        shapes = {shape.name: shape.text for slide in slides for shape in slide.shapes if shape.has_text_frame}
        paragraphs = [p.text for p in Document(BytesIO(files["proposal.docx"])).paragraphs]
        keys = (DERIVED - DECISIONS) | {"CALC-003"}
        self.assertEqual({name[8:] for name in shapes if name.startswith("formula.") and not name.endswith(".title")}, keys)
        for key in keys:
            name = f"formula.{key}"
            entry = entries[key]
            self.assertIn(f"proposal.pptx#{name}", entry["used_in"])
            self.assertIn(f"proposal.docx#formula/{entry['ref']}", entry["used_in"])
            self.assertIn(shapes[name + ".title"] + "\n" + shapes[name], paragraphs)
            for text in ("analysis.md", "qa.md"):
                self.assertIn(f"{text}#{name}", entry["used_in"])
                self.assertEqual(files[text].count(f'<a id="{name}"></a>'.encode()), 1)

        old = dict(files, **narrative(spec, report, formula_links=False))
        old["ledger.json"] = encoded(ledger(spec, report, 1, formula_links=False))
        self.assertEqual(
            {e["file"] for e in inspect(old, spec, report, 1)}, {"ledger.json", "analysis.md", "qa.md"}
        )
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp) / "project"
            command("run", ROOT / "examples/bakery.json", "--profile", "technical", "--mode", "Auto",
                    "--project", "trace", "--customer", "test", "--out", case)
            workspace = Workspace(case)
            state = workspace.read()
            self.assertEqual(state["bundle"]["template"], "en-v3")
            state["bundle"].update(template="en-v2", hashes={k: digest(v) for k, v in old.items()})
            with patch.object(workspace, "files", return_value=old):
                self.assertFalse(verify(workspace, state))
                old["analysis.md"] += b"unapproved edit"
                self.assertTrue(verify(workspace, state))

    def test_technical_formulas_added_or_removed_require_review(self):
        plain = decode((ROOT / "examples/bakery.json").read_bytes())
        technical = dict(plain, profile="technical")
        for before, after in ((plain, technical), (technical, plain)):
            delta = impact(before, compute(before), 1, after, compute(after), 2)
            rows = [v for k, v in delta.items() if "#formula" in k]
            self.assertEqual(len(rows), 40)
            self.assertEqual({row["action"] for row in rows}, {"review"})

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is required for real media")
    def test_technical_media_refresh_follows_the_same_decision_as_the_executive_view(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp) / "project"
            command("run", ROOT / "examples/bakery.json", "--profile", "technical", "--mode", "Auto",
                    "--project", "trace", "--customer", "test", "--media", "--out", case)
            workspace = Workspace(case)
            service = Service(workspace, confirm=lambda *_: True)
            before = workspace.read()
            key = command("preview", case, "AS-002", "0.25", "--reason", "Margin change")["result"]["change_id"]
            approval = request(before, "approval.record", challenge_id=key, response="approve")
            self.assertEqual(service.invoke(approval)["status"], "ok")
            command("apply", case, key)
            delta = command("refresh", case)
            links = delta["media_elements"]
            for prefix in ("proposal.pptx#formula.", "proposal.docx#formula/", "analysis.md#formula.", "qa.md#formula."):
                changed = {k for k, v in links.items() if k.startswith(prefix) and v["action"] == "update"}
                self.assertEqual(changed, {prefix + k for k in DERIVED - DECISIONS})
                self.assertEqual(links[prefix + "CALC-003"]["action"], "keep")
                for k in changed:
                    self.assertIn("AS-002@1", links[k]["before"])
                    self.assertIn("AS-002@2", links[k]["after"])
            self.assertEqual(command("refresh", case, "--apply", delta["intent"])["status"], "ok")
            out = Path(tmp) / "review"
            command("media-set", case, "--out", out)
            self.assertTrue(command("media-set", case, "--check", out)["checked"])
            for state, expected in ((before, "21.62 months"), (workspace.read(), "25.95 months")):
                report = result(state)
                executive = dict(state["brief"], profile="executive")
                rev = state["content_rev"]
                files = render(executive, report, rev)
                self.assertFalse(inspect(files, executive, report, rev))
                technical = workspace.files(state["bundle"])
                self.assertFalse(inspect(technical, state["brief"], report, rev, media=True))
                for group in (technical, files):
                    entries = decode(group["ledger.json"])["entries"]
                    self.assertEqual(entries["E-002"]["display"], expected)
                    self.assertEqual(entries["REC-001"]["statement"], report["recommendation"])
                self.assertEqual(files["flow.drawio"], technical["flow.drawio"])

    def test_flow_nodes_and_adjacent_edges_share_versioned_ledger_pointers(self):
        spec = decode((ROOT / "examples/bakery.json").read_bytes())
        baseline = compute(spec)
        links = elements(spec, baseline, 1)
        refs = [f"ledger.json#/flow/nodes/{i}@{digest(label)}" for i, label in enumerate(spec["flow"])]
        self.assertEqual(links["flow.drawio#e1"]["refs"], refs[:2])
        self.assertEqual(links["flow.drawio#e2"]["refs"], refs[1:])
        self.assertEqual(
            {key for key, row in links.items() if refs[1] in row["refs"]},
            {"flow.drawio#n1", "flow.drawio#e1", "flow.drawio#e2",
             "proposal.pptx#visual.page-7.step-1", "proposal.pptx#visual.page-7.arrow-1",
             "proposal.pptx#visual.page-7.arrow-2"},
        )
        revised = deepcopy(spec)
        revised["flow"][0] = "Accept reservations"
        changes = impact(spec, baseline, 1, revised, compute(revised), 2)
        self.assertEqual(changes["flow.drawio#n0"]["action"], "update")
        self.assertEqual(changes["proposal.pptx#flow"]["action"], "update")
        self.assertEqual(changes["proposal.pptx#visual.page-7.arrow-1"]["action"], "review")
        edge = changes["flow.drawio#e1"]
        self.assertEqual(edge["action"], "review")
        self.assertEqual(edge["before"], refs[:2])
        self.assertEqual(edge["after"], [f"ledger.json#/flow/nodes/0@{digest(revised['flow'][0])}", refs[1]])
        self.assertEqual(changes["flow.drawio#n1"]["action"], "keep")
        self.assertEqual(changes["flow.drawio#e2"]["action"], "keep")

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is required for real media")
    def test_update_media(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            case, old, new = root / "case", root / "before", root / "after"
            self.assertEqual(command("demo", "--case", "bakery", "--media", "--out", case)["status"], "ok")
            command("media-set", case, "--out", old)
            store = Workspace(case)
            key = command("preview", case, "AS-002", "0.25", "--reason", "Fictional margin")["result"]["change_id"]
            api = Service(store, confirm=lambda *_: True)
            self.assertEqual(api.invoke(request(store.read(), "approval.record", challenge_id=key,
                                               response="approve"))["status"], "ok")
            self.assertEqual(command("apply", case, key)["status"], "ok")
            with self.assertRaises(Problem):
                command("media-set", case, "--check", old)
            delta = command("refresh", case)
            rows = delta["media_elements"]
            self.assertEqual({k for k, row in rows.items() if row["action"] == "update"}, answer_key())
            self.assertEqual({k for k, row in rows.items() if "AS-002@1" in row["before"]}, answer_key())
            # Three slide steps and two arrows retain their own ledger bindings.
            self.assertEqual(sum(row["action"] == "keep" for row in rows.values()), 55)
            self.assertEqual(len(rows), 157)
            self.assertEqual(rows["flow.drawio#e1"]["action"], "keep")
            for key, entry in rows.items():
                if key.startswith("flow.drawio#"):
                    self.assertEqual(entry["action"], "keep")
                    self.assertTrue(entry["before"])
                    self.assertEqual(entry["before"], entry["after"])
            self.assertEqual(command("refresh", case, "--apply", delta["intent"])["status"], "ok")
            # A withdrawn right or interruption must not publish a partial review set.
            with patch("nexusmith.service.source_holds", return_value=["SRC-001@1"]), self.assertRaises(Problem):
                command("media-set", case, "--out", new)
            with patch("nexusmith.protection.check_output", side_effect=[None, Problem("GRANT_CHANGED")]), \
                    self.assertRaises(Problem):
                command("media-set", case, "--out", new)
            self.assertFalse(new.exists())
            command("media-set", case, "--out", new)
            self.assertTrue(command("media-set", case, "--check", new)["checked"])
            for folder, cost, decision in [(old, "21.62 months", "pass"), (new, "25.95 months", "fail")]:
                ledger = decode((folder / "ledger.json").read_bytes())
                self.assertEqual(ledger["verdict"], decision)
                self.assertEqual(ledger["entries"]["E-002"]["display"], cost)
                for filename in ("scene.json", "index.html", "dashboard.html", "comparison.vtt"):
                    self.assertIn(cost, (folder / filename).read_text())
            self.assertEqual((new / "flow.drawio").read_bytes(), (old / "flow.drawio").read_bytes())
            (new / "comparison.vtt").write_bytes((old / "comparison.vtt").read_bytes())
            with self.assertRaisesRegex(Problem, "STALE_MEDIA"):
                command("media-set", case, "--check", new)
            with self.assertRaises(Problem):
                command("media-set", case, "--out", new)
            self.assertEqual((new / "comparison.vtt").read_bytes(), (old / "comparison.vtt").read_bytes())
            spec = decode((ROOT / "examples/bakery.json").read_bytes())
            current = store.read()
            self.assertEqual(impact(spec, compute(spec), 1, current["brief"], result(current), 2), rows)
