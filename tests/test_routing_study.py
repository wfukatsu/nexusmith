"""Independent keys and synthetic launch checks for the staffing comparison."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import Problem, decode, encoded, proposal_team
from tests.routing_cases import intake, selection
from tests.routing_study import ARMS, analyze, exercise, protocol, request
from tests.test_decision_reconciliation import independent

KEY = {
    "studio": ([91, 5501, 158, 0], "adopt"),
    "harbor": ([93, 5539, 163, 0], "reject"),
    "depot": ([94, 5899, 175, None], "hold"),
    "theatre": ([94, 6233, 187, 0], "adopt"),
    "station": ([94, 6471, 206, 1], "reject"),
    "hall": ([94, 6955, 221, None], "reject"),
}
USAGE = {
    "input_tokens": 19,
    "output_tokens": 1,
    "cache_creation_input_tokens": 0,
    "cache_read_input_tokens": 0,
}


def replay(plan, text):
    packet = decode(text.splitlines()[-1].encode())
    (case,) = [c for c in plan["cases"].values() if c["facts"] == packet["facts"]]
    values = {k: dict(v, detail="Independent check.") for k, v in case["key"].items()}
    if "measure" in packet:
        return {"result": values[packet["measure"]]}, USAGE
    return dict(values, decision=case["decision"]), USAGE


@patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
class RoutingStudy(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name) / "run"
        self.plan = protocol()

    def test_corrected_records_and_independent_keys(self):
        self.assertEqual(KEY.keys(), self.plan["cases"].keys())
        for name, case in self.plan["cases"].items():
            values, decision = KEY[name]
            self.assertEqual(case["decision"], decision)
            self.assertEqual([v["value"] for v in case["key"].values()], values)
            for field, item in case["key"].items():
                rows = case["facts"][item["refs"][1]]["data"]
                if field == "capacity":
                    result = sum(sorted(a - b for a, b in rows)[:-1])
                elif field == "untested":
                    states = {i for i, _, _ in rows}
                    latest = [max(r for r in rows if r[0] == i)[2] for i in states]
                    result = (
                        None
                        if "unknown" in latest
                        else sum(t == "pending" for t in latest)
                    )
                else:
                    result = independent(field, rows)
                self.assertEqual(item["value"], result)

    def test_all_arms_and_reviewers_get_the_same_records(self):
        for name, case in self.plan["cases"].items():
            panel = self.plan["panels"][name]
            self.assertEqual(panel["first"], ["F01", "F09"])
            self.assertEqual(
                panel["follow"], [] if name == "studio" else ["F10", "I02"]
            )
            rows = {}
            for label in [*panel["fixed"], *ARMS]:
                text, _ = request(self.plan, name, label, rows)
                packet = decode(text.splitlines()[-1].encode())
                self.assertEqual(packet["facts"], case["facts"])
                self.assertFalse(set(packet) & {"key", "intake", "panels", "decision"})
                self.assertEqual("advice" in packet, label in ("fixed", "adaptive"))
                if "advice" in packet:
                    self.assertEqual(
                        set(packet["advice"]),
                        {k for k, v in case["roles"].items() if v in panel[label]},
                    )
                rows[label] = {"answer": replay(self.plan, text)[0]}

    def test_unmapped_risks_and_project_exposure_remain_global(self):
        for name in ("studio", "station", "hall"):
            self.assertEqual(
                selection(name, scoped=True)["adaptive"], selection(name)["adaptive"]
            )
        spec = intake("harbor", scoped=True)

        def follow(mode="Auto", audience="internal"):
            return proposal_team(spec, [], mode=mode, audience=audience)[1][
                "required_followup"
            ]

        both = ["F10", "I02"]
        self.assertEqual(follow(), ["F10"])
        self.assertEqual(follow("Strict"), both)
        self.assertEqual(follow(audience="customer"), both)
        spec["scope"] = "customer"
        self.assertEqual(follow(), both)
        del spec["scope"]
        mapping = spec["staffing"]["criterion_topics"]
        mapping["CR-001"].append("platform_cutover")
        self.assertEqual(follow(), both)
        mapping["CR-001"].pop()
        # A new unmapped criterion can still affect every topic.
        spec["nodes"]["CR-003"] = dict(spec["nodes"]["CR-001"])
        self.assertEqual(follow(), both)
        del spec["nodes"]["CR-003"]
        del mapping["CR-002"]
        self.assertEqual(follow(), both)

    def test_calculations_across_topics_keep_the_global_complexity_check(self):
        spec = intake("studio", scoped=True)
        nodes = spec["nodes"]
        for i, (left, right) in enumerate([("F-001", "F-002"), ("F-003", "F-004")], 1):
            ref = f"CALC-{i:03}"
            nodes[ref] = {
                "label": "Difference",
                "op": "subtract",
                "inputs": [right, left],
                "unit": nodes[left]["unit"],
            }
            nodes[f"CR-{i:03}"]["inputs"][0] = ref
        policy = proposal_team(spec, [], mode="Auto", audience="internal")[1]
        self.assertEqual(policy["decision_factors"], ["multiple_calculations"])
        self.assertEqual(policy["required_followup"], ["F10", "I02"])

    def test_invalid_criteria_and_unavailable_topics_are_rejected(self):
        spec = intake("harbor", scoped=True)
        names = ["multiple_platforms"]
        for invalid in (
            None,
            [],
            {},
            {"F-001": names},
            {"CR-999": names},
            {"CR-001": names[0]},
            {"CR-001": []},
            {"CR-001": [None]},
            {"CR-001": [[]]},
            {"CR-001": names * 2},
            {"CR-001": ["F10"]},
        ):
            spec["staffing"]["criterion_topics"] = invalid
            with (
                self.subTest(invalid=invalid),
                self.assertRaisesRegex(Problem, "INVALID_CRITERION_TOPICS"),
            ):
                proposal_team(spec, [], mode="Auto", audience="internal")
        spec["staffing"]["criterion_topics"] = {"CR-001": ["ai_experiment"]}
        with self.assertRaisesRegex(Problem, "INELIGIBLE_CRITERION_TOPIC"):
            proposal_team(spec, [], mode="Auto", audience="internal")
        spec["staffing"]["adaptive"] = False
        with self.assertRaisesRegex(Problem, "INVALID_CRITERION_TOPICS"):
            proposal_team(spec, [], mode="Auto", audience="internal")

    @patch("tests.routing_study.Host")
    def test_scoped_recheck_uses_the_same_sources_and_reduces_only_one_review(
        self, host
    ):
        refined = protocol(scoped=True)
        self.assertEqual(set(refined["cases"]), {"harbor", "depot", "theatre"})
        for name, case in refined["cases"].items():
            self.assertEqual(case, self.plan["cases"][name])
            panel = refined["panels"][name]
            self.assertEqual(panel["policy"], "proposal@7")
            self.assertEqual(panel["follow"], ["I02" if name == "depot" else "F10"])
            self.assertEqual(panel["fixed"], self.plan["panels"][name]["adaptive"])
        host.return_value.structured.side_effect = lambda text, *_: replay(
            refined, text
        )
        exercise(self.out, live=True, scoped=True)
        score = analyze(self.out, check=True, scoped=True)["all"]
        self.assertEqual(score["paired"], 6)
        self.assertEqual(score["unique"]["attempts"], 42)
        self.assertEqual(score["arms"]["fixed"]["attempts"], 30)
        self.assertEqual(score["arms"]["adaptive"]["attempts"], 24)
        with self.assertRaisesRegex(Problem, "STUDY_PROTOCOL_CHANGED"):
            analyze(self.out, check=True)
        self.assertEqual(host.return_value.structured.call_count, 42)

    @patch("tests.routing_study.Host")
    def test_shared_notes_are_counted_once_and_replay_cannot_make_calls(self, host):
        host.return_value.structured.side_effect = lambda text, *_: replay(
            self.plan, text
        )
        exercise(self.out, live=True)
        score = analyze(self.out, check=True)["all"]
        self.assertEqual(host.return_value.structured.call_count, 84)
        self.assertEqual(score["paired"], 12)
        self.assertEqual(score["unique"]["tokens"], 1680)
        for arm, n in zip(ARMS, (12, 60, 56), strict=True):
            self.assertEqual(score["arms"][arm]["attempts"], n)
            self.assertEqual(score["arms"][arm]["exact"], 12)
        file = self.out / "studio-codex" / "fixed.json"
        item = decode(file.read_bytes())
        item["answer"]["capacity"]["refs"] = ["wrong"]
        file.write_bytes(encoded(item))
        with self.assertRaisesRegex(Problem, "STUDY_SUMMARY_CHANGED"):
            analyze(self.out, check=True)
        item["prompt"] = "altered"
        file.write_bytes(encoded(item))
        with self.assertRaisesRegex(Problem, "STUDY_PROMPT_CHANGED"):
            analyze(self.out, check=True)

    @patch("tests.routing_study.Host")
    def test_failed_review_excludes_a_whole_comparison_but_retains_usage(self, host):
        def failure(text, *_):
            packet = decode(text.splitlines()[-1].encode())
            if (
                packet.get("measure") == "untested"
                and packet["facts"] == self.plan["cases"]["studio"]["facts"]
            ):
                raise Problem("HOST_UNAVAILABLE")
            return replay(self.plan, text)

        host.return_value.structured.side_effect = failure
        exercise(self.out, live=True)
        score = analyze(self.out, check=True)["all"]
        self.assertEqual(score["paired"], 10)
        self.assertEqual(score["unique"]["attempts"], 82)
        self.assertEqual(score["unique"]["missing_usage"], 2)
        self.assertIsNone(score["unique"]["tokens"])
        self.assertEqual(score["arms"]["adaptive"]["exact"], 10)

    @patch("tests.routing_study.Host")
    def test_errors_in_the_working_and_the_final_decision_are_distinct(self, host):
        def imperfect(text, *_):
            packet = decode(text.splitlines()[-1].encode())
            result, usage = replay(self.plan, text)
            if "measure" in packet:
                return result, usage
            if "advice" not in packet and result["decision"] == "reject":
                result["decision"] = "adopt"
            if len(packet.get("advice", {})) == 2:
                result["capacity"]["detail"] = " "
                usage = {}
            return result, usage

        host.return_value.structured.side_effect = imperfect
        exercise(self.out, live=True)
        score = analyze(self.out, check=True)["all"]
        solo, fixed, adaptive = (score["arms"][arm] for arm in ARMS)
        self.assertEqual(score["paired"], 12)
        self.assertEqual(solo["false_adoptions"], 6)
        self.assertEqual(fixed["repairs_vs_solo"], 6)
        self.assertEqual(adaptive["correct"], 12)
        self.assertEqual(adaptive["exact"], 10)
        self.assertEqual(adaptive["missing_usage"], 2)
        self.assertIsNone(adaptive["tokens"])
        self.assertIsNone(score["unique"]["tokens"])
        self.assertIsNotNone(fixed["tokens"])

    @patch("tests.routing_study.Host")
    def test_unauthorized_launch_never_touches_the_host(self, host):
        with self.assertRaisesRegex(Problem, "LIVE_OPT_IN_REQUIRED"):
            exercise(self.out)
        with (
            patch.dict(os.environ, NEXUSMITH_AUTHORITY="managed"),
            self.assertRaisesRegex(Problem, "AUTHORITY_REQUIRED"),
        ):
            exercise(self.out, live=True)
        host.assert_not_called()
        self.assertFalse(self.out.exists())
