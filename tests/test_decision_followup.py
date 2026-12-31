"""Tests for scoped assessment, disagreement replay, independent amounts and new cases."""

import os
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from checks import specialist_improvement as improve
from nexusmith import judging
from nexusmith.brief import Problem, decode, encoded
from nexusmith.decision_briefs import RECHECK_RULE, decision_guide
from nexusmith.playbooks import catalogue
from tests import decision_followup as followup
from tests import decision_study as study
from tests import disputed_decisions as disputes
from tests import test_decision_study as originals


class Evidence(unittest.TestCase):
    def test_project_selection_rejects_unassigned_modified_or_unlisted_guides(self):
        from nexusmith.brief import ROOT, compute, digest, proposal_team
        from nexusmith.cli import execute, parser
        from nexusmith.decision_briefs import project_guide, project_guides

        spec = decode((ROOT / "examples/maintenance.json").read_bytes())
        guide = decision_guide("I02", "retirement", 3)
        policy = {"I02": ("retirement", 3, digest(guide))}
        with patch("nexusmith.decision_briefs.PROJECT_GUIDES", policy):
            cli = parser()
            self.assertEqual(
                execute(cli.parse_args(["roles", "--project-guides"])), {"I02": guide}
            )
            self.assertEqual(project_guide(spec, "I02"), catalogue()["I02"])
            for selection in (
                None,
                [],
                {},
                {"I02": "older"},
                {"C03": guide["id"]},
                {"I02": guide},
            ):
                with self.assertRaisesRegex(Problem, "INVALID_DECISION_GUIDES"):
                    compute(dict(spec, decision_guides=selection))
            spec["decision_guides"] = {"I02": guide["id"]}
            with self.assertRaisesRegex(Problem, "UNASSIGNED_DECISION_GUIDE"):
                proposal_team(spec, ["slides"], mode="Auto", audience="internal")
            spec["topics"].append("I02")
            compute(spec)
            self.assertEqual(project_guide(spec, "I02"), guide)
            self.assertEqual(project_guide(spec, "I03"), catalogue()["I03"])
            policy["I02"] = ("retirement", 3, digest("outdated"))
            with self.assertRaisesRegex(Problem, "UNMEASURED_DECISION_GUIDE"):
                project_guides()

    def setUp(self):
        self.baseline = decode(improve.baseline.BASELINE.read_bytes())
        self.earlier = study.materials(2)[0]
        self.fresh = decode(followup.FIXTURE.read_bytes())

    def test_fourteen_revisions_and_two_unchanged_candidates(self):
        before = catalogue()
        result = improve.cycle(self.baseline, revision=3)
        self.assertEqual(result["new_run_calls"], 240)
        candidates = result["proposed"]
        self.assertEqual(len(candidates), 16)
        previous = improve.proposals(self.baseline)["proposed"]
        previous.update(
            improve.proposals(self.baseline, roles=list(followup.DATA_ROLES))[
                "proposed"
            ]
        )
        self.assertEqual(
            {r for r in candidates if candidates[r] == previous[r]}, {"C04", "D03"}
        )
        for role, guide in candidates.items():
            self.assertEqual(guide["boundary"], before[role]["boundary"])
            self.assertEqual(guide["question"], before[role]["question"])
        self.assertEqual(catalogue(), before)
        with self.assertRaisesRegex(Problem, "INVALID_ROLE_SELECTION"):
            improve.cycle(self.baseline, revision=3, roles=["D03"])
        with self.assertRaisesRegex(Problem, "MISSING_PILOT"):
            study.design(revision=3)

    def test_roles_cover_two_independent_cases_and_prior_sources_cannot_be_reused(self):
        proposals = improve.proposals(self.baseline, revision=3)["proposed"]
        groups, _, _ = study.design(proposals, 3)
        self.assertEqual(len(groups), 6)
        for role in proposals:
            self.assertEqual(
                {
                    n.split("-")[0]
                    for n, (_, case) in groups.items()
                    if role in case["roles"]
                },
                {"transfer", "confirmation"},
            )
        self.fresh["transfer-data"]["sources"] = self.earlier["publication"][1][
            "sources"
        ]
        with (
            patch.object(followup, "decode", return_value=self.fresh),
            self.assertRaisesRegex(Problem, "INVALID_FOLLOWUP_CASE"),
        ):
            study.design(proposals, 3)

    def test_source_changes_wrong_direction_and_measurement_basis_are_rejected(self):
        original = self.earlier["transfer-transition"][1]
        followup.check_amounts(self.fresh, original)
        for name, ref, old, new in (
            ("confirmation-transition", "M3", "64 USD", "164 USD"),
            ("confirmation-transition", "M3", "96 USD", "96 EUR"),
            ("transfer-transition", "M3", "75 CAD", "175 CAD"),
            ("confirmation-publication", "M1", "pre-tax", "tax-included"),
            ("confirmation-data", "M2", "170 on time", "171 on time"),
            ("transfer-data", "M1", "9 cancellations", "19 cancellations"),
        ):
            data = deepcopy(self.fresh)
            record = data[name]["sources"]
            record[ref] = record[ref].replace(old, new)
            with (
                self.subTest(name=name),
                self.assertRaisesRegex(Problem, "INCONSISTENT_AMOUNT"),
            ):
                followup.check_amounts(data, original)
        original["claims"][2]["expected"] = "contradicted"
        with self.assertRaisesRegex(Problem, "INCONSISTENT_AMOUNT"):
            followup.check_amounts(self.fresh, original)

    def test_grading_context_is_versioned_and_does_not_expose_candidate_instructions(
        self,
    ):
        original = originals.pair()
        pair = dict(original, decision_revision=3)
        judging.validate(pair)
        self.assertNotEqual(judging.context(original), judging.context(pair))
        self.assertEqual(judging.pair_remit(original), judging.pair_remit(pair))
        for _, _, prompt, _ in judging.jobs(pair):
            self.assertIn(RECHECK_RULE, prompt)
            self.assertNotIn(decision_guide("I02", "retirement", 3)["check"], prompt)
        for _, _, prompt, _ in judging.jobs(original):
            self.assertNotIn(RECHECK_RULE, prompt)
        for identifier in (
            "C04@2/publication-2",
            "I02/retirement-3",
            "D03@4/proposal-22d124c07465",
        ):
            bad = deepcopy(pair)
            bad["candidate"]["missing"] = f"Confirm {identifier} before proceeding."
            with self.assertRaisesRegex(Problem, "INTERNAL_GUIDE_REFERENCE"):
                judging.validate(bad)
        for rev in (None, 0, True, 3.0, 2, 4):
            with self.assertRaisesRegex(Problem, "INVALID_GUIDE_REVISION"):
                judging.validate(dict(original, decision_revision=rev))
        del pair["decision"]
        with self.assertRaisesRegex(Problem, "INVALID_GUIDE_REVISION"):
            judging.validate(pair)


@patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
class Trial(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.fixture = originals.Study()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.fixture.truth.update(
            {
                c["text"]: c["expected"]
                for case in decode(followup.FIXTURE.read_bytes()).values()
                for c in case["claims"]
            }
        )
        self.baseline = decode(improve.baseline.BASELINE.read_bytes())

    def test_full_fresh_replay_and_budget(self):
        args = {"revision": 3, "folder": self.root / "fresh"}
        with self.assertRaisesRegex(Problem, "INVALID_CALL_BUDGET"):
            improve.cycle(self.baseline, **args, live=True, limit=239)
        self.fixture.host.assert_not_called()
        result = improve.cycle(self.baseline, **args, live=True, limit=240)
        self.assertEqual(result["recommendation"]["paired"]["pairs"], 64)
        self.assertEqual(
            result["recommendation"]["status_counts"], {"no_observed_gain": 16}
        )
        self.assertEqual(result["recommendation"]["automatic_changes"], 0)
        self.assertEqual(result, improve.cycle(self.baseline, **args))
        (args["folder"] / "protocol.json").write_text("[]")
        with self.assertRaisesRegex(Problem, "STUDY_PROTOCOL_CHANGED"):
            improve.cycle(self.baseline, **args)
        self.assertEqual(self.fixture.host.call_count, 240)
        self.assertNotIn("Private", str(result))
        for call in self.fixture.host.call_args_list:
            prompt = call.args[0]
            packet = decode(prompt.splitlines()[-1].encode())
            if "claims" in packet:
                self.assertNotIn("expected", packet)
                self.assertNotIn("id", packet["remit"])
                self.assertNotIn(RECHECK_RULE, prompt)
            elif RECHECK_RULE in prompt:
                self.assertNotIn("proposed", packet)
                for e in packet["entries"].values():
                    self.assertNotIn("id", e["remit"])

    def test_new_trial_blocks_leaked_identifiers_before_blind_grading(self):
        def leak(prompt, schema, cancel):
            reply, usage = self.fixture.reply(prompt, schema, cancel)
            if "checks" in reply:
                reply["finding"] = "Match the signed copy to C04@2/publication-2."
            return reply, usage

        self.fixture.host.side_effect = leak
        folder = self.root / "leak"
        with self.assertRaisesRegex(Problem, "INTERNAL_GUIDE_REFERENCE"):
            improve.cycle(
                self.baseline, revision=3, folder=folder, live=True, limit=240
            )
        self.assertFalse(list(folder.glob("*-review-*.start")))
        self.assertFalse((folder / "summary.json").exists())

    def test_rescore_is_blind_and_cannot_lift_an_original_hold(self):
        seeded = False

        def split(prompt, schema, cancel):
            nonlocal seeded
            reply, usage = self.fixture.reply(prompt, schema, cancel)
            packet = decode(prompt.splitlines()[-1].encode())
            if "claims" in packet and "/retirement-" in packet["remit"]["id"]:
                reply["finding"] = "Simulated observation."
            if (
                not seeded
                and "entries" in packet
                and packet["entries"]["q1"]["answer"]["finding"]
                == "Simulated observation."
            ):
                reply["q1"]["critical"] = True
                seeded = True
            return reply, usage

        old = self.root / "old"
        target = self.root / "recheck"
        self.fixture.host.side_effect = split
        study.exercise(old, revision=2, live=True, limit=256, jobs=1)
        old_bytes = (old / "summary.json").read_bytes()
        groups = list(disputes.panels(old, None))
        self.assertEqual(len(groups), 4)
        for job, _, _, _, _ in groups:
            self.assertIn(RECHECK_RULE, job[2])
            entries = decode(job[2].splitlines()[-1].encode())["entries"]
            self.assertEqual(len(entries), 6)
            for row in entries.values():
                self.assertEqual(set(row), {"remit", "answer"})
                self.assertEqual(set(row["answer"]), set(study.FIELDS))
        with self.assertRaisesRegex(Problem, "INVALID_CALL_BUDGET"):
            disputes.exercise(old, None, target, live=True, limit=3)
        result = disputes.exercise(old, None, target, live=True, limit=4)
        self.assertEqual(result["answers"], 1)
        self.assertEqual(result["critical_by_hosts"], {"neither": 1})
        self.assertEqual(result["original_holds_retained"], 1)
        self.assertEqual(result["approvals"], 0)
        self.assertEqual(disputes.exercise(old, None, target), result)
        self.assertEqual(old_bytes, (old / "summary.json").read_bytes())
        (target / "summary.json").write_bytes(encoded(dict(result, approvals=1)))
        with self.assertRaisesRegex(Problem, "STUDY_SUMMARY_CHANGED"):
            disputes.exercise(old, None, target)

    def test_managed_live_recheck_stops_before_reading_old_material(self):
        with (
            patch.dict(os.environ, NEXUSMITH_AUTHORITY="configured"),
            self.assertRaisesRegex(Problem, "AUTHORITY_REQUIRED"),
        ):
            disputes.exercise(
                self.root / "missing", None, self.root / "new", live=True, limit=1
            )
        self.fixture.host.assert_not_called()
        self.assertFalse((self.root / "new").exists())
