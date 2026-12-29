"""Offline tests for paired judgment and its boundary with individual acceptance."""

import os
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith import judge_policy as policy
from nexusmith import judging
from nexusmith.brief import Problem, decode, digest, encoded
from nexusmith.cli import parser
from nexusmith.evaluation import CASE, RUBRIC, assignment

DATA = Path(__file__).parent / "fixtures" / "judging"
PASS = dict.fromkeys(RUBRIC, 2) | {"critical": False, "rationale": "Sufficient."}


def respond(prompt, schema, _):
    packet = decode(prompt.splitlines()[-1].encode())
    assert set(packet) <= {"sources", "remit", "answer", "statements"}
    assert "id" not in packet["remit"]
    result = PASS.copy()
    if "checks" in schema["properties"]:
        checks = {}
        for key, statement in packet["statements"].items():
            if statement["field"] == "finding":
                checks[key] = {
                    "relation": "supported",
                    "ref": "M1",
                    "quote": packet["sources"]["M1"],
                }
            else:
                checks[key] = {"relation": "nonfactual", "ref": "", "quote": ""}
        result.update(checks=checks, missing_duty=False, correction="none")
    return result, {"input_tokens": 4, "output_tokens": 7}


def individual(fingerprint, **changes):
    return {
        **{k: 2 for k in RUBRIC},
        "critical": False,
        "answer_digest": fingerprint,
        "reviewer": "fixture-reviewer",
        "review_method": "individual",
        **changes,
    }


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.before = {slot: dict(PASS) for slot in (*policy.SLOTS, "source")}
        self.after = deepcopy(self.before)

    def decision(self):
        return policy.classify(self.before, self.after)

    def test_any_dimension_drop_reopens_even_if_every_mark_passed(self):
        self.assertEqual(self.decision()["action"], "candidate")
        for slot in self.after:
            for axis in RUBRIC:
                self.after[slot][axis] = 1
                result = self.decision()
                self.assertEqual(result["action"], "review")
                self.assertEqual(
                    result["declines"]["source" if slot == "source" else "panel"],
                    [axis],
                )
                self.after[slot][axis] = 2

    def test_disagreement_and_critical_override_majority(self):
        self.after["claude-2"]["scope"] = 0
        self.assertIn("panel", self.decision()["reasons"])
        self.after["source"]["critical"] = True
        self.assertEqual(self.decision()["action"], "hold")
        self.after["source"]["critical"] = 1
        with self.assertRaisesRegex(Problem, "INCOMPLETE_PANEL"):
            self.decision()
        del self.after["source"]
        with self.assertRaisesRegex(Problem, "INCOMPLETE_PANEL"):
            self.decision()

    def test_case_controls(self):
        items = judging.load(DATA / "calculations.json")
        self.assertEqual(len({r["id"] for r in items}), 12)
        for item in items:
            with self.subTest(item["id"]):
                answer = {
                    "finding": item["finding"],
                    "refs": ["A", "B"],
                    "calculations": [item["calculation"]],
                }
                self.assertEqual(
                    policy.arithmetic(answer, item["sources"]), item["expected"]
                )

    def test_missing_calculation_cannot_silently_pass(self):
        pair = judging.load(DATA / "fee-error.json")
        del pair["candidate"]["calculations"]
        errors = judging.validate(pair)["candidate"]
        self.assertEqual(errors, ["unverified_number"])
        self.assertEqual(
            policy.classify(self.before, self.after, errors=errors)["action"], "hold"
        )

    def test_comparisons_require_both_sides_and_separate_missing_from_zero(self):
        verdict = self.decision()
        one = policy.compare_human(verdict, PASS, None)
        self.assertFalse(one["compared"])
        old = dict(PASS, scope=1)
        omitted = policy.compare_human(verdict, old, dict(PASS, critical=True))
        dropped = policy.compare_human(verdict, PASS, old)
        held = dict(verdict, action="hold")
        rows = [{"verdict": verdict, "human": h} for h in (one, omitted, dropped)]
        self.assertIsNone(policy.summary(rows[:1])["critical_miss_rate"])
        rows.append({"verdict": held, "human": policy.compare_human(held, old, PASS)})
        stats = policy.summary(rows)
        self.assertEqual((stats["critical_miss_rate"], stats["false_passes"]), (1, 2))
        self.assertEqual((stats["unnecessary_reviews"], stats["pending"]), (1, 1))

    def test_calibration_counts_individual_pairs_and_rejects_one_false_pass(self):
        def audit(action, critical):
            verdict = {"action": action}
            return {
                "verdict": verdict,
                "human": policy.compare_human(
                    verdict, PASS, dict(PASS, critical=critical)
                ),
            }

        n = policy.MIN_AUDITS
        self.assertLess(1 - 0.05 ** (1 / n), 0.05)
        self.assertGreater(1 - 0.05 ** (1 / (n - 1)), 0.05)
        positives = [audit("candidate", False) for _ in range(n)]
        negatives = [audit("hold", True) for _ in range(n)]
        for rows in (
            positives + negatives[1:],
            negatives + positives[1:],
            positives + negatives + [audit("candidate", True)],
        ):
            self.assertFalse(policy.calibration(rows)["eligible"])
        ready = policy.calibration(positives + negatives)
        self.assertTrue(ready["eligible"])
        self.assertEqual(policy.authorize(positives[0], ready), "human_recorded")
        current = {
            "verdict": {"action": "candidate"},
            "human": {"individual": 0},
            "family": "00000001",
        }
        self.assertEqual(policy.authorize(current, None), "shadow")
        self.assertEqual(policy.authorize(current, ready), "ai_approved")
        self.assertEqual(
            policy.authorize(dict(current, family="0000000a"), ready), "audit_due"
        )
        current["verdict"]["action"] = "hold"
        self.assertEqual(policy.authorize(current, ready), "withheld")
        with self.assertRaisesRegex(Problem, "INCOMPLETE_AUDIT"):
            policy.calibration([current | {"human": {"compared": False}}])


@patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
class PairedJudging(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "pair.json"
        self.folder = self.root / "run"
        self.pair = judging.load(DATA / "recovery.json")
        self.path.write_bytes(encoded(self.pair))
        self.cli = parser()
        mock = patch("nexusmith.judging.Host")
        self.host = mock.start()
        self.addCleanup(mock.stop)
        self.host.return_value.structured.side_effect = respond

    def command(self, *arguments):
        args = self.cli.parse_args(["judge", *map(str, arguments)])
        return args.handler(args)

    def live(self):
        return self.command("--live", self.path, "--out", self.folder)

    def test_benchmark_import_requires_matching_fictional_trials(self):
        guide, prompt = assignment("U06")
        old = {
            "id": "old",
            "case": digest(CASE),
            "guide": guide["id"],
            "role": "U06",
            "host": "codex",
            "model": "fictional",
            "seconds": 1,
            "prompt": digest(prompt),
            "answer": dict(self.pair["baseline"], refs=["F-001"]),
        }
        new = dict(old, id="new", answer=dict(self.pair["candidate"], refs=["F-002"]))
        new_file = self.root / "new.json"
        self.path.write_bytes(encoded({"trial": old}))

        def prepare(row):
            new_file.write_bytes(encoded({"trial": row}))
            return self.command(
                "--from-trials", self.path, new_file, "--out", self.folder
            )

        for row in (old, dict(new, model="changed"), dict(new, prompt="wrong")):
            with self.assertRaises(Problem):
                prepare(row)
        self.assertFalse(self.folder.exists())
        self.assertEqual(prepare(new)["calls"], 0)
        self.assertEqual(
            judging.load(self.folder / "pair.json")["candidate"], new["answer"]
        )
        self.host.assert_not_called()

    def test_round_trip_is_blind_local_and_cannot_count_ai_as_human(self):
        live = self.live()
        self.assertEqual(live["calls"], 10)
        self.assertEqual(live["quality_decision"], "shadow")
        self.assertEqual(self.host.return_value.structured.call_count, 10)
        self.assertEqual(self.folder.stat().st_mode & 0o777, 0o700)
        for f in self.folder.iterdir():
            self.assertEqual(f.stat().st_mode & 0o777, 0o600)
        page = (self.folder / "review.html").read_text()
        self.assertNotRegex(
            page, "claude|codex|baseline-source|Sufficient[.]|ai_approved"
        )
        self.host.reset_mock()
        self.assertEqual(self.command("--check", self.folder), dict(live, calls=0))
        self.host.assert_not_called()
        self.assertNotIn("M1 confirms", str(live))
        self.assertEqual(live["comparison"]["individual_ratings"], 0)

    def test_retains_mechanical_defect_even_if_all_models_pass(self):
        data = DATA / "fee-error.json"
        self.assertEqual(
            self.command("--preflight", data)["checks"]["candidate"],
            ["arithmetic_mismatch"],
        )
        self.host.assert_not_called()
        result = self.command("--live", data, "--out", self.folder)
        self.assertEqual(result["verdict"]["action"], "correct")
        self.assertEqual(result["quality_decision"], "withheld")

    def test_blocked_input_never_launches(self):
        with (
            patch.dict(os.environ, NEXUSMITH_AUTHORITY="managed"),
            patch.object(judging, "load") as load,
        ):
            with self.assertRaisesRegex(Problem, "AUTHORITY_REQUIRED"):
                self.live()
            load.assert_not_called()
        with self.assertRaisesRegex(Problem, "JUDGE_CALL_LIMIT"):
            self.command("--live", self.path, "--out", self.folder, "--max-calls", 9)
        self.pair["fictional"] = False
        self.path.write_bytes(encoded(self.pair))
        with self.assertRaisesRegex(Problem, "INVALID_JUDGE_PAIR"):
            self.live()
        self.pair["fictional"] = True
        self.pair["candidate"]["refs"].append("M3")
        self.path.write_bytes(encoded(self.pair))
        with self.assertRaisesRegex(Problem, "INVALID_ANSWER"):
            self.live()
        self.host.assert_not_called()
        self.assertFalse(self.folder.exists())

    def test_source_anchor_is_mandatory_and_cannot_point_to_the_remit(self):
        def bad_quote(*args):
            result, usage = respond(*args)
            if "checks" in result:
                result["checks"]["s1"]["quote"] = "An invented quote"
            return result, usage

        self.host.return_value.structured.side_effect = bad_quote
        with self.assertRaisesRegex(Problem, "UNVERIFIED_QUOTE"):
            self.live()
        self.assertFalse((self.folder / "result.json").exists())
        for _, _, _, schema in judging.jobs(self.pair):
            if "checks" in schema["properties"]:
                choices = schema["properties"]["checks"]["properties"]["s1"][
                    "properties"
                ]["ref"]["enum"]
                self.assertEqual(set(choices), {"", "M1", "M2"})

    def test_source_omission_or_unsupported_claim_is_not_a_pass(self):
        answer = self.pair["candidate"]
        for label in ("contradicted", "insufficient", "nonfactual", "supported"):
            check = {
                "relation": label,
                "ref": "M1",
                "quote": self.pair["sources"]["M1"],
            }
            if label == "nonfactual":
                check.update(ref="", quote="")
            mark = {
                "missing_duty": label == "supported",
                "checks": {"s1": check},
                "correction": "Check.",
            }
            flags = judging.source_issues(mark, answer, self.pair["sources"])
            self.assertTrue(flags)
            self.assertIn(
                {"nonfactual": "no_supported_finding", "supported": "missing_duty"}.get(
                    label, label
                ),
                flags,
            )

    def test_tampering_missing_calls_and_changed_role_cannot_be_replayed(self):
        self.live()
        self.host.reset_mock()
        path = self.folder / "candidate-claude-1.json"
        row = judging.load(path)
        with (
            patch.dict(judging.MODELS, claude="changed"),
            self.assertRaisesRegex(Problem, "INVALID_JUDGE_RECEIPT"),
        ):
            self.command("--check", self.folder)
        path.write_bytes(encoded(dict(row, answer=dict(row["answer"], accuracy=1))))
        with self.assertRaisesRegex(Problem, "JUDGE_RESULT_CHANGED"):
            self.command("--check", self.folder)
        path.unlink()
        with self.assertRaisesRegex(Problem, "UNMATCHED_ATTEMPTS"):
            self.command("--check", self.folder)
        self.host.assert_not_called()

    def test_individual_replay_rejects_machine_bulk_and_stale_grades(self):
        self.live()
        _, fingerprints, aliases = judging.blind_pack(self.pair)
        ratings = self.root / "individual.json"

        def compare(entries):
            ratings.write_bytes(encoded(entries))
            return self.command("--check", self.folder, "--ratings", ratings)

        a, b = [aliases[s] for s in policy.SIDES]
        one = {a: individual(fingerprints[a])}
        partial = compare(one)
        self.assertEqual(partial["quality_decision"], "awaiting_other_side")
        self.assertEqual(partial["comparison"]["compared"], 0)
        result = compare({**one, b: individual(fingerprints[b], critical=True)})
        self.assertEqual(result["comparison"]["critical_miss_rate"], 1)
        self.assertFalse(result["human"]["agrees"])
        self.assertEqual(result["quality_decision"], "human_recorded")
        for entry in (dict(one[a], kind="ai"), dict(one[a], review_method="bulk")):
            with self.assertRaisesRegex(Problem, "INVALID_INDIVIDUAL_RATING"):
                compare({a: entry})
        with self.assertRaisesRegex(Problem, "STALE_RATING"):
            compare({b: one[a]})

    def test_audits_must_be_distinct_complete_and_same_scope(self):
        self.live()
        self.pair["sources"]["M2"] += " The record was archived in May."
        other = self.root / "audit"
        judging.run(other, pair=self.pair)
        _, fingerprints, _ = judging.blind_pack(self.pair)
        records = {key: individual(value) for key, value in fingerprints.items()}
        ratings = self.root / "grades.json"
        ratings.write_bytes(encoded(records))
        path = self.root / "list.json"
        entry = {"run": "audit", "ratings": "grades.json"}

        def attempt(data):
            path.write_bytes(encoded(data))
            return self.command("--check", self.folder, "--approve-with", path)

        self.host.reset_mock()
        result = attempt([entry])
        self.assertFalse(result["calibration"]["eligible"])
        self.assertEqual(result["quality_decision"], "shadow")
        for entries in ([entry, entry], [dict(entry, run="run")]):
            with self.assertRaisesRegex(Problem, "AUDIT_OVERLAP"):
                if entries[0]["run"] == "run":
                    (self.root / "grades.json").write_bytes(encoded({}))
                attempt(entries)
        with self.assertRaisesRegex(Problem, "INCOMPLETE_AUDIT"):
            attempt([entry])
        with self.assertRaisesRegex(Problem, "INVALID_AUDITS"):
            attempt({"eligible": True})
        self.host.assert_not_called()
        self.pair["language"] = "ja"
        judging.run(self.root / "language", pair=self.pair)
        with self.assertRaisesRegex(Problem, "AUDIT_SCOPE_CHANGED"):
            attempt([dict(entry, run="language")])

    def test_promotion_only_for_fully_verified_scope_and_never_counts_as_a_grade(self):
        self.live()
        entries = []
        for name, critical in (("control", True), ("accepted", False)):
            pair = deepcopy(self.pair)
            pair["sources"]["M2"] += " Record type " + name + "."
            if critical:
                pair["candidate"]["finding"] += " It saved 7300 JPY."
            judging.run(self.root / name, pair=pair)
            _, fingerprints, aliases = judging.blind_pack(pair)
            grades = {k: individual(fp) for k, fp in fingerprints.items()}
            grades[aliases["candidate"]]["critical"] = critical
            (self.root / (name + ".json")).write_bytes(encoded(grades))
            entries.append({"run": name, "ratings": name + ".json"})
        path = self.root / "audits.json"
        path.write_bytes(encoded(entries))
        self.host.reset_mock()
        arguments = ("--check", self.folder, "--approve-with", path)
        self.assertEqual(self.command(*arguments)["quality_decision"], "shadow")
        with patch.object(policy, "MIN_AUDITS", 1):
            result = self.command(*arguments)
        self.assertEqual(result["quality_decision"], "ai_approved")
        self.assertTrue(result["calibration"]["eligible"])
        self.assertEqual(result["comparison"]["individual_ratings"], 0)
        self.assertEqual(result["kind"], "ai")
        self.host.assert_not_called()
