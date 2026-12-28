"""No live host, external documents or human scores are used in this test."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import Problem, decode, encoded
from tests.domain_cases import CASES, FIELDS, KEY, decision, documents
from tests.domain_study import ARMS, exercise, expected, verify
from tests.domain_summary import summary


def reply(message, schema, cancel):
    packet = decode(message.splitlines()[-1].encode())
    name = next(key for key, case in CASES.items() if case["goal"] == packet["goal"])
    values = expected(name, FIELDS)
    if "record" in packet:
        response = {
            "result": values[packet["record"]["measure"]],
            "finding": "Review the updated register.",
        }
    else:
        visible = [
            r
            for r, doc in zip(FIELDS, packet["records"], strict=True)
            if "supplement" in doc
        ]
        scoped = expected(name, visible)
        response = {
            "decision": decision([v["value"] for v in scoped.values()]),
            "values": scoped,
            "rationale": "Test only.",
        }
    return response, {
        "input_tokens": 13,
        "output_tokens": 7,
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0,
    }


@patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
@patch("tests.domain_study.Host")
class Study(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.out = Path(root.name) / "run"

    def test_access_boundary_and_frozen_inputs(self, host):
        with self.assertRaisesRegex(Problem, "LIVE_OPT_IN_REQUIRED"):
            exercise(self.out)
        with (
            patch.dict(os.environ, NEXUSMITH_AUTHORITY="managed"),
            self.assertRaisesRegex(Problem, "AUTHORITY_REQUIRED"),
        ):
            exercise(self.out, True)
        self.assertFalse(self.out.exists())
        host.assert_not_called()
        host.return_value.structured.side_effect = reply
        score = exercise(self.out, True)
        self.assertEqual(host.return_value.structured.call_count, 96)
        self.assertEqual(verify(self.out), score)
        aggregate = summary(score)["all"]
        self.assertEqual(aggregate["matched"], 8)
        self.assertEqual(aggregate["unique"]["attempts"], 96)
        self.assertEqual(aggregate["unique"]["tokens"], 1920)
        self.assertEqual(aggregate["arms"]["full"]["attempts"], 72)
        self.assertEqual(aggregate["arms"]["minimal"]["attempts"], 56)
        self.assertEqual(aggregate["arms"]["minimal"]["false_adopt"], 4)
        self.assertEqual(aggregate["arms"]["direct"]["exact_complete"], 8)
        self.assertEqual(aggregate["arms"]["desk"]["exact_visible"], 8)
        self.assertNotIn("Test only.", str(aggregate))
        self.assertEqual(host.return_value.structured.call_count, 96)
        self.assertEqual(sum(s["usage"]["attempts"] for s in score.values()), 96)
        for call in host.return_value.structured.call_args_list:
            packet = decode(call.args[0].splitlines()[-1].encode())
            self.assertFalse({"expected", "register", "decision"} & packet.keys())
            case = next(c for c in CASES.values() if c["goal"] == packet["goal"])
            if "record" in packet:
                self.assertIn(packet["record"], documents(case).values())
                self.assertFalse({"records", "advice"} & packet.keys())
            else:
                data = [r["measure"] for r in packet["records"] if "supplement" in r]
                if "advice" in packet:
                    self.assertCountEqual(
                        data, [a["measure"] for a in packet["advice"]]
                    )
                    self.assertIn(len(data), [6, 8])
                else:
                    self.assertIn(len(data), [0, 8])
        for name in KEY:
            result = score[f"{name}-codex"]["arms"]
            self.assertTrue(all(v["exact_visible"] for v in result.values()))
            self.assertFalse(result["desk"]["correct"])
            self.assertTrue(result["direct"]["exact_complete"])
            self.assertTrue(result["full"]["exact_complete"])
            self.assertEqual(
                result["minimal"]["false_adopt"], name in {"freight", "catalogue"}
            )
            for arm, roles in ARMS.items():
                self.assertEqual(result[arm]["tokens"], 20 * (len(roles) + 1))
        # Either the old fixed price or the old usage rate hides the combined overrun.
        self.assertEqual(
            score["freight-claude"]["arms"]["full"]["pivotal"], ["B04", "F10"]
        )
        self.assertEqual(score["catalogue-codex"]["arms"]["full"]["pivotal"], ["I02"])
        with self.assertRaises(FileExistsError):
            exercise(self.out, True)
        source = self.out / "freight-codex" / "F10.json"
        row = decode(source.read_bytes())
        row["answer"]["result"]["value"] = 0
        source.write_bytes(encoded(row))
        with self.assertRaisesRegex(Problem, "STUDY_PROMPT_CHANGED"):
            verify(self.out)
        source.unlink()
        with self.assertRaisesRegex(Problem, "MISSING_ATTEMPT"):
            verify(self.out)

    def test_absent_specialist_does_not_turn_partial_data_into_a_full_trial(self, host):
        def failed(prompt, schema, cancel):
            if (
                decode(prompt.splitlines()[-1].encode())
                .get("record", {})
                .get("measure")
                == "variable"
            ):
                raise Problem("HOST_TIMEOUT")
            return reply(prompt, schema, cancel)

        host.return_value.structured.side_effect = failed
        exercise(self.out, True)
        aggregate = summary(verify(self.out))["all"]
        self.assertEqual(aggregate["matched"], 0)
        self.assertEqual(aggregate["unique"]["errors"], 8)
        self.assertIsNone(aggregate["unique"]["tokens"])
        self.assertIsNone(aggregate["arms"]["full"]["critical_ms"])
        for group in verify(self.out).values():
            self.assertTrue(group["arms"]["minimal"]["complete"])
            self.assertFalse(group["arms"]["full"]["complete"])
            self.assertIsNone(group["arms"]["full"]["tokens"])
            self.assertEqual(group["usage"]["errors"], 1)
            self.assertIsNone(group["specialists"]["F10"]["exact"])

    def test_intake_routing_uses_only_the_registered_supplements(self, host):
        host.return_value.structured.side_effect = reply
        exercise(self.out, True, mode="routed")
        result = verify(self.out, mode="routed")
        self.assertEqual(host.return_value.structured.call_count, 64)
        expected_roles = {
            "freight": ["F10"],
            "catalogue": ["I02"],
            "campus": [],
            "exhibit": ["F10", "I02"],
        }
        for name, extra in expected_roles.items():
            for platform in ("codex", "claude"):
                item = result[f"{name}-{platform}"]
                self.assertEqual(
                    set(item["specialists"]), set(ARMS["minimal"]) | set(extra)
                )
                self.assertEqual(item["usage"]["attempts"], 7 + len(extra))
                self.assertTrue(item["arms"]["routed"]["correct"])
        totals = summary(result, ["routed"])["all"]
        self.assertEqual(totals["arms"]["routed"]["exact_complete"], 2)
        self.assertEqual(totals["arms"]["routed"]["exact_visible"], 8)
        self.assertEqual(totals["unique"]["attempts"], 64)
        with self.assertRaisesRegex(Problem, "STUDY_PROTOCOL_CHANGED"):
            verify(self.out)

    def test_the_lead_can_read_all_supplements_without_adding_more_advisers(self, host):
        host.return_value.structured.side_effect = reply
        result = exercise(self.out, True, mode="shared")
        self.assertEqual(host.return_value.structured.call_count, 64)
        self.assertEqual(verify(self.out, "shared"), result)
        self.assertEqual(
            summary(result, ["shared"])["all"]["arms"]["shared"]["exact_complete"], 8
        )
        for call in host.return_value.structured.call_args_list:
            packet = decode(call.args[0].splitlines()[-1].encode())
            if "advice" in packet:
                self.assertTrue(all("supplement" in doc for doc in packet["records"]))
            else:
                self.assertNotIn("records", packet)
