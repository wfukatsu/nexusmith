"""Check the decision as delivered to readers, including the rejected options."""

import json
import re
import unittest
from io import BytesIO
from zipfile import ZipFile

from defusedxml import ElementTree

from nexusmith.brief import ROOT, compute
from nexusmith.render import render
from nexusmith.strategy import assess, load, native


def delivered_text(name, raw):
    if name.endswith(".md"):
        return raw.decode().lower()
    # Read visible text runs, including table cells, but never slide notes or metadata.
    with ZipFile(BytesIO(raw)) as package:
        return " ".join(
            run.text or ""
            for path in package.namelist()
            if re.fullmatch(r"word/document\.xml|ppt/slides/slide\d+\.xml", path)
            for run in ElementTree.fromstring(package.read(path)).iter()
            if run.tag.endswith("}t")
        ).lower()


class StrategyDeliveryTests(unittest.TestCase):
    def test_option_evidence_survives_delivery_and_amendment(self):
        data = load(ROOT / "examples/modernization.json")
        for revision in (1, 2):
            if revision == 2:
                data["facts"]["F-015"].update(value="380000000", revision=2)
                data["facts"]["AS-028"].update(value="15", revision=2)
            spec = native(data, assess(data))
            report = compute(spec, {"F-015": revision, "AS-028": revision})
            files = render(spec, report, revision)
            # Frozen five-year totals in millions of yen and the disqualifying axis.
            expected = {
                "retain": (300, "availability"),
                "stage": (394, None) if revision == 1 else (409, "months"),
                "replace": (430 if revision == 1 else 380, None),
            }
            for name in ("proposal.pptx", "proposal.docx", "analysis.md", "qa.md"):
                text = delivered_text(name, files[name])
                parts = re.split(r"\b(retain|stage|replace)\b", text)
                sections = list(zip(parts[1::2], parts[2::2], strict=True))
                for option, (millions, reason) in expected.items():
                    with self.subTest(revision=revision, file=name, option=option):
                        state = "failed" if reason else "eligible"
                        amount = rf"(?<!\d){millions}(?:,?000,?000|(?:\.0+)?\s*m(?:illion)?)(?!\d)"
                        self.assertTrue(
                            any(
                                re.search(rf"\b{state}\b", fields)
                                and re.search(amount, fields)
                                and (not reason or reason in fields)
                                for key, fields in sections
                                if key == option
                            ),
                            f"Missing {option} decision, amount or failed constraint",
                        )
            comparison = report["strategy_comparison"]
            ledger = json.loads(files["ledger.json"])
            basis = set(ledger["entries"]["REC-001"]["basis_refs"])
            for axis in ("cost", "months", "availability"):
                with self.subTest(revision=revision, file="ledger.json", axis=axis):
                    required = {
                        comparison["options"][key]["refs"][axis] for key in expected
                    }
                    required.update(
                        comparison["rules"][axis][key]
                        for key in ("weight", "scale", "limit")
                    )
                    self.assertLessEqual(required, basis)
