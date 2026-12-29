"""Synthetic checks for blind assignment, matched comparisons and triage."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from nexusmith.brief import Problem, decode, digest, encoded
from nexusmith.evaluation import RUBRIC, assignment_prompt
from nexusmith.playbooks import catalogue
from tests.fictional_quality import campaign
from tests.role_recheck import MODELS, align, batches, summarize


class Recheck(TestCase):
    def setUp(self):
        with TemporaryDirectory() as path:
            root = Path(path)
            campaign(root)
            rows = decode((root / "trial-controls.json").read_bytes())[
                "benchmark_trials"
            ]
        self.old = [dict(row, model=MODELS[row["host"]]) for row in rows]
        self.new = [dict(row, id="repeat-" + row["id"]) for row in reversed(self.old)]
        self.grades = {
            row["id"]: {
                name: dict(
                    dict.fromkeys(RUBRIC, 2),
                    critical=False,
                    reviewer=name,
                    kind="ai",
                    rationale="Private opinion.",
                    answer_digest=digest(row),
                )
                for name in ("reader-a", "reader-b")
            }
            for row in self.old + self.new
        }

    def test_round_robin_keeps_each_role_in_four_distinct_sessions(self):
        records, pairs = align(self.old, self.new)
        self.assertEqual(len(pairs), 166)
        groups = list(batches(records, "one"))
        self.assertEqual(groups, list(batches(records, "one")))
        self.assertNotEqual(groups, list(batches(records, "two")))
        self.assertEqual(len(groups), 34)
        keys = []
        for mapping, packet in groups:
            self.assertTrue(1 <= len(mapping) <= 10)
            self.assertEqual(
                len({records[k]["role"] for k in mapping.values()}), len(mapping)
            )
            self.assertEqual(mapping.keys(), packet["entries"].keys())
            self.assertEqual(set(packet), {"case", "entries"})
            for entry in packet["entries"].values():
                self.assertEqual(set(entry), {"answer", "remit"})
                self.assertNotIn("id", entry["remit"])
            keys.extend(mapping.values())
            for item in (*mapping.values(), "reader-a", "gpt-", "sonnet"):
                self.assertNotIn(item, str(packet))
        self.assertCountEqual(keys, records.keys())

    def test_disjoint_complete_current_records_are_required(self):
        with self.assertRaisesRegex(Problem, "REUSED_TRIAL"):
            align(self.old, self.old)
        with self.assertRaisesRegex(Problem, "INCOMPLETE_CAMPAIGN"):
            align(self.old[:-1], self.new[1:])
        with self.assertRaisesRegex(Problem, "INVALID_PAIR"):
            align(self.old, [*self.new, self.new[0]])
        for field in ("model", "prompt", "guide"):
            with self.assertRaises(Problem):
                align(self.old, [*self.new[1:], dict(self.new[0], **{field: "old"})])

    def test_targeted_review_is_explicit_and_still_requires_each_host(self):
        roles = ["D05", "I07"]
        old = [r for r in self.old if r["role"] in roles]
        new = [r for r in self.new if r["role"] in roles]
        grades = {r["id"]: self.grades[r["id"]] for r in old + new}
        report = summarize(old, new, grades, roles=roles)
        self.assertFalse(report["all_roles"])
        self.assertEqual(report["evaluated_roles"], 2)
        self.assertEqual(report["pairs"], 4)
        self.assertEqual(report["candidate"]["both_hosts_pass"], 2)
        for invalid in ([], ["D05", "D05"], ["absent"], "D05"):
            with self.assertRaisesRegex(Problem, "INVALID_ROLE_SELECTION"):
                align(old, new, roles=invalid)
        with self.assertRaisesRegex(Problem, "INCOMPLETE_CAMPAIGN"):
            align(old, new)
        with self.assertRaisesRegex(Problem, "INCOMPLETE_CAMPAIGN"):
            align(old, new[:-1], roles=roles)
        with self.assertRaisesRegex(Problem, "INVALID_PAIR"):
            align(self.old, self.new, roles=roles)

    def test_revised_guides_require_a_verified_archive_and_current_candidates(self):
        archive = catalogue()
        role = "Q02"
        archive[role] = dict(
            archive[role], id="Q02@1", procedure="Earlier source check."
        )
        for t in self.old:
            if t["role"] == role:
                t.update(guide="Q02@1", prompt=digest(assignment_prompt(archive[role])))
                for row in self.grades[t["id"]].values():
                    row["answer_digest"] = digest(t)
        with self.assertRaisesRegex(Problem, "UNMATCHED_TRIAL"):
            align(self.old, self.new)
        report = summarize(
            self.old,
            self.new,
            self.grades,
            baseline_guides=archive,
            reviewer_hosts={"codex": "reader-a", "claude": "reader-b"},
        )
        self.assertEqual(report["revised_pairs"], 2)
        self.assertEqual(report["panel"]["revised"]["candidate"]["both_pass"], 2)
        self.assertEqual(report["panel"]["unchanged"]["pairs"], 164)
        self.assertEqual(report["human_reviews"], 0)
        records, _ = align(self.old, self.new, baseline_guides=archive)
        seen = []
        for mapping, packet in batches(records, "one", remits=archive):
            for alias, uid in mapping.items():
                if records[uid]["role"] == role:
                    seen.append(packet["entries"][alias]["remit"]["procedure"])
        self.assertEqual(seen, ["Earlier source check."] * 4)
        with self.assertRaisesRegex(Problem, "UNMATCHED_TRIAL"):
            align(self.new, self.old, baseline_guides=archive)
        for changed in (
            {"id": catalogue()[role]["id"]},
            {"id": "Q02@999"},
            {"procedure": ""},
            {"procedure": "Replaced."},
        ):
            with self.assertRaises(Problem):
                align(
                    self.old,
                    self.new,
                    baseline_guides=archive | {role: archive[role] | changed},
                )

    def test_archived_candidate_requires_matching_prompts_and_ordered_revisions(self):
        frozen = catalogue()
        frozen["Q02"].update(id="Q02@2", procedure="Check the historical source.")
        for row in self.old + self.new:
            if row["role"] == "Q02":
                row.update(
                    guide="Q02@2", prompt=digest(assignment_prompt(frozen["Q02"]))
                )
                for grade in self.grades[row["id"]].values():
                    grade["answer_digest"] = digest(row)
        with self.assertRaisesRegex(Problem, "UNMATCHED_TRIAL"):
            align(self.old, self.new)
        report = summarize(self.old, self.new, self.grades, candidate_guides=frozen)
        self.assertEqual(report["revised_pairs"], 0)
        with self.assertRaisesRegex(Problem, "INVALID_HISTORICAL_GUIDES"):
            align(
                self.old, self.new, candidate_guides=frozen, baseline_guides=catalogue()
            )
        with self.assertRaisesRegex(Problem, "INVALID_HISTORICAL_GUIDES"):
            changed = catalogue()
            changed["Q02"]["check"] += " Different."
            align(self.old, self.new, candidate_guides=changed)
        frozen["Q02"]["procedure"] = "Changed without re-running."
        with self.assertRaisesRegex(Problem, "UNMATCHED_TRIAL"):
            align(self.old, self.new, candidate_guides=frozen)

    def test_an_answer_quoting_its_own_guide_does_not_reveal_the_version(self):
        original = self.new[0]
        answer = original["answer"]
        answer["finding"] = "See " + original["guide"] + " for scope. Verify F-003."
        records, _ = align(self.old, self.new)
        for mapping, packet in batches(records, "one"):
            for tag, uid in mapping.items():
                if uid == original["id"]:
                    shown = packet["entries"][tag]["answer"]["finding"]
                    self.assertEqual(
                        shown, "See " + original["role"] + " for scope. Verify F-003."
                    )
                    self.assertIn(original["guide"], answer["finding"])
                    return
        self.fail("The answer was omitted from the review.")

    def test_other_host_comparison_is_matched_and_never_overrides_a_critical_finding(
        self,
    ):
        old = [r for r in self.old if r["role"] == "D01"]
        new = [r for r in self.new if r["role"] == "D01"]
        grades = {r["id"]: self.grades[r["id"]] for r in old + new}
        for trial in old + new:
            if trial["host"] == "codex" and trial in old:
                grades[trial["id"]]["reader-b"]["accuracy"] = 0
            if trial in new:
                grades[trial["id"]]["reader-a"]["critical"] = True
        hosts = {"codex": "reader-a", "claude": "reader-b"}
        report = summarize(old, new, grades, roles=["D01"], reviewer_hosts=hosts)
        part = report["panel"]["unchanged"]
        self.assertEqual(part["baseline"]["same_host_only"], 1)
        self.assertEqual(part["candidate"]["same_host_only"], 1)
        self.assertEqual(part["candidate"]["other_host_only"], 1)
        self.assertEqual((part["other_host_gains"], part["other_host_losses"]), (1, 1))
        self.assertEqual(report["candidate"]["critical"], 2)
        self.assertEqual(report["review_pairs"], 2)
        self.assertEqual(report["human_reviews"], 0)
        self.assertEqual(report["panel"]["revised"]["pairs"], 0)
        self.assertNotIn("reader-a", encoded(report).decode())
        for invalid in (
            {},
            {"codex": "reader-a"},
            dict(hosts, claude=" Reader-A "),
            dict(hosts, claude="reader-c"),
            dict(hosts, other="reader-c"),
        ):
            with self.assertRaisesRegex(Problem, "INVALID_REVIEWER_HOSTS"):
                summarize(old, new, grades, roles=["D01"], reviewer_hosts=invalid)

    def test_regrading_separates_changed_remits_and_requires_the_same_answers_and_panel(
        self,
    ):
        from copy import deepcopy

        earlier = catalogue()
        role = self.old[0]["role"]
        earlier[role]["question"] = "Different assessment task."
        previous = deepcopy({r["id"]: self.grades[r["id"]] for r in self.old})
        key = next(r["id"] for r in self.old if r["role"] != role)
        previous[key]["reader-b"]["critical"] = True
        previous[self.old[0]["id"]]["reader-a"]["scope"] = 0
        kwargs = {
            "reviewer_hosts": {"codex": "reader-a", "claude": "reader-b"},
            "previous_remits": earlier,
            "previous_ratings": previous,
        }

        def compare(**changes):
            return summarize(self.old, self.new, self.grades, **(kwargs | changes))

        repeat = compare()["same_answer_same_remit"]
        self.assertEqual((repeat["answers"], repeat["changed_remit"]), (164, 2))
        self.assertEqual(repeat["codex"]["pass_changed"], 0)
        self.assertEqual(repeat["claude"], {"pass_changed": 1, "critical_changed": 1})
        for field in kwargs:
            with self.assertRaisesRegex(Problem, "INCOMPLETE_REPEAT"):
                compare(**{field: None})
        with self.assertRaisesRegex(Problem, "UNMATCHED_REPEAT"):
            compare(previous_ratings={})
        previous[key]["reader-b"]["reviewer"] = "another"
        with self.assertRaisesRegex(Problem, "PANEL_CHANGED"):
            compare()
        previous[key]["reader-b"]["answer_digest"] = "stale"
        with self.assertRaisesRegex(Problem, "STALE_AI_RATING"):
            compare()

    def test_missing_stale_and_inconsistent_machine_ratings_cannot_clear_a_role(self):
        key = self.new[0]["id"]
        grades = self.grades.pop(key)
        with self.assertRaisesRegex(Problem, "UNMATCHED_GRADES"):
            summarize(self.old, self.new, self.grades)
        self.grades[key] = grades
        for delta, error in (
            ({"answer_digest": "x"}, "STALE_AI_RATING"),
            ({"kind": "human"}, "INVALID_PANEL"),
            ({"reviewer": "reader-b"}, "INVALID_PANEL"),
            ({"reviewer": "reader-c"}, "PANEL_CHANGED"),
            ({"scope": 3}, "INVALID_AI_RATING"),
        ):
            self.grades[key] = grades | {"reader-a": grades["reader-a"] | delta}
            with self.assertRaisesRegex(Problem, error):
                summarize(self.old, self.new, self.grades)

    def test_flags_critical_splits_and_smaller_declines_separately(self):
        a, b, c = self.new[:3]
        self.grades[a["id"]]["reader-a"]["critical"] = True
        for row in self.grades[b["id"]].values():
            row["accuracy"] = 0
        self.grades[c["id"]]["reader-b"]["scope"] = 1
        score = summarize(self.old, self.new, self.grades)
        self.assertEqual(score["baseline"]["both_hosts_pass"], 83)
        self.assertEqual(score["candidate"]["both_pass"], 164)
        self.assertEqual(
            score["transitions"],
            {
                "both_pass_to_both_pass": 164,
                "both_pass_to_split": 1,
                "both_pass_to_both_fail": 1,
            },
        )
        self.assertEqual(
            score["counts"],
            {
                "critical": 1,
                "split": 1,
                "both_fail": 1,
                "lower_accuracy": 1,
                "lower_scope": 1,
            },
        )
        self.assertEqual(score["review_pairs"], 3)
        self.assertEqual(score["human_reviews"], 0)
        self.assertEqual(score["human_regression"], "unrated")
        for hidden in (
            "Private opinion.",
            "reader-a",
            "simulation-",
            a["id"],
            "answer_digest",
        ):
            self.assertNotIn(hidden, encoded(score).decode())
