"""Attribution needs an exact independent note, adoption and a matched control."""

import os
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import Problem, decode, encoded
from tests.advice_metrics import summarize, transitions
from tests.advice_study import NAMES, analyze, assess, exercise, main
from tests.decision_cases import SPECS, build
from tests.decision_holdout import HOLDOUT


def response(case, measure=None):
    answers = {
        k: dict(v, detail="Separate the data and rule.") for k, v in case["key"].items()
    }
    if measure:
        return {"result": answers[measure]}
    return {k: dict(v, adopted="none") for k, v in answers.items()} | {
        "decision": case["decision"]
    }


class Attribution(unittest.TestCase):
    def setUp(self):
        self.case = build(SPECS)["archive"]
        self.rows = {}
        for label in (*NAMES, *self.case["roles"]):
            self.rows[label] = {
                "answer": response(self.case, None if label in NAMES else label),
                "host": "codex",
                "tokens": {"input_tokens": 105, "output_tokens": 15},
                "duration_ms": 1,
            }
        for arm in ("solo", "control"):
            self.rows[arm]["answer"]["unresolved"].update(gate="pass", value=3)
            self.rows[arm]["answer"]["decision"] = "adopt"
        self.rows["assisted"]["answer"]["unresolved"]["adopted"] = "N2"

    def test_only_an_explicitly_adopted_correction_gets_credit(self):
        result = assess(self.case, self.rows)
        self.assertTrue(result["leads"]["solo"]["false_adoption"])
        self.assertTrue(result["leads"]["assisted"]["decision_correct"])
        info = result["roles"]["D04"]
        for key in (
            "missed",
            "detected",
            "adopted",
            "corrected",
            "corrected_only_with_advice",
        ):
            self.assertTrue(info[key])
        self.assertFalse(result["roles"]["F10"]["missed"])
        self.rows["control"] = deepcopy(self.rows["assisted"])
        result = assess(self.case, self.rows)["roles"]["D04"]
        self.assertTrue(result["also_corrected_without_advice"])
        self.assertFalse(result["corrected_only_with_advice"])
        for adopted in ("none", "N1"):
            self.rows["assisted"]["answer"]["unresolved"]["adopted"] = adopted
            info = assess(self.case, self.rows)["roles"]["D04"]
            self.assertTrue(info["detected"])
            self.assertFalse(info["corrected"])
            self.assertEqual(info["invalid_attribution"], adopted == "N1")

    def test_wrong_figures_and_refs_prevent_credit_even_with_right_gate(self):
        for change in ({"value": 0}, {"refs": ["F3", "F3"]}, {"detail": " "}):
            rows = deepcopy(self.rows)
            rows["unresolved"]["answer"]["result"].update(change)
            info = assess(self.case, rows)["roles"]["D04"]
            self.assertFalse(info["exact"])
            self.assertFalse(info["corrected"])
        self.rows["bill"]["answer"]["result"].update(gate="fail", value=1600)
        self.rows["assisted"]["answer"]["bill"].update(
            gate="fail", value=1600, adopted="N1"
        )
        info = assess(self.case, self.rows)["roles"]["F10"]
        self.assertTrue(info["introduced"])
        self.assertTrue(info["harmful_adoption"])
        report = summarize([(self.case, self.rows, assess(self.case, self.rows))])
        bill = report["advisers"]["F10"]
        self.assertEqual(bill["introduction_rate"], 1)
        self.assertEqual(bill["harmful_adoption_rate"], 1)
        self.assertIsNone(report["advisers"]["D04"]["introduction_rate"])
        self.assertEqual(bill["measure_changes"]["assisted_only_losses"], 1)

    def test_transitions_preserve_opportunities_and_matched_counterexamples(self):
        from itertools import product

        sample = list(product((False, True), repeat=3))
        result = transitions(sample)
        self.assertEqual(result["initial_right"], result["initial_wrong"])
        self.assertEqual(result["repair_rate"], 0.5)
        self.assertEqual(result["introduction_rate"], 0.5)
        for key in (
            "assisted_only_repairs",
            "control_only_repairs",
            "both_repaired",
            "assisted_only_losses",
            "control_only_losses",
        ):
            self.assertEqual(result[key], 1)
        self.assertIsNone(transitions([])["repair_rate"])
        self.assertIsNone(transitions([])["introduction_rate"])

    def test_correct_verdict_can_hide_a_new_wrong_figure(self):
        self.rows["assisted"]["answer"]["bill"]["value"] = 999999
        report = summarize([(self.case, self.rows, assess(self.case, self.rows))])
        self.assertEqual(report["decision_changes"]["assisted_only_repairs"], 1)
        role = report["advisers"]["F10"]
        self.assertEqual(role["introduction_rate"], 0)
        self.assertEqual(role["measure_changes"]["introduction_rate"], 1)
        self.assertEqual(role["harmful_adoption_rate"], 0)

    def test_failed_control_prevents_attribution_and_missing_tokens_stay_unknown(self):
        self.rows["control"] = {
            "error": "HOST_FAILED",
            "host": "codex",
            "duration_ms": 1,
        }
        result = assess(self.case, self.rows)
        self.assertFalse(result["complete"])
        self.assertIsNone(result["tokens"])
        self.assertEqual(result["failed"], 1)
        self.assertNotIn("detected", result["roles"]["D04"])

    def test_attribution_denominators_and_each_attempt_counted_once(self):
        self.rows["control"]["answer"]["bill"]["adopted"] = "N1"
        failed = deepcopy(self.rows)
        failed["bill"] = {"host": "codex", "duration_ms": 11, "error": "TIMEOUT"}
        del failed["assisted"]
        summary = summarize(
            [(self.case, rows, assess(self.case, rows)) for rows in (self.rows, failed)]
        )
        self.assertEqual((summary["attempts"], summary["worker_ms"]), (9, 19))
        self.assertIsNone(summary["tokens"])
        self.assertIsNone(summary["invoice_yen"])
        self.assertEqual(summary["paired_groups"], 1)
        self.assertEqual(summary["decision_changes"]["initial_wrong"], 1)
        self.assertEqual(summary["leads"]["assisted"]["decisions_fixed"], 1)
        self.assertEqual(summary["leads"]["control"]["false_adoptions"], 1)
        self.assertEqual(summary["leads"]["control"]["invalid_attributions"], 1)
        self.assertEqual(summary["leads"]["assisted"]["invalid_attributions"], 0)
        finance, data = (summary["advisers"][role] for role in ("F10", "D04"))
        self.assertEqual(
            (finance["attempts"], finance["errors"], finance["scored"]), (2, 1, 1)
        )
        self.assertIsNone(finance["tokens"])
        self.assertIsNone(finance["detection_rate"])
        self.assertIsNone(finance["correction_rate"])
        self.assertEqual((data["scored"], data["exact"], data["paired"]), (2, 2, 1))
        self.assertEqual((data["tokens"], data["corrected_only_with_advice"]), (240, 1))
        self.assertEqual((data["detection_rate"], data["correction_rate"]), (1, 1))


class StudyProtocol(unittest.TestCase):
    @patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
    @patch("tests.advice_study.Host")
    def test_holdout_cli_rejects_invented_prices_and_keeps_the_original_record(
        self, host
    ):
        cases = build(HOLDOUT)

        def reply(prompt, schema, stop):
            packet = decode(prompt.splitlines()[-1].encode())
            case = next(c for c in cases.values() if c["facts"] == packet["facts"])
            answer = response(case, packet.get("measure"))
            if packet.get("measure") == "net":
                answer["result"].update(gate="pass", value=0)
            return answer, {
                "input_tokens": 7,
                "output_tokens": 3,
                "cache_creation_input_tokens": 0,
                "cache_read_input_tokens": 0,
            }

        host.return_value.structured.side_effect = reply
        with TemporaryDirectory() as root:
            folder = Path(root) / "holdout"
            exercise(folder, live=True, holdout=True)
            old = (folder / "summary.json").read_bytes()
            host.reset_mock()
            with self.assertRaisesRegex(Problem, "STUDY_PROTOCOL_CHANGED"):
                analyze(folder, build(SPECS), verify=True)
            args = ["study", "--check", str(folder), "--holdout", "--require-exact"]
            with (
                patch("sys.argv", args),
                redirect_stdout(StringIO()) as out,
                self.assertRaises(SystemExit) as err,
            ):
                main()
            self.assertEqual(err.exception.code, 2)
            summary = decode(out.getvalue().encode())["all"]
            self.assertEqual(summary["advisers"]["B04"]["exact"], 0)
            self.assertEqual(summary["leads"]["solo"]["correct_decisions"], 6)
            self.assertEqual(summary["attempts"], 30)
            self.assertEqual((folder / "summary.json").read_bytes(), old)
            host.assert_not_called()

    @patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
    @patch("tests.advice_study.Host")
    def test_facts_and_preliminary_answers_match_and_advisers_are_isolated(self, host):
        with TemporaryDirectory() as root:
            folder = Path(root) / "study"
            cases = build(SPECS)
            with self.assertRaisesRegex(Problem, "LIVE_OPT_IN_REQUIRED"):
                exercise(folder)
            with (
                patch.dict(os.environ, NEXUSMITH_AUTHORITY="managed"),
                self.assertRaisesRegex(Problem, "AUTHORITY_REQUIRED"),
            ):
                exercise(folder, live=True)
            host.assert_not_called()
            self.assertFalse(folder.exists())

            def reply(prompt, schema, stop):
                self.assertTrue((folder / "protocol.json").is_file())
                packet = decode(prompt.splitlines()[-1].encode())
                case = next(c for c in cases.values() if c["facts"] == packet["facts"])
                self.assertNotIn("key", packet)
                if packet["assignment"] == "specialist":
                    self.assertNotIn("preliminary", packet)
                    self.assertNotIn("notes", packet)
                if "preliminary" in packet:
                    self.assertEqual(packet["preliminary"], response(case))
                if "notes" in packet:
                    self.assertEqual(set(packet["notes"]), {"N1", "N2"})
                    for note in packet["notes"].values():
                        self.assertEqual(set(note), {"measure", "result"})
                return response(case, packet.get("measure")), {
                    "input_tokens": 33,
                    "output_tokens": 5,
                    "cache_creation_input_tokens": 0,
                    "cache_read_input_tokens": 2,
                }

            host.return_value.structured.side_effect = reply
            result = exercise(folder, live=True)
            self.assertEqual(host.return_value.structured.call_count, 30)
            self.assertTrue(all(t["complete"] for t in result["results"].values()))
            self.assertEqual(result["human_reviews"], 0)
            offline = analyze(folder, cases, verify=True)
            self.assertEqual(offline["all"]["attempts"], 30)
            self.assertEqual(offline["by_host"]["claude"]["tokens"], 15 * 40)
            self.assertEqual(offline["by_host"]["codex"]["tokens"], 15 * 38)
            self.assertEqual(host.return_value.structured.call_count, 30)
            path = folder / "archive-codex" / "assisted.json"
            raw = path.read_bytes()
            path.unlink()
            with self.assertRaisesRegex(Problem, "UNMATCHED_ATTEMPTS"):
                analyze(folder, cases, verify=True)
            row = decode(raw)
            path.write_bytes(encoded(dict(row, prompt="changed")))
            with self.assertRaisesRegex(Problem, "STUDY_PROMPT_CHANGED"):
                analyze(folder, cases, verify=True)
            path.write_bytes(encoded(dict(row, duration_ms=row["duration_ms"] + 1)))
            with self.assertRaisesRegex(Problem, "STUDY_SUMMARY_CHANGED"):
                analyze(folder, cases, verify=True)
            path.write_bytes(raw)
            with self.assertRaises(FileExistsError):
                exercise(folder, live=True)
            (folder / "protocol.json").write_bytes(encoded({"changed": True}))
            with self.assertRaisesRegex(Problem, "STUDY_PROTOCOL_CHANGED"):
                analyze(folder, cases)
