"""Rechecks can veto a guide but must never inflate the new paired comparison."""

import os
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from checks import specialist_improvement as loop
from checks import specialist_retest as aggregate
from nexusmith.brief import Problem, decode
from nexusmith.decision_briefs import retest_guide
from nexusmith.playbooks import catalogue
from tests import decision_followup as prior
from tests import decision_probe as probe
from tests import decision_retest as retest
from tests import decision_study as study
from tests import test_decision_study as originals


class Retest(unittest.TestCase):
    def setUp(self):
        self.baseline = decode(loop.baseline.BASELINE.read_bytes())

    def test_fixed_scope_and_original_remit(self):
        roster = catalogue()
        result = loop.cycle(self.baseline, revision=4)
        self.assertEqual(result["new_run_calls"], 278)
        self.assertEqual(len(result["proposed"]), 14)
        groups, _, books = study.design(revision=4)
        earlier = decode(prior.FIXTURE.read_bytes())
        for name, roles in retest.REPEATS.items():
            _, case = groups["repeat-" + name]
            self.assertEqual(case, dict(earlier[name], roles=list(roles)))
        for role, guide in result["proposed"].items():
            self.assertEqual(guide, books["focused"][role])
            self.assertEqual(books["general"][role], roster[role])
            for field in ("question", "boundary", "pitfall"):
                self.assertEqual(guide[field], roster[role][field])
            self.assertEqual(
                sum(
                    role in c["roles"]
                    for name, (_, c) in groups.items()
                    if not name.startswith("repeat-")
                ),
                2,
            )
        for role, stage in (
            ("I07", "retirement"),
            ("C04", "data"),
            ("D08", "publication"),
        ):
            with self.assertRaisesRegex(Problem, "INVALID_DECISION_ROLE"):
                retest_guide(role, stage)
        with self.assertRaisesRegex(Problem, "INVALID_ROLE_SELECTION"):
            loop.cycle(self.baseline, roles=["D03"], revision=4)
        self.assertEqual(roster, catalogue())

    def test_repeated_sources_or_bad_amounts_block_generation(self):
        fresh = decode(retest.FIXTURE.read_bytes())
        for case, source, value in (
            ("transfer-transition", "M3", "140"),
            ("confirmation-transition", "M3", "118"),
            ("transfer-publication", "M2", "48"),
            ("confirmation-publication", "M1", "965"),
            ("transfer-data", "M1", "120"),
            ("confirmation-data", "M2", "230"),
        ):
            cases = deepcopy(fresh)
            cases[case]["sources"][source] = cases[case]["sources"][source].replace(
                value, "1" + value
            )
            with (
                self.subTest(case=case),
                self.assertRaisesRegex(Problem, "INCONSISTENT_AMOUNT"),
            ):
                retest.check_amounts(cases)
        old = decode(prior.FIXTURE.read_bytes())
        fresh["transfer-data"]["sources"]["M1"] = old["confirmation-data"]["sources"][
            "M2"
        ]
        with (
            patch.object(retest, "decode", side_effect=[old, fresh]),
            self.assertRaisesRegex(Problem, "INVALID_RETEST_CASE"),
        ):
            study.design(revision=4)

    @patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
    def test_supplement_is_separate_blind_and_never_promotes(self):
        host = originals.Study()
        self.addCleanup(host.doCleanups)
        host.setUp()
        for case in decode(prior.FIXTURE.read_bytes()).values():
            host.truth.update({c["text"]: c["expected"] for c in case["claims"]})
        with TemporaryDirectory() as temp:
            path = Path(temp) / "probe"
            with (
                patch.dict(os.environ, NEXUSMITH_AUTHORITY="managed"),
                self.assertRaisesRegex(Problem, "AUTHORITY_REQUIRED"),
            ):
                probe.exercise(path, live=True)
            host.host.assert_not_called()
            report = probe.exercise(path, live=True)
            self.assertEqual(report, probe.exercise(path))
            self.assertEqual(host.host.call_count, 8)
            self.assertEqual(report["replaced_results"], 0)
            self.assertEqual(report["formal_approvals"], 0)
            self.assertEqual(report["reviews_per_answer"], 2)
            for row in report["roles"].values():
                self.assertEqual(row["anchored_correct"], 8)
                self.assertEqual(row["passed_marks"], 4)
            for call in host.host.call_args_list:
                packet = decode(call.args[0].splitlines()[-1].encode())
                if "entries" in packet:
                    self.assertEqual(len(packet["entries"]), 2)
                    for entry in packet["entries"].values():
                        self.assertNotIn("id", entry["remit"])
                        self.assertNotIn("checks", entry["answer"])
            (path / "summary.json").write_text("{}")
            with self.assertRaisesRegex(Problem, "STUDY_SUMMARY_CHANGED"):
                probe.exercise(path)

    @patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
    def test_replay_and_independent_veto(self):
        host = originals.Study()
        self.addCleanup(host.doCleanups)
        host.setUp()
        groups, _, _ = study.design(revision=4)
        host.truth.update(
            {
                c["text"]: c["expected"]
                for _, case in groups.values()
                for c in case["claims"]
            }
        )
        with TemporaryDirectory() as temp:
            path = Path(temp) / "trial"
            with self.assertRaisesRegex(Problem, "INVALID_CALL_BUDGET"):
                study.exercise(path, revision=4, live=True, limit=277)
            host.host.assert_not_called()
            result = study.exercise(path, revision=4, live=True, limit=278)
            self.assertEqual(host.host.call_count, 278)
            self.assertEqual(study.exercise(path, revision=4), result)
            self.assertEqual(host.host.call_count, 278)
            self.assertFalse(list(path.glob("repeat-*-general-*.json")))
            self.assertEqual(len(list(path.glob("repeat-*-focused-*.json"))), 22)
            for call in host.host.call_args_list:
                packet = decode(call.args[0].splitlines()[-1].encode())
                if "claims" in packet:
                    self.assertNotIn("id", packet["remit"])
                    self.assertNotIn("expected", packet)
        original = loop.decision_report(result)
        self.assertEqual(
            study.summarize(result)["rechecks"]["transfer-transition"]["answers"], 6
        )
        self.check_repeated_metrics(result)
        self.assertEqual(original["paired"]["pairs"], 56)
        self.assertEqual(original["status_counts"], {"no_observed_gain": 14})
        sample = result["rechecks"]["transfer-transition"]["D08"]
        sample["codex"]["critical"] = True
        flagged = loop.decision_report(result)
        self.assertEqual(flagged["paired"], original["paired"])
        self.assertEqual(flagged["roles"]["D08"]["risks"], ["prior_case_hold"])
        self.assertEqual(flagged["roles"]["D08"]["status"], "revise")
        del sample["claude"]
        with self.assertRaisesRegex(Problem, "INCOMPLETE_RECHECK"):
            loop.decision_report(result)

    def check_repeated_metrics(self, current):
        previous = deepcopy(current)
        for name, roles in current["rechecks"].items():
            previous["rows"][name]["focused"] = deepcopy(roles)
        old = previous["rows"]["transfer-transition"]["focused"]["D08"]["codex"]
        old.update(critical=True, candidate=False)
        current = deepcopy(current)
        current["rechecks"]["transfer-publication"]["C02"]["claude"].update(
            critical=True, candidate=False
        )
        report = aggregate.report(
            previous, current, study.design(revision=4)[2]["focused"]
        )
        self.assertEqual(report["overall"]["pairs"], 56)
        self.assertEqual(report["rechecks"]["pairs"], 22)
        self.assertEqual(report["rechecks"]["prior_critical_repeated"], 0)
        self.assertEqual(report["rechecks"]["new_critical"], 1)
        self.assertEqual(
            report["rechecks"]["declines"]["C02"], ["candidate", "critical"]
        )
        self.assertNotIn("Private observation", str(report))
        self.assertNotIn("rationale", str(report))
        current["rechecks"]["transfer-transition"]["D08"]["codex"].update(
            critical=True, candidate=False
        )
        self.assertEqual(
            aggregate.compare_rechecks(previous, current)["prior_critical_repeated"], 1
        )
        previous["rows"]["confirmation-transition"]["focused"]["I01"]["codex"][
            "critical"
        ] = True
        with self.assertRaisesRegex(Problem, "MISSING_CRITICAL_RECHECK"):
            aggregate.compare_rechecks(previous, current)
        previous["models"] = {"claude": "other"}
        with self.assertRaisesRegex(Problem, "MODEL_MISMATCH"):
            aggregate.compare_rechecks(previous, current)
