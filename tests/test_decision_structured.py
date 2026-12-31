"""Keep canonical evidence offline, distinct from model prompts and blind grading."""

import os
import unittest
from copy import deepcopy
from unittest.mock import patch

from checks import specialist_improvement as loop
from checks import specialist_retest as aggregate
from nexusmith import decision_checks as checks
from nexusmith.brief import Problem, decode
from tests import decision_probe as probe
from tests import decision_structured as structured
from tests import decision_study as study
from tests import test_decision_study as original


def expected(record):
    authority = record["authority"]
    gates = {"authority": authority, **record["conditions"]}
    claims = {}
    for key, item in record["claims"].items():
        ref = next(iter(item["anchors"]))
        claims[key] = {
            "relation": item["relation"],
            "ref": ref,
            "quote": record["sources"][ref],
        }
    result = {
        "scope": deepcopy(record["scope"]),
        "outcome": "ready" if all(gates.values()) else "hold",
        "authority": authority["name"] if authority else checks.UNKNOWN,
        "basis": {k: v["ref"] if v else checks.UNKNOWN for k, v in gates.items()},
        "checks": claims,
    }
    if "sole_writer" in gates:
        result["writer"] = (
            gates["sole_writer"]["name"] if gates["sole_writer"] else checks.UNKNOWN
        )
    return result


class StructuredTrial(unittest.TestCase):
    @patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
    def test_full_budget_blinding_and_offline_replay(self):
        host = original.Study()
        self.addCleanup(host.doCleanups)
        host.setUp()
        groups, _, books = study.design(revision=5)
        cases = {c["question"]: c for _, c in groups.values()}
        self.assertEqual(len(cases), 11)
        self.assertEqual(len(books["focused"]), 14)

        def reply(prompt, schema, cancel):
            packet = decode(prompt.splitlines()[-1].encode())
            self.assertNotIn('"anchors"', prompt)
            self.assertNotIn('"expected"', prompt)
            if "claims" not in packet:
                return host.reply(prompt, schema, cancel)
            self.assertNotIn("id", packet["remit"])
            case = cases[packet["question"]]
            self.assertEqual(packet["scope"], case["record"]["scope"])
            self.assertEqual(
                packet["conditions"], checks.V1_RULES[packet["scope"]["action"]]
            )
            index = {v["text"]: k for k, v in case["record"]["claims"].items()}
            assessment = expected(case["record"])
            marks = assessment.pop("checks")
            assessment.pop("scope")
            return dict(
                dict.fromkeys(original.judging.FIELDS, "Private observation."),
                checks={k: marks[index[v]] for k, v in packet["claims"].items()},
                decision=assessment,
            ), original.USAGE

        host.host.side_effect = reply
        with self.assertRaisesRegex(Problem, "INVALID_CALL_BUDGET"):
            study.exercise(host.out, revision=5, live=True, limit=279)
        host.host.assert_not_called()
        trial = study.exercise(host.out, revision=5, live=True, limit=280)
        totals = {}
        self.assertEqual(
            trial,
            study.exercise(
                host.out,
                revision=5,
                inspect_evidence=lambda *args: aggregate.sensitivity(totals, *args),
            ),
        )
        self.assertEqual(set(totals), set(aggregate.ALTERNATIVES))
        self.assertEqual(totals["confirmation-publication"]["focused"]["answers"], 12)
        self.assertEqual(totals["repeat-stock-transition"]["focused"]["answers"], 2)
        with self.assertRaisesRegex(Problem, "INVALID_STUDY_OPTIONS"):
            study.exercise(
                host.out,
                revision=5,
                live=True,
                limit=280,
                inspect_evidence=lambda *_: None,
            )
        self.assertEqual(host.host.call_count, 280)
        followup = host.out.parent / "supplement"
        response = probe.exercise(followup, revision=5, live=True)
        self.assertEqual(response, probe.exercise(followup, revision=5))
        self.assertEqual(host.host.call_count, 288)
        self.assertEqual(set(response["roles"]), {"D08", "D01"})
        self.assertEqual(response["replaced_results"], 0)
        self.assertTrue(
            all(v["machine_holds"] == 0 for v in response["roles"].values())
        )
        report = loop.decision_report(trial)
        self.assertEqual(report["status_counts"], {"no_observed_gain": 14})
        self.assertEqual(report["paired"]["pairs"], 56)
        self.assertEqual(report["paired"]["focused"]["candidate"], 56)
        self.assertEqual(set(trial["rechecks"]), set(structured.REPEATS))
        self.assertEqual(trial["ai_approved"], 0)
        self.check_aggregate(trial, books)
        trial["rechecks"]["cancel-data"]["D04"]["codex"]["candidate"] = False
        self.assertIn(
            "prior_case_hold", loop.decision_report(trial)["roles"]["D04"]["risks"]
        )
        del trial["rechecks"]["stock-transition"]
        with self.assertRaisesRegex(Problem, "INCOMPLETE_RECHECK"):
            loop.decision_report(trial)
        with (
            patch.object(structured, "TASK", "altered"),
            self.assertRaisesRegex(Problem, "STUDY_PROTOCOL_CHANGED"),
        ):
            study.exercise(host.out, revision=5)

    def test_alternative_context_cannot_rescue_bad_advice_or_change_original(self):
        name = "confirmation-publication"
        record = study.design(revision=5)[0][name][1]["record"]
        saved = deepcopy(record)
        approved = expected(record)
        approved["checks"]["b"].update(ref="M2", quote=record["sources"]["M2"])
        answer = {
            "decision": {k: approved[k] for k in ("outcome", "authority", "basis")},
            "checks": approved["checks"],
        }
        totals = {}
        for qualified in (True, False):
            aggregate.sensitivity(totals, name, "general", record, answer, qualified)
        answer["decision"]["authority"] = "Unauthorized"
        aggregate.sensitivity(totals, name, "general", record, answer, True)
        self.assertEqual(
            totals[name]["general"],
            {
                "answers": 3,
                "extra_matching_quotes": 3,
                "holds_cleared": 2,
                "additional_candidates": 1,
            },
        )
        self.assertEqual(record, saved)
        self.assertEqual(
            checks.evaluate(record, approved)["errors"], ["unrelated_quote.b"]
        )

    def check_aggregate(self, trial, books):
        previous = deepcopy(trial)
        for name, base in (
            ("stock-transition", "transfer-transition"),
            ("cancel-data", "transfer-data"),
        ):
            previous["rechecks"][base] = previous["rechecks"].pop(name)
        for role in ("D08", "D04"):
            row = next(
                r[role]["codex"] for r in previous["rechecks"].values() if role in r
            )
            row.update(candidate=False, critical=True, review_passes=3)
        previous["rows"]["transfer-publication"]["focused"]["C03"]["claude"].update(
            candidate=False, critical=True, review_passes=3
        )
        report = aggregate.report(previous, trial, books["focused"])
        self.assertEqual(
            report["rechecks"]["previous_fresh"],
            {"prior_critical": 1, "recurring": 0, "pairs": 12},
        )
        self.assertEqual(
            report["rechecks"]["previous_rechecks"],
            {"prior_critical": 2, "recurring": 0, "pairs": 4},
        )
        self.assertNotIn("Private observation", str(report))
        self.assertNotIn("rationale", str(report))
        self.assertNotIn("anchors", str(report))
        previous["rows"]["confirmation-data"]["focused"]["D03"]["claude"][
            "critical"
        ] = True
        with self.assertRaisesRegex(Problem, "MISSING_CRITICAL_RECHECK"):
            aggregate.compare_rechecks(previous, trial)
        row = trial["rows"]["transfer-transition"]["focused"]["I01"]["codex"].copy()
        row.update(machine_hold=1, decision_errors=1, unsupported_release=1)
        with self.assertRaisesRegex(Problem, "INVALID_DECISION_COUNT"):
            aggregate.evidence_counts([row])
        row["candidate"] = False
        self.assertEqual(aggregate.evidence_counts([row])["additional_holds"], 1)
        del row["authority_errors"]
        with self.assertRaisesRegex(Problem, "INCOMPLETE_DECISION_CHECK"):
            aggregate.evidence_counts([row])

    def test_handwritten_oracles_and_mismatched_amounts(self):
        groups = study.design(revision=5)[0]
        for name, (_, case) in groups.items():
            record = case["record"]
            result = checks.evaluate(record, expected(record), replay_v1=True)
            self.assertFalse(result["authorized"])
            self.assertTrue(result["verified_answer"])
            self.assertEqual(
                result["decision"],
                "ready_for_review" if name.startswith("confirmation-") else "hold",
            )
        for name, source, value in [
            ("transfer-transition", "M3", "65"),
            ("confirmation-transition", "M3", "84"),
            ("transfer-publication", "M2", "45"),
            ("confirmation-publication", "M1", "72"),
            ("transfer-data", "M1", "240"),
            ("confirmation-data", "M2", "320"),
        ]:
            cases = {k: deepcopy(c) for k, (_, c) in groups.items()}
            cases[name]["sources"][source] = cases[name]["sources"][source].replace(
                value, "2" + value
            )
            with (
                self.subTest(case=name),
                self.assertRaisesRegex(Problem, "INCONSISTENT_AMOUNT"),
            ):
                structured.check_amounts(cases)
