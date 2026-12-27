"""The local portfolio exposes only fictional review artifacts with working links."""

import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import Problem, decode
from tests import fictional_portfolio as portfolio


def read(path):
    return decode(path.read_bytes())


class Portfolio(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "review"

    def test_offline_review_is_private_complete_and_not_approved(self):
        with patch("socket.socket.connect", side_effect=AssertionError("Network access")):
            result = portfolio.exercise(self.root)
        self.assertEqual(result, read(self.root / "summary.json"))
        self.assertEqual(result["actual_approvals"], 0)
        self.assertEqual(result["render_status"], "not_run")
        self.assertFalse(result["eligible_for_business_reporting"])
        self.assertFalse(result["delivery"])
        self.assertEqual(result["distribution"], "held")
        self.assertEqual(result["cases"]["renewal"]["plan_c"], 515000)
        self.assertEqual(result["cases"]["bakery"]["payback_months"], ["21.62", "25.95"])
        self.assertEqual(result["cases"]["modernization"]["stage_months"], [36, 51])
        self.assertEqual(result["cases"]["modernization"]["holds"], ["counsel-review"])
        self.assertEqual(read(self.root / "bakery/ledger.json")["verdict"], "fail")
        for filename in ("analysis.md", "qa.md"):
            bakery = (self.root / "bakery" / filename).read_text()
            self.assertIn("net new orders, waste and labor", bakery)
            self.assertIn("Reassess if downside payback meets the target.", bakery)
            self.assertIn("another plan costs less or ties", (self.root / "renewal" / filename).read_text())
        self.assertIsNone(read(self.root / "performance/summary.json")["summary"]["measured_yen"])
        html = (self.root / "index.html").read_text()
        links = re.findall(r'href="([^"]+)"', html)
        self.assertGreater(len(links), 25)
        for link in links:
            self.assertNotIn(":", link)
            self.assertTrue((self.root / link).resolve().is_relative_to(self.root.resolve()))
            self.assertTrue((self.root / link).is_file(), link)
        for token in ("$renewal", "<script", ".mp4", ".pdf"):
            self.assertNotIn(token, html)
        for token in ("51.5", "25.95", "16.22", "3.8", "900", "540", "40 → 45", "77 → 74"):
            self.assertIn(token, html)
        for path in [self.root, *self.root.rglob("*")]:
            self.assertEqual(path.stat().st_mode & 0o777, 0o700 if path.is_dir() else 0o600, path)
            self.assertFalse(path.is_symlink())
            self.assertNotIn(path.suffix, {".sqlite", ".sqlite3", ".db", ".key"})
            self.assertNotIn(path.name, {"review.json", "state.json", "approval.json"})
        with self.assertRaises(FileExistsError):
            portfolio.exercise(self.root)
        self.assertEqual(result, read(self.root / "summary.json"))

    def test_failed_reference_does_not_count_twice_or_open_the_current_proposal(self):
        for case, pages, data in (("missing", [1], b""), ("partial", [], b"%PDF-partial"), ("valid", [1], b"%PDF-ok")):
            with self.subTest(case=case):
                root = self.root / case
                folder = root / "renewal"
                folder.mkdir(parents=True)
                for filename in portfolio.FILES.values():
                    (folder / filename).write_bytes(b"fixture")
                reports = {
                    "slides": {"pages": [1], "issues": [], "elements": {}},
                    "reference": {"pages": pages, "issues": [], "elements": {}},
                }
                assets = {"reference.pdf": data, "slides.pdf": b"%PDF-slide"}
                target = root / "visual" / "renewal"
                with patch.object(portfolio, "deck"), patch.object(
                    portfolio.visual_qa, "render_pages", return_value=(reports, assets)
                ):
                    view = portfolio.render_case(folder, target, {"flow": []}, {}, 1)
                valid = case == "valid"
                self.assertEqual(view["issues"], [])
                self.assertEqual(view["comparison"], "checked" if valid else "blocked")
                self.assertEqual(len(view["reference_issues"]), 0 if valid else 1)
                self.assertEqual((target / "reference.pdf").is_file(), valid)
                metrics = portfolio.fictional_performance.exercise(root / "performance")
                summary = {
                    "cases": {
                        "renewal": {"plan_c": 515000, "plan_b": 525000, "ceiling": 550000},
                        "bakery": {"base_months": "16.22", "daily_orders": [40, 25], "payback_months": ["21.62", "25.95"],
                                   "target_months": 24, "media": None},
                        "modernization": {"stage_months": [36, 51], "deadline": 48, "stage_yen": [394000000, 409000000],
                                          "replacement_months": 24, "replacement_yen": 380000000},
                    },
                    "visuals": {"renewal": view}, "roles": 83, "answers": 166, "current_pages": 1,
                    "reference_pages": int(valid), "current_issues": 0, "reference_issues": int(not valid),
                }
                page = portfolio.overview(root, summary, metrics)
                self.assertEqual('href="visual/renewal/reference.pdf"' in page, valid)
                self.assertNotIn('href="renewal/proposal.pptx" data-unavailable', page)
                self.assertIn('href="visual/renewal/slides.pdf"', page)
                self.assertNotIn("$renewal_reference", page)

    def test_interruption_and_dangling_link_leave_no_output(self):
        def fail(scratch, root, render):
            (root / "partial").write_text("incomplete")
            raise RuntimeError("interrupted")

        with patch.object(portfolio, "assemble", side_effect=fail), self.assertRaises(RuntimeError):
            portfolio.exercise(self.root)
        self.assertEqual(list(self.root.parent.iterdir()), [])
        self.root.symlink_to(self.root.parent / "missing")
        with self.assertRaises(FileExistsError):
            portfolio.exercise(self.root)
        self.assertTrue(self.root.is_symlink())
        self.assertFalse(self.root.exists())

    def test_approval_leak_blocks_assembly(self):
        with (
            patch.object(portfolio, "cases", return_value=({}, {})),
            patch.object(portfolio.fictional_controls, "exercise", return_value={"fictional": True}),
            patch.object(portfolio.fictional_quality, "exercise", return_value={"fictional": True}),
            patch.object(portfolio.fictional_release, "exercise", return_value={"fictional": True, "actual_approvals": 1}),
            self.assertRaises(Problem) as raised,
        ):
            portfolio.exercise(self.root)
        self.assertEqual(raised.exception.code, "FICTIONAL_ONLY")
        self.assertFalse(self.root.exists())
