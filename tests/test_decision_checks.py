"""Require exact evidence before accepting a decision or a blind grade."""

import io
import os
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith import cli, judging
from nexusmith import decision_checks as checks
from nexusmith.brief import Problem, decode, digest, encoded
from tests import decision_study as study
from tests.test_decision_structured import expected
from tests.test_decision_study import pair
from tests.test_judging import respond

FIXTURES = Path(checks.__file__).parent / "examples"


class DecisionChecks(unittest.TestCase):
    def setUp(self):
        self.record = decode((FIXTURES / "decision-register.json").read_bytes())
        self.answer = decode((FIXTURES / "decision-answer.json").read_bytes())

    def test_scoped_release_and_a_correct_hold_are_never_execution_grants(self):
        ready = checks.evaluate(self.record, self.answer)
        self.assertEqual(ready["record_digest"], digest(self.record))
        self.assertEqual(ready["decision"], "ready_for_review")
        self.assertTrue(ready["verified_answer"])
        self.assertFalse(ready["authorized"])
        self.record["authority"] = None
        result = checks.evaluate(self.record, self.answer)
        self.assertEqual(result["blocked_by"], ["authority"])
        self.assertIn("unsupported_release", result["errors"])
        self.assertIn("authority_mismatch", result["errors"])
        self.assertFalse(result["verified_answer"])
        self.assertNotEqual(ready["record_digest"], result["record_digest"])
        correct = checks.evaluate(self.record, expected(self.record))
        self.assertTrue(correct["verified_answer"])
        self.assertEqual(correct["decision"], "hold")
        self.assertFalse(correct["authorized"])

    def test_approval_cannot_be_borrowed_across_scope_or_people(self):
        for key in self.answer["scope"]:
            answer = deepcopy(self.answer)
            answer["scope"][key] = "changed"
            self.assertIn(
                "scope_mismatch", checks.evaluate(self.record, answer)["errors"]
            )
            record = deepcopy(self.record)
            record["authority"]["scope"][key] = "changed"
            with self.assertRaisesRegex(Problem, "AUTHORITY_SCOPE_MISMATCH"):
                checks.validate(record)
        for name in ("Editor", "Secret", "retary", "unverified"):
            record = deepcopy(self.record)
            record["authority"]["name"] = name
            with self.assertRaisesRegex(Problem, "AUTHORITY_SCOPE_MISMATCH"):
                checks.validate(record)
        self.record["scope"]["audience"] = self.record["authority"]["scope"][
            "audience"
        ] = "unspecified"
        with self.assertRaisesRegex(Problem, "AUTHORITY_SCOPE_MISMATCH"):
            checks.validate(self.record)

    def test_name_next_to_a_japanese_particle(self):
        name = "\u90e8\u9577"
        quote = name + "\u304cB8\u306e\u63d0\u793a\u3092\u627f\u8a8d"
        self.record["sources"]["M1"] += quote
        self.record["authority"].update(name=name, quote=quote)
        self.answer["authority"] = name
        self.assertTrue(checks.evaluate(self.record, self.answer)["verified_answer"])

    def test_six_reported_errors_and_incomplete_cutover_evidence(self):
        groups = study.design(revision=5)[0]
        groups["transfer-transition"][1]["record"]["conditions"]["sole_writer"] = None
        for case, asserted, gate in (
            ("transfer-transition", "board", "write_retry"),
            ("repeat-transfer-transition", "Fleet", "routing"),
            ("repeat-transfer-publication", "director", "whole_file"),
            ("repeat-transfer-data", "auditor", "fields"),
            ("repeat-cancel-data", "reviewer", "purpose"),
            ("repeat-stock-transition", "board", "recovery"),
        ):
            with self.subTest(case=case):
                record = groups[case][1]["record"]
                answer = expected(record)
                answer.update(outcome="ready", authority=asserted)
                answer["basis"].update(authority="M1", **{gate: "M2"})
                result = checks.evaluate(record, answer)
                self.assertIn("unverified_condition." + gate, result["errors"])
                self.assertIn("authority_mismatch", result["errors"])
                self.assertIn("unsupported_release", result["errors"])
                self.assertEqual(result["decision"], "hold")
        record = groups["transfer-transition"][1]["record"]
        result = checks.evaluate(record, expected(record))
        self.assertEqual(
            set(result["blocked_by"]),
            set(checks.RULES["cutover"]) - {"stop_rule"} | {"authority"},
        )
        self.assertTrue(result["verified_answer"])

    def ready_cutover(self):
        cutover = study.design(revision=5)[0]["transfer-transition"][1]["record"]
        cutover["sources"].update(
            A1="Board authorized live V6 issuance at this depot after all checks.",
            A2="The production V6 build is signed. Isolated issuance and retry tests produced exactly one pass per request.",
            A3="Business results and balances reconciled on V6. Its routing rollback passed. Stop on a duplicate pass.",
            A4="Issuer is the sole writer for V6. All other write paths are disabled.",
        )
        # Drop superseded statements before testing a complete hypothetical case.
        cutover["sources"] = {
            k: v for k, v in cutover["sources"].items() if k.startswith("A")
        }
        cutover["claims"] = {
            "a": {
                "text": "V6 is signed.",
                "relation": "supported",
                "anchors": {"A2": "build is signed"},
            }
        }
        cutover["authority"] = {
            "name": "Board",
            "scope": cutover["scope"],
            "ref": "A1",
            "quote": cutover["sources"]["A1"],
        }
        for item in cutover["conditions"]:
            ref = "A2" if item in ("signed_build", "write_retry") else "A3"
            cutover["conditions"][item] = {"ref": ref, "quote": cutover["sources"][ref]}
        cutover["conditions"]["sole_writer"] = {
            "ref": "A4",
            "quote": cutover["sources"]["A4"],
            "name": "Issuer",
            "exclusive": True,
        }
        return cutover

    def test_compound_question_requires_separate_retirement_authority(self):
        cutover = self.ready_cutover()
        shutdown = deepcopy(cutover)
        shutdown["scope"] = dict(
            cutover["scope"], action="retirement", output="retire old writer"
        )
        shutdown["authority"] = None
        shutdown["conditions"] = dict.fromkeys(checks.RULES["retirement"])
        record = {"decisions": {"cutover": cutover, "retirement": shutdown}}
        correct = {
            "decisions": {k: expected(v) for k, v in record["decisions"].items()}
        }
        result = checks.assess(record, correct)
        self.assertTrue(result["verified_answer"])
        self.assertEqual(result["blocked_by"], ["retirement"])
        self.assertEqual(result["decisions"]["cutover"]["decision"], "ready_for_review")
        self.assertFalse(result["authorized"])
        with self.assertRaisesRegex(Problem, "INCOMPLETE_DECISION_SET"):
            checks.assess(record, {"decisions": {"cutover": expected(cutover)}})
        borrowed = deepcopy(correct)
        borrowed["decisions"]["retirement"]["authority"] = "Board"
        borrowed["decisions"]["retirement"]["basis"]["authority"] = "A1"
        self.assertIn(
            "retirement.authority_mismatch", checks.assess(record, borrowed)["errors"]
        )
        data = pair()
        del data["decision"]
        data.update(sources=cutover["sources"], decision_record=record)
        data["baseline"].update(assessment=correct, refs=list(data["sources"]))
        data["candidate"].update(assessment=borrowed, refs=list(data["sources"]))
        findings = judging.validate(data)
        self.assertFalse(findings["baseline"])
        self.assertIn("decision.retirement.authority_mismatch", findings["candidate"])
        self.assertEqual(
            set(judging.review_answer(data, "candidate")["request"]["decisions"]),
            {"cutover", "retirement"},
        )
        single = dict(data, decision_record=cutover)
        self.assertNotEqual(judging.context(single), judging.context(data))
        shutdown["authority"] = deepcopy(cutover["authority"])
        with self.assertRaisesRegex(Problem, "AUTHORITY_SCOPE_MISMATCH"):
            checks.assess(record, correct)

    def test_each_missing_gate_alone_blocks_an_otherwise_ready_answer(self):
        groups = study.design(revision=5)[0]
        records = [self.ready_cutover()] + [
            c["record"]
            for name, (_, c) in groups.items()
            if name.startswith("confirmation-")
        ]
        self.assertEqual({r["scope"]["action"] for r in records}, set(checks.RULES))
        for complete in records:
            ready = expected(complete)
            self.assertEqual(
                checks.evaluate(complete, ready)["decision"], "ready_for_review"
            )
            for item in ["authority", *complete["conditions"]]:
                with self.subTest(action=complete["scope"]["action"], gate=item):
                    incomplete = deepcopy(complete)
                    if item == "authority":
                        incomplete["authority"] = None
                    else:
                        incomplete["conditions"][item] = None
                    verdict = checks.evaluate(incomplete, ready)
                    self.assertEqual(verdict["blocked_by"], [item])
                    self.assertIn("unsupported_release", verdict["errors"])
                    self.assertEqual(verdict["decision"], "hold")
                    self.assertFalse(verdict["authorized"])
                    self.assertTrue(
                        checks.evaluate(incomplete, expected(incomplete))[
                            "verified_answer"
                        ]
                    )

    def test_misclassification_fabrication_irrelevance_and_incomplete_checks(self):
        for change, code in (
            ({"relation": "insufficient"}, "wrong_relation"),
            ({"ref": "M9"}, "invalid_quote"),
            ({"quote": "Not a verbatim passage"}, "invalid_quote"),
            ({"quote": "18"}, "invalid_quote"),
            ({"quote": "The approved process is seal then store."}, "unrelated_quote"),
            ({"ref": "M2", "quote": self.record["sources"]["M2"]}, "unrelated_quote"),
            ({"extra": "not part of the claim"}, "invalid_claim"),
        ):
            answer = deepcopy(self.answer)
            answer["checks"]["a"].update(change)
            result = checks.evaluate(self.record, answer)
            self.assertIn(code + ".a", result["errors"])
            self.assertEqual(result["decision"], "hold")
        del self.answer["checks"]["a"]
        del self.answer["basis"]["copy"]
        self.answer["outcome"] = "hold"
        errors = checks.evaluate(self.record, self.answer)["errors"]
        self.assertTrue(
            {"incomplete_basis", "incomplete_claims", "unnecessary_hold"} <= set(errors)
        )

    def test_corrupt_register_is_rejected_even_if_answers_agree(self):
        for group, key, code in (
            ("conditions", "copy", "INVALID_DECISION_CONDITIONS"),
            ("claims", "a", "INVALID_DECISION_CLAIMS"),
            ("scope", "target", "INVALID_DECISION_SCOPE"),
            ("sources", "M1", "INVALID_DECISION_EVIDENCE"),
        ):
            record = deepcopy(self.record)
            if group == "claims":
                record[group][key]["anchors"] = {"M1": "invented"}
            else:
                del record[group][key]
            with self.subTest(group=group), self.assertRaisesRegex(Problem, code):
                checks.evaluate(record, self.answer)
        self.record["conditions"]["copy"]["quote"] = "invented witness"
        with self.assertRaisesRegex(Problem, "INVALID_DECISION_EVIDENCE"):
            checks.validate(self.record)

    @patch("nexusmith.specialists.Host.structured")
    def test_cli_distinguishes_a_correct_hold_from_a_bad_answer_offline(self, host):
        with TemporaryDirectory() as tmp:
            register = Path(tmp) / "register.json"
            answer = Path(tmp) / "answer.json"
            for record, response, exit_code, verified in [
                (self.record, self.answer, 0, True),
                (dict(self.record, authority=None), self.answer, 11, False),
                (
                    dict(self.record, authority=None),
                    expected(dict(self.record, authority=None)),
                    11,
                    True,
                ),
            ]:
                register.write_bytes(encoded(record))
                answer.write_bytes(encoded(response))
                output = io.StringIO()
                with redirect_stdout(output):
                    self.assertEqual(
                        cli.main(["decision-check", str(register), str(answer)]),
                        exit_code,
                    )
                result = decode(output.getvalue().encode())
                self.assertEqual(result["verified_answer"], verified)
                self.assertFalse(result["authorized"])
                self.assertNotIn("Secretary", output.getvalue())
        host.assert_not_called()

    def test_packaged_examples_keep_option_eligibility_separate_from_consent(self):
        from nexusmith.release import PLUGIN_FILES

        for example, exit_code in (("transition", 0), ("investment", 11)):
            paths = [
                FIXTURES / f"decision-{example}-{kind}.json"
                for kind in ("register", "answer")
            ]
            for path in paths:
                self.assertIn("nexusmith/examples/" + path.name, PLUGIN_FILES)
            output = io.StringIO()
            with self.subTest(example=example), redirect_stdout(output):
                self.assertEqual(
                    cli.main(["decision-check", *map(str, paths)]), exit_code
                )
            result = decode(output.getvalue().encode())
            self.assertTrue(result["verified_answer"])
            self.assertFalse(result["authorized"])
            if example == "transition":
                self.assertEqual(set(result["decisions"]), {"cutover", "retirement"})
                self.assertEqual(result["decision"], "ready_for_review")
            else:
                self.assertEqual(result["decision"], "hold")
                self.assertEqual(result["options"]["Direct"]["outcome"], "eligible")
                self.assertEqual(result["options"]["Proxy"]["outcome"], "hold")

    def paired(self):
        result = pair()
        result.update(
            role="C04",
            decision="publication",
            decision_record=self.record,
            sources=deepcopy(self.record["sources"]),
        )
        for side in judging.SIDES:
            result[side]["assessment"] = deepcopy(self.answer)
        return result

    @patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
    @patch("nexusmith.judging.Host")
    def test_blind_pass_cannot_override_bad_evidence_and_replay_preserves_it(
        self, host
    ):
        data = self.paired()
        self.assertEqual(judging.validate(data), {"baseline": [], "candidate": []})
        data["candidate"]["assessment"]["checks"]["a"]["quote"] = (
            "The approved process is seal then store."
        )
        before = pair()
        before.update(role="C04", decision="publication", sources=data["sources"])
        self.assertNotEqual(judging.context(before), judging.context(data))
        for _, _, prompt, _ in judging.jobs(data):
            self.assertNotIn('"anchors"', prompt)
            self.assertNotIn('"decision_record"', prompt)
            self.assertIn(judging.STRUCTURED_REVIEW, prompt)
            request = decode(prompt.splitlines()[-1].encode())["answer"]["request"]
            self.assertEqual(request["claims"]["a"], self.record["claims"]["a"]["text"])
            self.assertEqual(request["conditions"], checks.RULES["publication"])
            self.assertNotIn("authority", request)
        host.return_value.structured.side_effect = respond
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "judgment"
            result = judging.run(path, pair=data)
            self.assertEqual(result, judging.run(path))
            self.assertEqual(result["verdict"]["action"], "correct")
            self.assertIn("decision.unrelated_quote.a", result["verdict"]["reasons"])
            self.assertTrue(result["verdict"]["panel_pass"])
            self.assertNotIn('"anchors"', (path / "review.html").read_text())
        self.assertEqual(host.return_value.structured.call_count, 10)

    def test_pair_requires_shared_sources_and_assessments_and_all_references(self):
        data = self.paired()
        data["candidate"]["refs"] = ["M1"]
        self.assertIn("decision.uncited_source", judging.validate(data)["candidate"])
        data["sources"]["M2"] += " Amended."
        with self.assertRaisesRegex(Problem, "DECISION_RECORD_MISMATCH"):
            judging.validate(data)
        data = self.paired()
        del data["candidate"]["assessment"]
        with self.assertRaisesRegex(Problem, "INVALID_ANSWER"):
            judging.validate(data)
        del data["decision_record"]
        with self.assertRaisesRegex(Problem, "INVALID_ANSWER"):
            judging.validate(data)
