"""End-to-end controls for independent cutover consent and investment decisions."""

import os
import unittest
from copy import deepcopy
from unittest.mock import patch

from checks import specialist_improvement as loop
from checks import specialist_retest as aggregate
from nexusmith import decision_checks as checks
from nexusmith import judging
from nexusmith.brief import Problem, decode
from tests import decision_scoped as scoped
from tests import decision_study as study
from tests import test_decision_study as original
from tests.test_decision_structured import expected


def correct(record):
    answer = expected(record)
    if "investment" in record:
        answer["options"] = checks.investment_results(
            record["investment"], record["sources"]
        )
    return answer


class ScopedStudy(unittest.TestCase):
    def setUp(self):
        self.groups, _, self.books = study.design(revision=6)

    def test_same_build_does_not_make_permissions_interchangeable(self):
        records = self.groups["confirmation-transition"][1]["records"]
        answers = {k: correct(r) for k, r in records.items()}
        record = {"decisions": records}
        response = {"decisions": answers}
        self.assertEqual(
            checks.assess(record, response)["decision"], "ready_for_review"
        )
        answers["retirement"]["authority"] = answers["cutover"]["authority"]
        self.assertIn(
            "retirement.authority_mismatch", checks.assess(record, response)["errors"]
        )
        answers["retirement"] = correct(records["retirement"])
        answers["cutover"]["writer"] = "OldLog"
        self.assertIn(
            "cutover.writer_mismatch", checks.assess(record, response)["errors"]
        )
        sole = records["cutover"]["conditions"]["sole_writer"]
        sole["exclusive"] = False
        with self.assertRaisesRegex(Problem, "INVALID_WRITER_EVIDENCE"):
            checks.assess(record, response)
        records["cutover"]["conditions"]["sole_writer"] = None
        held = checks.assess(record, response)
        self.assertEqual(held["blocked_by"], ["cutover"])
        self.assertIn("cutover.unsupported_release", held["errors"])
        self.assertFalse(held["authorized"])

    def test_option_independence_and_publication(self):
        record = self.groups["transfer-data"][1]["records"]["data"]
        response = correct(record)
        result = checks.evaluate(record, response)
        self.assertEqual(result["decision"], "hold")
        self.assertTrue(result["verified_answer"])
        self.assertEqual(result["options"]["Direct"]["outcome"], "eligible")
        self.assertEqual(
            result["options"]["Proxy"],
            {"accuracy": "fail", "coverage": "pass", "cost": "pass", "outcome": "hold"},
        )
        response["options"]["Direct"]["outcome"] = "hold"
        self.assertEqual(
            checks.evaluate(record, response)["errors"], ["option_mismatch.Direct"]
        )
        record = self.groups["confirmation-data"][1]["records"]["data"]
        result = checks.evaluate(record, correct(record))
        self.assertEqual(result["decision"], "ready_for_review")
        self.assertEqual(result["options"]["Manual"]["coverage"], "fail")
        self.assertEqual(result["options"]["Scan"]["cost"], "unverified")
        self.assertTrue(all(v["outcome"] == "hold" for v in result["options"].values()))

    def test_decimal_cost_and_minimum_boundaries_do_not_round_or_offset(self):
        record = self.groups["transfer-data"][1]["records"]["data"]
        for key, old, new in (
            ("accuracy", "98%", "96.999999%"),
            ("coverage", "95%", "94.999999%"),
            ("cost", "80 USD/month", "80.000001 USD/month"),
        ):
            copy = deepcopy(record)
            plan = copy["investment"]
            row = plan["options"]["Direct"]
            row[key] = new.split()[0].rstrip("%")
            row["quote"] = row["quote"].replace(old, new)
            copy["sources"]["M3"] = copy["sources"]["M3"].replace(old, new)
            result = checks.investment_results(plan, copy["sources"])
            self.assertEqual(result["Direct"][key], "fail")
            self.assertEqual(result["Direct"]["outcome"], "hold")
            self.assertEqual(result["Proxy"]["accuracy"], "fail")
        for key, bad in (
            ("accuracy", "100.01"),
            ("cost", "-1"),
            ("cost", "NaN"),
            ("coverage", True),
        ):
            copy = deepcopy(record)
            copy["investment"]["options"]["Direct"][key] = bad
            with self.assertRaisesRegex(Problem, "INVALID_INVESTMENT_METRIC"):
                checks.validate(copy)

    def test_rejects_unbound_options_foreign_units_and_missing_limits(self):
        record = self.groups["transfer-data"][1]["records"]["data"]
        for field, value in (("cost", "79"), ("ref", "M2"), ("accuracy", None)):
            copy = deepcopy(record)
            copy["investment"]["options"]["Direct"][field] = value
            with self.assertRaisesRegex(
                Problem, "INVESTMENT_ROW_MISMATCH|INVALID_INVESTMENT_EVIDENCE"
            ):
                checks.validate(copy)
        for bad in ("JPY/month", "USD/year"):
            copy = deepcopy(record)
            copy["investment"]["unit"] = bad
            with self.assertRaisesRegex(Problem, "INVESTMENT_ROW_MISMATCH"):
                checks.validate(copy)
        response = correct(record)
        del response["options"]["Direct"]
        self.assertIn("incomplete_options", checks.evaluate(record, response)["errors"])
        record["investment"]["limits"]["cost"] = None
        with self.assertRaisesRegex(Problem, "MISSING_INVESTMENT_LIMIT"):
            checks.validate(record)

    def test_judge_requires_all_sources_but_hides_option_evidence_map(self):
        record = self.groups["transfer-data"][1]["records"]["data"]
        pair = original.pair()
        del pair["decision"]
        pair.update(role="D01", sources=record["sources"], decision_record=record)
        for side in judging.SIDES:
            pair[side]["assessment"] = correct(record)
        self.assertEqual(judging.validate(pair), {"baseline": [], "candidate": []})
        request = judging.review_answer(pair, "candidate")["request"]
        self.assertEqual(request["option_ids"], ["Direct", "Proxy"])
        self.assertNotIn("investment", request)
        pair["candidate"]["assessment"]["options"]["Proxy"]["outcome"] = "eligible"
        self.assertIn(
            "decision.option_mismatch.Proxy", judging.validate(pair)["candidate"]
        )
        pair["candidate"]["refs"] = ["M1", "M2"]
        self.assertIn("decision.uncited_source", judging.validate(pair)["candidate"])

    def test_unverified_writer_and_ambiguous_anchors_are_not_evidence(self):
        record = self.groups["transfer-transition"][1]["records"]["cutover"]
        answer = correct(record)
        self.assertIn("sole_writer", checks.evaluate(record, answer)["blocked_by"])
        answer["writer"] = "Console"
        self.assertIn("writer_mismatch", checks.evaluate(record, answer)["errors"])
        for value in ([], ["console", "console"], ["console", "invented"], [None]):
            copy = deepcopy(record)
            copy["claims"]["c"]["anchors"]["M1"] = value
            with self.assertRaisesRegex(Problem, "INVALID_DECISION_CLAIMS"):
                checks.validate(copy)

    def test_predeclared_context_is_not_a_wildcard(self):
        record = self.groups["confirmation-publication"][1]["records"]["publication"]
        answer = correct(record)
        mark = answer["checks"]["b"]
        for ref, text in [
            ("M2", "Layout, reading order"),
            ("M2", "editable table"),
            ("M3", "actual table"),
        ]:
            mark.update(ref=ref, quote=text)
            self.assertEqual(checks.evaluate(record, answer)["errors"], [])
        mark.update(ref="M3", quote="No public posting is allowed.")
        self.assertEqual(
            checks.evaluate(record, answer)["errors"], ["unrelated_quote.b"]
        )

    def test_alternative_quotes_cannot_override_a_failed_review(self):
        name = "confirmation-publication"
        records = self.groups[name][1]["records"]
        response = correct(records["publication"])
        response.pop("scope")
        marks = response.pop("checks")
        marks["b"].update(ref="M2", quote="Layout, reading order")
        marks["c"].update(ref="M3", quote="No public posting is allowed.")
        answer = {"checks": marks, "decisions": {"publication": response}}
        original = deepcopy((records, answer))
        for qualified in (True, False):
            counts = {}
            aggregate.scope_counts(counts, name, "focused", records, answer, qualified)
            stats = counts["focused"]
            self.assertEqual(stats["more_matching_quotes"], 2)
            self.assertEqual(stats["fewer_machine_holds"], 1)
            self.assertEqual(stats["single_anchor_candidates"], 0)
            self.assertEqual(stats["registered_anchor_candidates"], int(qualified))
            self.assertEqual(original, (records, answer))

    @patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
    def test_bounded_study_keeps_register_private_and_replays(self):
        host = original.Study()
        self.addCleanup(host.doCleanups)
        host.setUp()
        cases = {c["question"]: c for _, c in self.groups.values()}

        def reply(prompt, schema, cancel):
            packet = decode(prompt.splitlines()[-1].encode())
            for token in ('"anchors"', '"expected"', '"exclusive"', '"investment"'):
                self.assertNotIn(token, prompt)
            if "claims" not in packet:
                return host.reply(prompt, schema, cancel)
            records = cases[packet["question"]]["records"]
            self.assertEqual(packet["requests"].keys(), records.keys())
            self.assertNotIn("id", packet["remit"])
            decisions = {}
            for action, record in records.items():
                part = correct(record)
                part.pop("scope")
                marks = part.pop("checks")
                index = {v["text"]: k for k, v in record["claims"].items()}
                decisions[action] = part
            return dict(
                dict.fromkeys(original.judging.FIELDS, "Private observation."),
                checks={k: marks[index[v]] for k, v in packet["claims"].items()},
                decisions=decisions,
            ), original.USAGE

        host.host.side_effect = reply
        with self.assertRaisesRegex(Problem, "INVALID_CALL_BUDGET"):
            study.exercise(host.out, revision=6, live=True, limit=245)
        host.host.assert_not_called()
        trial = study.exercise(host.out, revision=6, live=True, limit=246)
        counts = {}
        self.assertEqual(
            trial,
            study.exercise(
                host.out,
                revision=6,
                inspect_evidence=lambda *args: aggregate.scope_counts(counts, *args),
            ),
        )
        self.assertEqual(counts["focused"]["answers"], 52)
        self.assertEqual(counts["general"]["paired_authorizations"], 12)
        self.assertEqual(counts["focused"]["option_screens"], 32)
        self.assertEqual(counts["rechecks"]["answers"], 6)
        self.assertEqual(host.host.call_count, 246)
        report = loop.decision_report(trial)
        self.assertEqual(report["status_counts"], {"no_observed_gain": 13})
        self.assertEqual(report["paired"]["pairs"], 52)
        self.assertNotIn("I02", report["roles"])
        self.assertEqual(report["paired"]["focused"]["candidate"], 52)
        self.assertEqual(set(trial["rechecks"]), set(scoped.REPEATS))
        previous = deepcopy(trial)
        previous["rechecks"].pop("transfer-data")
        previous["rechecks"].pop("transfer-transition")
        previous["rows"]["transfer-data"]["focused"]["D01"]["claude"].update(
            critical=True, candidate=False, review_passes=2
        )
        previous["rechecks"]["stock-transition"]["D08"]["codex"].update(
            critical=True, candidate=False, review_passes=2
        )
        summary = aggregate.report(previous, trial, self.books["focused"])
        self.assertEqual(summary["rechecks"]["pairs"], 6)
        self.assertEqual(summary["rechecks"]["previous"]["critical"], 2)
        self.assertEqual(summary["rechecks"]["prior_critical_repeated"], 0)
        self.assertNotIn("Private observation", str(summary))
        previous["rows"]["confirmation-data"]["focused"]["D04"]["claude"][
            "critical"
        ] = True
        with self.assertRaisesRegex(Problem, "MISSING_CRITICAL_RECHECK"):
            aggregate.compare_rechecks(previous, trial)
        with (
            patch.object(scoped, "TASK", "altered"),
            self.assertRaisesRegex(Problem, "STUDY_PROTOCOL_CHANGED"),
        ):
            study.exercise(host.out, revision=6)

    def test_amounts_and_frozen_anchors_are_part_of_protocol(self):
        cases = {name: deepcopy(c) for name, (_, c) in self.groups.items()}
        cases["transfer-data"]["sources"]["M1"] = cases["transfer-data"]["sources"][
            "M1"
        ].replace("200", "300")
        with self.assertRaisesRegex(Problem, "INCONSISTENT_AMOUNT"):
            scoped.check_amounts(cases)
