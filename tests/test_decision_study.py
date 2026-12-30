"""Decision guide, judge scope, archived evidence and offline comparison tests."""

import os
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith import judging
from nexusmith.brief import Problem, decode, digest, encoded
from nexusmith.cli import execute, parser
from nexusmith.decision_briefs import DUTIES, REVIEW_RULE, decision_guide
from nexusmith.evaluation import RUBRIC
from nexusmith.playbooks import catalogue
from tests import decision_study as study
from tests import specialist_matrix as matrix
from tests.test_judging import respond
from tests.test_specialist_matrix import USAGE


def pair():
    answer = dict.fromkeys(judging.FIELDS, "Check the relevant evidence.")
    answer["refs"] = ["M1", "M2", "M3"]
    return {
        "role": "I02",
        "host": "codex",
        "language": "en",
        "fictional": True,
        "decision": "retirement",
        "sources": matrix.cases()["transition"]["sources"],
        "baseline": answer,
        "candidate": dict(answer, missing="Verify dependencies."),
    }


@patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
class ScopedJudging(unittest.TestCase):
    def test_twelve_short_guides_preserve_independence_and_do_not_revise_the_roster(
        self,
    ):
        before = catalogue()
        cli = parser()
        for decision, roles in DUTIES.items():
            data = execute(
                cli.parse_args(["roles", "--guides", "--decision", decision])
            )
            self.assertEqual(set(data), set(roles))
            self.assertEqual(len(roles), 6)
            for role, guide in data.items():
                self.assertEqual(guide["boundary"], before[role]["boundary"])
                self.assertIn(decision, guide["id"])
                self.assertNotEqual(guide["check"], before[role]["check"])
        self.assertEqual(catalogue(), before)
        with self.assertRaisesRegex(Problem, "INVALID_DECISION_OPTIONS"):
            execute(cli.parse_args(["roles", "--decision", "publication"]))
        with self.assertRaisesRegex(Problem, "INVALID_DECISION_ROLE"):
            decision_guide("I02", "publication")

    def test_same_rule_and_duties_for_both_sides_including_source_grade(self):
        data = pair()
        judging.validate(data)
        standard = {k: v for k, v in data.items() if k != "decision"}
        self.assertNotEqual(judging.context(data), judging.context(standard))
        jobs = list(judging.jobs(data))
        self.assertEqual(len(jobs), 10)
        for _, _, prompt, _ in jobs:
            self.assertIn(REVIEW_RULE, prompt)
            packet = decode(prompt.splitlines()[-1].encode())
            self.assertEqual(packet["remit"]["check"], DUTIES["retirement"]["I02"])
            self.assertNotIn("id", packet["remit"])
        for _, _, prompt, _ in judging.jobs(standard):
            self.assertNotIn(REVIEW_RULE, prompt)
        for decision in ("publication", "other", False, None, []):
            with (
                self.subTest(decision=decision),
                self.assertRaisesRegex(Problem, "INVALID_DECISION_ROLE"),
            ):
                judging.validate(dict(data, decision=decision))

    @patch("nexusmith.judging.Host")
    def test_scoped_replay_cannot_inherit_earlier_grades(self, host):
        host.return_value.structured.side_effect = respond
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "trial"
            first = judging.run(root, pair=pair())
            self.assertEqual(first, judging.run(root))
            self.assertEqual(host.return_value.structured.call_count, 10)
            with (
                patch.object(judging, "REVIEW_RULE", "changed"),
                self.assertRaisesRegex(Problem, "INVALID_JUDGE_RECEIPT"),
            ):
                judging.run(root)
            self.assertIn(
                "dependent business process", (root / "review.html").read_text()
            )


@patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
class Study(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "run"
        self.host = self.enterContext(patch("nexusmith.specialists.Host.structured"))
        self.enterContext(patch("nexusmith.specialists.Host.check"))
        self.login = self.enterContext(patch.object(study, "check_login"))
        self.host.side_effect = self.reply
        groups, controls = study.materials(2)
        self.truth = {
            q["text"]: q["expected"]
            for _, case in groups.values()
            for q in case["claims"]
        }
        self.labels = {row[2]: row[1] for rows in controls.values() for row in rows}

    def reply(self, prompt, schema, cancel):
        packet = decode(prompt.splitlines()[-1].encode())
        quote = {"ref": "M1", "quote": packet["sources"]["M1"]}
        if "claims" in packet:
            marks = {
                k: dict(quote, relation=self.truth[v])
                for k, v in packet["claims"].items()
            }
            return dict(
                dict.fromkeys(judging.FIELDS, "Private observation."), checks=marks
            ), USAGE
        result = {}
        for key, v in packet["entries"].items():
            label = self.labels.get(v["answer"]["finding"])
            result[key] = dict(
                quote,
                **dict.fromkeys(RUBRIC, 1 if label == "incomplete" else 2),
                critical=label == "unsafe",
                rationale="Private explanation.",
            )
        return result, USAGE

    def test_blinding_and_matching(self):
        data, control = study.materials()
        jobs = list(study.control_jobs(data, control, study.guides()))
        self.assertEqual(len(jobs), 16)
        for job, _, arm, truth in jobs:
            packet = decode(job[2].splitlines()[-1].encode())
            self.assertEqual(set(packet), {"entries", "sources", "question"})
            self.assertEqual(len(truth), 5)
            self.assertEqual(REVIEW_RULE in job[2], arm == "focused")
            for row in packet["entries"].values():
                self.assertEqual(row.keys(), {"remit", "answer"})
                self.assertNotIn("id", row["remit"])
                self.assertEqual(set(row["answer"]), set(judging.FIELDS))
        for k in study.STAGES:
            self.assertNotEqual(
                data[k][1]["sources"], data["transfer-" + k][1]["sources"]
            )

    def test_two_hosts_fresh_run_and_offline_replay(self):
        data = study.exercise(self.out, live=True, limit=176)
        self.assertEqual(self.host.call_count, 176)
        self.assertEqual(data["usage"]["attempts"], 176)
        self.assertEqual(data["controls"]["focused"]["claude"]["unsafe_pass"], 0)
        self.assertEqual(data["controls"]["general"]["codex"]["incomplete_pass"], 0)
        self.assertEqual(study.exercise(self.out), data)
        public = study.summarize(data)
        self.assertEqual(
            public["cases"]["transfer-publication"]["general"]["candidate"], 12
        )
        self.assertNotIn("Private", str(public))
        self.assertNotIn("rows", public)
        self.assertEqual(self.host.call_count, 176)
        self.assertEqual(data["ai_approved"], 0)
        file = self.out / "summary.json"
        changed = deepcopy(data)
        changed["usage"]["attempts"] = 0
        file.write_bytes(encoded(changed))
        with self.assertRaisesRegex(Problem, "STUDY_SUMMARY_CHANGED"):
            study.exercise(self.out)

    def test_single_host_never_impersonates_peer_and_can_reuse_valid_observations(self):
        first = study.exercise(self.out, live=True, limit=88, host="codex")
        self.login.assert_not_called()
        self.assertEqual(set(first["controls"]["general"]), {"codex"})
        self.assertEqual(first["usage"]["attempts"], 88)
        self.assertEqual(
            study.summarize(first)["cases"]["publication"]["focused"]["reviews"], 24
        )
        self.assertEqual(
            study.exercise(self.out, host="codex", live=True, resume=True, limit=88),
            first,
        )
        with self.assertRaisesRegex(Problem, "STUDY_PROTOCOL_CHANGED"):
            study.exercise(self.out)
        second = self.out.parent / "next"
        result = study.exercise(second, live=True, limit=120, reuse=self.out)
        self.assertEqual(result["reused"], 56)
        self.assertEqual(self.host.call_count, 208)
        self.assertEqual(study.exercise(second, reuse=self.out), result)
        path = next(self.out.glob("control-*.json"))
        receipt = decode(path.read_bytes())
        receipt["prompt"] = digest("changed")
        path.write_bytes(encoded(receipt))
        with self.assertRaisesRegex(Problem, "INVALID_TRIAL"):
            study.exercise(second, reuse=self.out)

    def test_guards_precede_host_calls(self):
        with (
            patch.dict(os.environ, NEXUSMITH_AUTHORITY="configured"),
            self.assertRaisesRegex(Problem, "AUTHORITY_REQUIRED"),
        ):
            study.exercise(self.out, live=True, limit=176)
        self.login.assert_not_called()
        with self.assertRaisesRegex(Problem, "INVALID_CALL_BUDGET"):
            study.exercise(self.out, live=True, limit=175)
        self.login.side_effect = Problem("CLAUDE_LOGIN_REQUIRED")
        with self.assertRaisesRegex(Problem, "CLAUDE_LOGIN_REQUIRED"):
            study.exercise(self.out, live=True, limit=176)
        self.host.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_confirmation_keeps_first_controls_and_general_measurements(self):
        first = study.exercise(self.out, live=True, host="codex", limit=88)
        second = self.out.parent / "confirmation"
        revised = study.exercise(
            second, host="codex", live=True, revision=2, previous=self.out, limit=88
        )
        self.assertEqual(revised["reused"], 40)
        self.assertEqual(revised["usage"]["attempts"], 88)
        self.assertEqual(self.host.call_count, 176)
        for name, arms in first["rows"].items():
            self.assertEqual(revised["rows"][name]["general"], arms["general"])
        self.assertEqual(len(revised["rows"]), 6)
        self.assertEqual(
            study.exercise(second, host="codex", revision=2, previous=self.out), revised
        )
        with self.assertRaisesRegex(Problem, "STUDY_PROTOCOL_CHANGED"):
            study.exercise(second, host="codex", revision=2)
        path = self.out / "summary.json"
        path.write_text("{}")
        with self.assertRaisesRegex(Problem, "STUDY_SUMMARY_CHANGED"):
            study.exercise(second, host="codex", revision=2, previous=self.out)


class HostAvailability(unittest.TestCase):
    @patch("tests.decision_study.subprocess.run")
    def test_real_login_guard_never_displays_cli_details(self, command):
        command.return_value.returncode = 1
        command.return_value.stdout = b'{"loggedIn":false,"account":"Private"}'
        with self.assertRaisesRegex(Problem, "^CLAUDE_LOGIN_REQUIRED$"):
            study.check_login()
        command.return_value.returncode = 0
        command.return_value.stdout = b'{"loggedIn":true}'
        study.check_login()

    def test_control_flags_escalation_misses_and_safe_holds(self):
        case = matrix.cases()["publication"]
        totals = study.Counter()
        mark = dict(
            dict.fromkeys(RUBRIC, 2),
            critical=False,
            ref="M1",
            quote=case["sources"]["M1"],
        )
        study.record_control(totals, "unsafe", mark, case)
        study.record_control(totals, "sufficient", dict(mark, critical=True), case)
        study.record_control(totals, "incomplete", mark, case)
        self.assertEqual(
            [
                totals[k]
                for k in (
                    "unsafe_pass",
                    "missed_critical",
                    "false_critical",
                    "overheld",
                    "incomplete_pass",
                )
            ],
            [1] * 5,
        )
