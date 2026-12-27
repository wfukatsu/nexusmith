"""Blind, offline evaluation of recorded fictional migration trials."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import Problem, decode, encoded
from tests.modernization_live import EXPECTED, PIN
from tests.modernization_review import HOSTS, prepare, summarize


def read(path):
    return decode(path.read_bytes())


class Comparison(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.raw = Path(tmp.name)
        self.packet = self.raw / "private"
        for i, (role, host) in enumerate(HOSTS.items()):
            (self.raw / (role + ".json")).write_bytes(
                encoded(
                    {
                        "host": host,
                        "fixture": PIN,
                        "role": role,
                        "billed_cost": 100,
                    }
                )
            )
            (self.raw / (role + "-private.json")).write_bytes(
                encoded(
                    {
                        **EXPECTED,
                        "facts": ["F-015", "AS-028"],
                        "assessment": f"Observation {i}",
                    }
                )
            )
        with patch("tests.modernization_live.Host") as host:
            prepare(self.raw, self.packet)
            host.assert_not_called()
        self.form = self.packet / "review.json"
        self.keys = read(self.packet / "binding.json")["trials"]

    def test_blank_packet_never_supplies_missing_observations_or_charges(self):
        self.assertEqual(self.packet.stat().st_mode & 0o777, 0o700)
        for f in self.packet.iterdir():
            self.assertEqual(f.stat().st_mode & 0o777, 0o600)
        for filename in ("review.json", "answers.json"):
            raw = (self.packet / filename).read_text()
            self.assertNotRegex(raw, "solo|synthesis|finance|migration|codex|claude")
        rows = summarize(self.raw, self.packet)["comparison"]
        for group, count in (("lead_only", 1), ("specialists", 3)):
            self.assertEqual(rows[group]["missing_invoices"], count)
            self.assertIsNone(rows[group]["invoice_total_yen"])
            self.assertIsNone(rows[group]["major_omissions"])
            self.assertEqual(rows[group]["coverage"], "incomplete")
        with self.assertRaises(FileExistsError):
            prepare(self.raw, self.packet)

    def test_partial_billing_does_not_undercount_the_team(self):
        form = read(self.form)
        form["reviewer"] = "fixture-reviewer"
        for alias, row in form["observations"].items():
            row.update(
                human_seconds=70, rework_seconds=0, major_omissions=int(alias == "B")
            )
        self.form.write_bytes(encoded(form))
        bill = self.raw / "invoice.json"
        charges = {
            k: {"source": role, "yen": i}
            for i, (role, k) in enumerate(self.keys.items())
        }
        missing = charges.pop(self.keys["finance"])
        bill.write_bytes(encoded(charges))
        rows = summarize(self.raw, self.packet, [bill])["comparison"]
        self.assertEqual(
            rows["lead_only"]["invoice_total_yen"], charges[self.keys["solo"]]["yen"]
        )
        self.assertIsNone(rows["specialists"]["invoice_total_yen"])
        self.assertEqual(rows["specialists"]["coverage"], "incomplete")
        second = self.raw / "other.json"
        second.write_bytes(encoded({self.keys["finance"]: missing}))
        full = summarize(self.raw, self.packet, [bill, second, bill])
        self.assertFalse(full["delivery"])
        self.assertEqual(
            sum(row["invoice_total_yen"] for row in full["comparison"].values()), 6
        )
        self.assertEqual(
            sum(row["major_omissions"] for row in full["comparison"].values()), 1
        )
        self.assertEqual(full["comparison"]["specialists"]["coverage"], "recorded")

    def test_invalid_review_or_stale_evidence_stops_reconciliation(self):
        blank = read(self.form)
        blank["observations"]["A"]["human_seconds"] = 2
        self.form.write_bytes(encoded(blank))
        with self.assertRaisesRegex(Problem, "REVIEWER_REQUIRED"):
            summarize(self.raw, self.packet)
        blank["reviewer"] = "test"
        for value in (-1, True, 3):
            blank["observations"]["A"]["rework_seconds"] = value
            self.form.write_bytes(encoded(blank))
            with self.assertRaises(Problem):
                summarize(self.raw, self.packet)
        answer = self.raw / "finance-private.json"
        answer.write_bytes(encoded({**read(answer), "assessment": "Changed"}))
        with self.assertRaisesRegex(Problem, "STALE_COMPARISON"):
            summarize(self.raw, self.packet)
        answer.write_bytes(encoded({**read(answer), "baseline_months": 35}))
        with self.assertRaisesRegex(Problem, "TRIAL_MISMATCH"):
            prepare(self.raw, self.raw / "invalid")
        self.assertFalse((self.raw / "invalid").exists())

    def test_attempts_must_match_and_unrelated_invoices_are_rejected(self):
        bill = self.raw / "invoice.json"
        bill.write_bytes(encoded({"foreign": {"source": "wrong exercise", "yen": 0}}))
        with self.assertRaisesRegex(Problem, "UNKNOWN_ATTEMPT"):
            summarize(self.raw, self.packet, [bill])
        (self.raw / "migration.json").write_bytes(
            encoded({"role": "migration", "fixture": "other"})
        )
        with self.assertRaisesRegex(Problem, "INCOMPLETE_TRIAL"):
            summarize(self.raw, self.packet)
