"""Independent keys and synthetic launch checks for the staffing comparison."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import Problem, compute, decode, digest, encoded, proposal_team
from tests.advice_study import exact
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

    @patch("tests.routing_study.Host")
    def test_stress_inputs_route_only_affected_topics(self, host):
        baseline = protocol(portfolio=True)
        plan = protocol(sensitivity=True)
        expected = {"dispatch": ["F10"], "returns": ["D04"], "warranty": ["D04", "F10"]}
        self.assertEqual(plan["cases"].keys(), expected.keys())
        for name, extra in expected.items():
            self.assertEqual(plan["cases"][name], baseline["cases"][name])
            self.assertEqual(plan["panels"][name]["first"], baseline["panels"][name]["first"])
            self.assertEqual(plan["panels"][name]["follow"], extra)
            self.assertEqual(plan["panels"][name]["factors"], ["decision_reversal"])
        with self.assertRaisesRegex(Problem, "CONFLICTING_STUDIES"):
            protocol(portfolio=True, sensitivity=True)
        host.assert_not_called()

    @patch("tests.routing_study.Host")
    def test_archived_replay_pins_only_published_guide_changes(self, host):
        plan = protocol(portfolio=True)
        host.return_value.structured.side_effect = lambda text, *_: replay(plan, text)
        exercise(self.out, live=True, portfolio=True)
        current = protocol(portfolio=True)
        current["guides"]["B07"]["procedure"] += " Check source scope."
        host.reset_mock()
        with patch("tests.routing_study.protocol", return_value=current):
            for pin in (None, digest(current)):
                with self.assertRaisesRegex(Problem, "STUDY_PROTOCOL_CHANGED"):
                    analyze(self.out, check=True, portfolio=True, archived_protocol=pin)
            pinned = {"portfolio": True, "archived_protocol": digest(plan)}
            self.assertEqual(analyze(self.out, check=True, **pinned)["protocol"], digest(plan))
            with self.assertRaisesRegex(Problem, "STUDY_PROTOCOL_CHANGED"):
                analyze(self.out, check=False, **pinned)
            current["cases"]["exchange"]["decision"] = "changed"
            with self.assertRaisesRegex(Problem, "STUDY_PROTOCOL_CHANGED"):
                analyze(self.out, check=True, **pinned)
        host.assert_not_called()

    def test_reference_order_does_not_depend_on_the_number_of_digits(self):
        expected = protocol(portfolio=True)["cases"]["exchange"]["key"]["capacity"]
        self.assertEqual(expected["refs"], ["F9", "F10"])
        for refs in [["F9", "F10"], ["F10", "F9"]]:
            self.assertTrue(exact(dict(expected, refs=refs, detail="Checked"), expected))
        for refs in [["F9"], ["F10", "F10"], ["F9", "F10", "F9"], ["F9", "F11"]]:
            self.assertFalse(exact(dict(expected, refs=refs, detail="Checked"), expected))

    def test_alternatives_use_exact_operands_and_never_override_the_decision(self):
        from tests.business_cases import planning_input

        spec = planning_input("exchange", sensitivity=True)
        nodes = spec["nodes"]

        def plan():
            return proposal_team(spec, [], mode="Auto", audience="internal")[1]

        self.assertEqual(plan()["sensitivity_alerts"], {})
        self.assertEqual(plan()["required_followup"], [])
        for op, value, reversal in [
            ("le", "5100", False), ("le", "5100.0001", True), ("lt", "5100", True),
            ("ge", "5100", True), ("gt", "5100", False), ("eq", "5100", True),
        ]:
            nodes["CR-001"]["op"] = op
            nodes["AS-001"]["value"] = value
            self.assertEqual(plan()["required_followup"], ["F10"] if reversal else [])
            self.assertEqual(compute(spec)["criteria"]["CR-001"], "pass" if op in ("le", "lt") else "fail")
        nodes["AS-001"]["value"] = None
        self.assertEqual(plan()["sensitivity_alerts"], {"CR-001": {"AS-001": "uncertain_alternative"}})
        self.assertEqual(plan()["required_followup"], ["F10"])
        self.assertEqual(proposal_team(spec, [], mode="Strict", audience="internal")[1]["required_followup"],
                         ["D04", "F10"])

    def test_sensitivity_requires_explicit_comparable_sources(self):
        from tests.business_cases import planning_input

        spec = planning_input("dispatch", sensitivity=True)
        for invalid in (None, {}, {"CR-099": ["AS-001"]}, {"CR-001": []}, {"CR-001": "AS-001"},
                        {"CR-001": ["AS-001"] * 2}, {"CR-001": ["CR-002"]}, {"CR-001": ["F-099"]}):
            with self.assertRaisesRegex(Problem, "INVALID_SENSITIVITY"):
                compute(dict(spec, staffing=dict(spec["staffing"], sensitivity=invalid)))
        for key in ("F-001", "F-002", "F-003"):
            with self.assertRaisesRegex(Problem, "INCOMPARABLE_SENSITIVITY"):
                compute(dict(spec, staffing=dict(spec["staffing"], sensitivity={"CR-001": [key]})))
        for field, value in (("scope", "customer"), ("tax", "including"), ("unit", "USD")):
            nodes = dict(spec["nodes"])
            nodes["AS-001"] = dict(nodes["AS-001"], **{field: value})
            with self.assertRaisesRegex(Problem, "INCOMPARABLE_SENSITIVITY"):
                compute(dict(spec, nodes=nodes))

    @patch("tests.routing_study.Host")
    def test_portfolio_has_mixed_gates_and_no_decision_leakage(self, host):
        plan = protocol(portfolio=True)
        expected = {
            "exchange": ([320, 0, 0, 9000, 90, 5086], "adopt"),
            "dispatch": ([319, 0, 0, 9333, 91, 5187], "reject"),
            "returns": ([318, 1, 1, 9000, 92, 5299], "reject"),
            "warranty": ([317, None, 0, 9000, 93, 5419], "hold"),
            "renewal": ([170], "adopt"),
            "storage": ([260], "reject"),
        }
        self.assertEqual(plan["cases"].keys(), expected.keys())
        for name, case in plan["cases"].items():
            values, result = expected[name]
            self.assertEqual(case["decision"], result)
            self.assertEqual([m["value"] for m in case["key"].values()], values)
            panel = plan["panels"][name]
            if len(values) == 6:
                self.assertEqual(panel["adaptive"], ["A02", "B01", "B07", "F01"])
                fee = case["key"]["charges"]
                rows = case["facts"][fee["refs"][1]]["data"]
                self.assertEqual(independent("charges", rows), values[-1])
            else:
                self.assertEqual(panel["adaptive"], [])
            text, schema = request(plan, name, "solo", {})
            packet = decode(text.splitlines()[-1].encode())
            self.assertEqual(set(packet), {"facts", "assignment", "guide"})
            self.assertEqual(set(schema["properties"]), {"decision", *case["key"]})

        host.return_value.structured.side_effect = lambda text, *_: replay(plan, text)
        exercise(self.out, live=True, portfolio=True)
        result = analyze(self.out, check=True, portfolio=True)
        self.assertEqual(result["all"]["unique"]["attempts"], 88)
        self.assertEqual(result["by_complexity"]["basic"]["paired"], 4)
        complex_cases = result["by_complexity"]["cross_functional"]
        self.assertEqual(complex_cases["paired"], 8)
        self.assertEqual(complex_cases["arms"]["fixed"]["notes"], 48)
        self.assertEqual(complex_cases["arms"]["adaptive"]["notes"], 32)
        self.assertEqual(complex_cases["arms"]["adaptive"]["exact"], 8)
        self.assertEqual(complex_cases["arms"]["fixed"]["exact_notes"], 48)
        with self.assertRaisesRegex(Problem, "STUDY_PROTOCOL_CHANGED"):
            analyze(self.out, check=True)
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
