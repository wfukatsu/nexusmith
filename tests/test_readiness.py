import argparse
import json
import shutil
import unittest
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from nexusmith import readiness
from nexusmith.brief import ROOT, Problem, decode
from nexusmith.distribution import assemble
from nexusmith.parallel import Coordinator
from nexusmith.release import PILLOW_ADVISORY
from nexusmith.service import Service, request
from nexusmith.workspace import Workspace
from tests.test_operations import command
from tests.test_parallel import RecordingHost

SOURCE = ROOT.parent
TODAY = "2026-12-27"
ADVISORY = "unresolved: CVE-2026-137940"
RIGHTS = "third-party rights and name review pending"


def report(*args, today=TODAY):
    parser = argparse.ArgumentParser()
    readiness.configure(parser.add_subparsers())
    parsed = parser.parse_args(["readiness", *map(str, args)])
    return parsed.handler(parsed, today)


def reasons(tier, area=None):
    return [hold["reason"] for hold in tier["holds"] if area in (None, hold["area"])]


def snapshot(folder):
    return {
        str(path.relative_to(folder)): sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


class Readiness(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.release = assemble(SOURCE)[0]
        self.vulnerable = any(
            c.name == "pillow" and PILLOW_ADVISORY.specifier.contains(c.version, prereleases=True)
            for c in self.release.components
        )

    def synthetic(self):
        """Write complete, invented evidence for this exact archive. No scanner or host ran."""
        folder = self.root / "evidence"
        folder.mkdir()
        digest = self.release.sha256
        packages = [f"pkg:pypi/{c.name}@{c.version}" for c in self.release.components]
        bom = {
            "bomFormat": "CycloneDX",
            "metadata": {"component": {"name": "nexusmith", "hashes": [{"alg": "SHA-256", "content": digest}]}},
            "components": [
                {"name": c.name, "version": c.version, "purl": purl}
                for c, purl in zip(self.release.components, packages, strict=True)
            ],
        }
        raw = json.dumps(bom).encode()
        scans = []
        for runtime in ("3.11", "3.14"):
            (folder / f"sbom-{runtime}.cdx.json").write_bytes(raw)
            scans.append(
                {
                    "runtime": runtime,
                    "tool": "synthetic",
                    "created": TODAY,
                    "findings": [],
                    "packages": packages,
                    "sbom_sha256": sha256(raw).hexdigest(),
                }
            )
        (folder / "scan.json").write_text(json.dumps({"sha256": digest, "scans": scans}))
        hosts = [f"{host}@0.0.0/synthetic/python{v}" for host in ("codex", "claude") for v in ("3.11", "3.14")]
        records = []
        for area in readiness.RECORDS:
            proof = json.dumps({"fictional": True, "area": area}).encode()
            (folder / f"{area}.json").write_bytes(proof)
            records.append(
                {
                    "area": area,
                    "candidate": digest,
                    "passed": True,
                    "file": f"{area}.json",
                    "file_sha256": sha256(proof).hexdigest(),
                }
            )
        self.data = {
            "sha256": digest,
            "hosts": hosts,
            "old_cases": ["synthetic-old"],
            "runs": [
                {
                    "sha256": digest,
                    "host": host,
                    "old_case": "synthetic-old",
                    "action": action,
                    "passed": True,
                    "proof": "synthetic-run",
                }
                for host in hosts
                for action in ("install", "upgrade", "recover", "rollback")
            ],
            "scan": {
                "sha256": digest,
                "database_version": "synthetic",
                "report": "scan.json",
                "scan_complete": True,
                "licenses_ok": True,
                "origin_verified": True,
                "content_clean": True,
                "findings": [],
            },
            "rollout": {
                "synthetic": True,
                "records": records,
                "decisions": [
                    {
                        "tier": tier,
                        "topic": topic,
                        "state": "approved",
                        "approver": "Synthetic approver",
                        "reference": "synthetic-record",
                        "recheck": "2027-03-31",
                        "candidate": digest,
                    }
                    for tier in ("internal", "customer_trial")
                    for topic in readiness.TIERS[tier]["approvals"]
                ],
                "uses": [],
            },
        }
        self.evidence = folder / "evidence.json"
        self.save()
        self.bundle = self.root / "checked"
        command("candidate", SOURCE, "--out", self.bundle, "--evidence", self.evidence)

    def save(self, **rollout):
        data = deepcopy(self.data)
        data["rollout"].update(rollout)
        self.evidence.write_text(json.dumps(data))

    def tiers(self, today=TODAY, **rollout):
        self.save(**rollout)
        return report(SOURCE, self.bundle, "--evidence", self.evidence, today=today)["tiers"]

    def test_pending_decisions_hold_real_use_but_not_the_fictional_exercise(self):
        bundle = self.root / "bundle"
        command("candidate", SOURCE, "--out", bundle)
        result = report(SOURCE, bundle)
        self.assertEqual(result["sha256"], self.release.sha256)
        self.assertEqual(result["distribution"], "held")
        self.assertIsNone(result["synthetic"])
        self.assertTrue(result["authorization"].startswith("none"))
        self.assertEqual(result["evidence"]["candidate"]["status"], "shown")
        for area in ("content", "dependencies_rights", "vulnerabilities", "compatibility", *readiness.RECORDS):
            self.assertEqual(result["evidence"][area]["status"], "held", area)
        self.assertEqual(self.vulnerable, ADVISORY in result["evidence"]["vulnerabilities"]["holds"])
        tiers = result["tiers"]
        self.assertEqual(list(tiers), ["fictional", "internal", "customer_trial"])
        for terms in tiers.values():
            for field in ("label", "features", "information", "owner", "retention", "contact", "stop"):
                self.assertTrue(terms[field], field)
        self.assertEqual((tiers["fictional"]["use"], tiers["fictional"]["holds"]), ("allowed", []))
        carried = [item["reason"] for item in tiers["fictional"]["carried"]]
        self.assertIn(RIGHTS, carried)
        self.assertEqual(self.vulnerable, ADVISORY in carried)
        self.assertNotIn("discover", tiers["fictional"]["features"])
        for name in ("internal", "customer_trial"):
            tier = tiers[name]
            self.assertEqual(tier["use"], "held")
            self.assertFalse(tier["carried"])
            self.assertEqual(self.vulnerable, ADVISORY in reasons(tier))
            self.assertEqual(
                reasons(tier, "approvals")[:-1],
                [f"{topic}: no decision recorded" for topic in tier["approvals"]],
            )
            self.assertIn("no record for this candidate", reasons(tier, "access_audit"))
            self.assertEqual(len(reasons(tier, "recovery")), 2)
        self.assertIn("distribution held", reasons(tiers["customer_trial"]))
        self.assertNotIn("distribution held", reasons(tiers["internal"]))
        path = bundle / "inventory.json"
        saved = path.read_bytes()
        path.write_bytes(saved + b" ")
        with self.assertRaisesRegex(Problem, "CANDIDATE_MISMATCH"):
            report(SOURCE, bundle)
        path.write_bytes(saved)
        self.synthetic()
        with self.assertRaisesRegex(Problem, "CANDIDATE_MISMATCH"):
            report(SOURCE, bundle, "--evidence", self.evidence)

    def test_extra_file_prevents_even_fictional_readiness(self):
        bundle = self.root / "bundle"
        command("candidate", SOURCE, "--out", bundle)
        (bundle / "unrelated.txt").write_text("fictional")
        with self.assertRaisesRegex(Problem, "CANDIDATE_MISMATCH"):
            report(SOURCE, bundle)

    def test_synthetic_evidence_is_mapped_but_never_clears_a_real_use(self):
        self.synthetic()
        result = report(SOURCE, self.bundle, "--evidence", self.evidence)
        self.assertIs(result["synthetic"], True)
        self.assertEqual(len(result["hosts"]), 4)
        shown = result["evidence"]
        for area in ("candidate", "content", "compatibility", *readiness.RECORDS):
            self.assertEqual((shown[area]["status"], shown[area]["holds"]), ("shown", []), area)
            self.assertTrue(shown[area]["proof"], area)
        self.assertEqual(shown["dependencies_rights"]["holds"], [RIGHTS])
        # The invented scanner reported nothing. The installed inventory still decides.
        self.assertEqual(shown["vulnerabilities"]["holds"], [ADVISORY] if self.vulnerable else [])
        self.assertEqual(self.vulnerable, bool(result["findings"]))
        self.assertEqual(result["tiers"]["fictional"]["use"], "allowed")
        expected = [RIGHTS, *([ADVISORY] if self.vulnerable else [])]
        for name in ("internal", "customer_trial"):
            tier = result["tiers"][name]
            self.assertEqual(set(tier["decisions"].values()), {"approved"})
            self.assertEqual(reasons(tier, "approvals"), ["no organization evidence, or synthetic evidence only"])
            self.assertEqual(reasons(tier)[: len(expected)], expected)
        # Dropping the label leaves the release holds in place.
        for name, tier in self.tiers(synthetic=False).items():
            if name != "fictional":
                self.assertEqual(tier["use"], "held")
                self.assertEqual([r for r in reasons(tier) if r != "distribution held"], expected)

    def test_unapproved_information_and_stale_decisions_are_reported(self):
        self.synthetic()
        rollout = self.data["rollout"]
        approve = dict(rollout["decisions"][0], topic="confidential_use")
        # An approval recorded against the fictional tier never widens it.
        for name in ("internal", "confidential", "personal"):
            uses = [{"tier": "fictional", "information": ["fictional", name]}]
            fictional = self.tiers(uses=uses, decisions=[*rollout["decisions"], dict(approve, tier="fictional")])
            self.assertEqual(reasons(fictional["fictional"]), [f"unapproved use of {name} information"])
            self.assertEqual(fictional["fictional"]["use"], "held")
        uses = [
            {"tier": "internal", "information": ["internal", "confidential", "customer"]},
            {"tier": "customer_trial", "information": ["customer", "internal", "personal"]},
        ]
        tiers = self.tiers(uses=uses)
        self.assertEqual(
            reasons(tiers["internal"], "information"),
            ["unapproved use of confidential information", "unapproved use of customer information"],
        )
        self.assertEqual(
            reasons(tiers["customer_trial"], "information"),
            ["unapproved use of internal information", "unapproved use of personal information"],
        )
        tiers = self.tiers(uses=uses, decisions=[*rollout["decisions"], approve])
        self.assertEqual(tiers["internal"]["decisions"]["confidential_use"], "approved")
        self.assertEqual(
            reasons(tiers["internal"], "information"), ["unapproved use of customer information"]
        )
        self.assertNotIn("confidential_use", tiers["customer_trial"]["decisions"])
        for change, expected in (
            ({"state": "pending"}, "pending"),
            ({"state": "rejected"}, "rejected"),
            ({"approver": " "}, "approval without an approver or a reference"),
            ({"reference": ""}, "approval without an approver or a reference"),
            ({"candidate": "0" * 64}, "approval for a different candidate"),
            ({"recheck": TODAY}, "approval past its recheck date"),
            ({"recheck": "soon"}, "approval past its recheck date"),
        ):
            with self.subTest(change=change):
                tiers = self.tiers(decisions=[dict(approve, **change), *rollout["decisions"]], uses=uses)
                self.assertEqual(tiers["internal"]["decisions"]["confidential_use"], expected)
                self.assertIn("unapproved use of confidential information", reasons(tiers["internal"]))
                first = dict(rollout["decisions"][0], **change)
                tiers = self.tiers(decisions=[first, *rollout["decisions"][1:]])
                self.assertIn(f"owner: {expected}", reasons(tiers["internal"], "approvals"))
        tiers = self.tiers(decisions=[rollout["decisions"][0], *rollout["decisions"]])
        self.assertIn("owner: conflicting decisions", reasons(tiers["internal"]))
        tiers = self.tiers(today="2027-03-31")
        self.assertEqual(set(tiers["customer_trial"]["decisions"].values()), {"approval past its recheck date"})

    def test_records_are_bound_to_the_candidate_and_malformed_sections_stop(self):
        self.synthetic()
        rollout = self.data["rollout"]
        access, recovery = rollout["records"]
        for change, expected in (
            ({"passed": False}, "recorded check did not pass"),
            ({"candidate": "0" * 64}, "record for a different candidate"),
            ({"file_sha256": "0" * 64}, "record file missing or changed"),
            ({"file": "absent.json"}, "record file missing or changed"),
            ({"file": "../evidence.json"}, "record file missing or changed"),
        ):
            with self.subTest(change=change):
                # A passing record for the same area does not outweigh a failing one.
                tiers = self.tiers(records=[access, dict(access, **change), recovery])
                self.assertEqual(reasons(tiers["internal"], "access_audit"), [expected])
                self.assertFalse(reasons(tiers["internal"], "recovery"))
        tiers = self.tiers(records=[access])
        self.assertEqual(reasons(tiers["customer_trial"], "recovery"), ["no record for this candidate"])
        use = {"tier": "internal", "information": ["internal"]}
        for invalid in (
            {"synthetic": "false"},
            {"synthetic": None},
            {"extra": []},
            {"records": [dict(access, area="rights")]},
            {"records": [dict(access, passed="yes")]},
            {"decisions": [dict(rollout["decisions"][0], topic="waiver")]},
            {"decisions": [dict(rollout["decisions"][0], state="granted")]},
            {"decisions": [dict(rollout["decisions"][0], tier="public")]},
            {"decisions": [{k: v for k, v in rollout["decisions"][0].items() if k != "recheck"}]},
            {"uses": [dict(use, information=["secret"])]},
            {"uses": [dict(use, information=[])]},
            {"uses": [dict(use, tier="partner")]},
            {"uses": "internal"},
        ):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(Problem, "INVALID_ROLLOUT_EVIDENCE"):
                self.tiers(**invalid)

    def test_every_tier_clears_only_when_nothing_is_open(self):
        digest = "a" * 64
        clear = {area: [] for area in readiness.AREAS}
        rollout = {
            "synthetic": False,
            "records": [],
            "uses": [{"tier": "customer_trial", "information": ["customer"]}],
            "decisions": [
                {
                    "tier": tier,
                    "topic": topic,
                    "state": "approved",
                    "approver": "Fixture",
                    "reference": "fixture",
                    "recheck": "2027-01-01",
                    "candidate": digest,
                }
                for tier in ("internal", "customer_trial")
                for topic in readiness.TIERS[tier]["approvals"]
            ],
        }
        tiers = readiness.decide(clear, rollout, digest, TODAY)
        self.assertEqual([tier["use"] for tier in tiers.values()], ["allowed", "allowed", "held"])
        self.assertEqual(reasons(tiers["customer_trial"]), ["distribution held"])
        tiers = readiness.decide(clear, rollout, digest, TODAY, "approved")
        self.assertEqual({tier["use"] for tier in tiers.values()}, {"allowed"})
        for area in readiness.AREAS:
            with self.subTest(area=area):
                tiers = readiness.decide(dict(clear, **{area: ["open"]}), rollout, digest, TODAY, "approved")
                self.assertEqual(tiers["fictional"]["use"], "held" if area == "candidate" else "allowed")
                self.assertEqual(tiers["internal"]["use"], "held")
                self.assertEqual(tiers["customer_trial"]["use"], "held")
        for synthetic in (True, None):
            tiers = readiness.decide(clear, dict(rollout, synthetic=synthetic), digest, TODAY, "approved")
            self.assertEqual([tier["use"] for tier in tiers.values()], ["allowed", "held", "held"])

    def test_fictional_lifecycle_runs_while_decisions_are_pending(self):
        # Introduction: one archive serves both hosts, and the pending decisions hold only real use.
        bundle = self.root / "bundle"
        command("candidate", SOURCE, "--out", bundle)
        tiers = report(SOURCE, bundle)["tiers"]
        self.assertEqual([tier["use"] for tier in tiers.values()], ["allowed", "held", "held"])
        with ZipFile(BytesIO((bundle / "plugin.zip").read_bytes())) as archive:
            versions = {decode(archive.read(f".{host}-plugin/plugin.json"))["version"] for host in ("claude", "codex")}
            self.assertEqual(versions, {self.release.version})
            self.assertIn("scripts/nexusmith", archive.namelist())

        # First proposal from a bundled fictional brief. No host process starts.
        storage = self.root / "storage"
        storage.mkdir(mode=0o700)
        case = storage / "case"
        created = command(
            "run", ROOT / "examples/bakery.json", "--customer", "fictional", "--project", "rehearsal",
            "--mode", "Auto", "--defer-build", "--out", case,
        )
        self.assertEqual(created["status"], "ok", created)
        before = snapshot(case)
        for host in ("codex", "claude"):
            plan = command("parallel", case, "--host", host, "--dry-run")["result"]
            self.assertEqual((plan["host"], plan["started"], plan["missing"]), (host, 0, []))
        self.assertEqual(snapshot(case), before)
        workspace = Workspace(case)
        service = Service(workspace, confirm=lambda *_: True)

        def simulate(challenge):
            reply = service.invoke(
                request(workspace.read(), "approval.record", challenge_id=challenge, response="approve")
            )
            self.assertEqual(reply["status"], "ok", reply)

        def draft():
            reply = Coordinator(workspace, RecordingHost()).execute()
            self.assertEqual(reply["result"]["next"], "handover", reply)
            return workspace.read()["bundle"]["directory"]

        original = draft()

        # Correction: a lower margin changes the figures. The earlier draft stays.
        change = command("preview", case, "AS-002", "0.25", "--reason", "Fictional margin correction")["result"]
        self.assertEqual(command("package", case)["result"]["status"], "held")
        simulate(change["change_id"])
        self.assertEqual(command("apply", case, change["change_id"])["status"], "ok")
        corrected = draft()
        self.assertNotEqual(original, corrected)
        self.assertTrue((case / original / "ledger.json").is_file())

        # Review and handover to a colleague on the other host.
        self.assertEqual(command("verify", case)["status"], "ok")
        self.assertEqual(command("package", case)["result"]["status"], "held")
        simulate("handover")
        self.assertEqual(command("package", case)["result"]["status"], "ready")
        uid = workspace.read()["project_uid"]
        resumed = command("resume", case)
        self.assertEqual((resumed["status"], resumed["result"]["project_uid"]), ("ok", uid))
        self.assertEqual(resumed["result"]["bundle"]["directory"], corrected)
        self.assertEqual(command("history", case, "--revision", 1)["brief"]["nodes"]["AS-002"]["value"], "0.30")

        # Recovery: a damaged draft is reported, and the copy restores the same files.
        backup = storage / "backup"
        shutil.copytree(case, backup)
        saved = snapshot(case)
        (case / corrected / "estimate.xlsx").write_bytes(b"damaged")
        self.assertEqual(command("verify", case)["status"], "failed")
        shutil.rmtree(case)
        shutil.copytree(backup, case)
        self.assertEqual(snapshot(case), saved)
        self.assertEqual(command("verify", case)["status"], "ok")
        self.assertEqual(command("resume", case)["result"]["project_uid"], uid)

        # End of use: inventory the dedicated directory, delete it and recheck.
        baseline = self.root / "retention.json"
        listed = command("retention-audit", storage, "--deadline", "2027-01-31T00:00:00+09:00")
        self.assertEqual((listed["entries"], listed["empty"]), (2, False))
        baseline.write_text(json.dumps(listed))
        for folder in (case, backup):
            shutil.rmtree(folder)
        cleared = command("retention-audit", storage, "--baseline", baseline)
        self.assertEqual((cleared["phase"], cleared["entries"], cleared["empty"]), ("recheck", 0, True))
        self.assertFalse(cleared["physical_erasure_verified"])
        # Nothing above recorded a decision, so the report is unchanged.
        self.assertEqual(report(SOURCE, bundle)["tiers"], tiers)


if __name__ == "__main__":
    unittest.main()
