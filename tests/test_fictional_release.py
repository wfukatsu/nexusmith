"""Unit tests for the offline fictional release and readiness exercise (#46/#50/#83)."""

import json
import stat
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith import distribution, release
from nexusmith.brief import ROOT, Problem
from tests.fictional_release import (
    CURRENT_ADVISORY,
    RIGHTS_HOLD,
    SIMULATED_ADVISORY,
    _write_synthetic_evidence,
    exercise,
)

SOURCE = ROOT.parent


class FictionalReleaseTests(unittest.TestCase):
    def test_exercise_validates_current_candidate_and_synthetic_controls(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "release-exercise"
            result = exercise(out)

            self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o700)
            retained = sorted(path.relative_to(out).as_posix() for path in out.rglob("*"))
            self.assertEqual(retained, ["summary.json"])

            summary_path = out / "summary.json"
            self.assertEqual(stat.S_IMODE(summary_path.stat().st_mode), 0o600)
            stored = json.loads(summary_path.read_text(encoding="utf-8"))
            self.assertEqual(stored, result)
            self.assertEqual(json.loads(json.dumps(result)), result)

            self.assertIs(result["fictional"], True)
            self.assertEqual(result["distribution"], "held")
            self.assertEqual(result["actual_approvals"], 0)
            self.assertTrue(result["authorization"].startswith("none"))
            self.assertEqual(result["issues"], [46, 50, 83])

            checks = result["checks"]
            self.assertIsInstance(checks, dict)
            self.assertTrue(checks)
            for name, passed in checks.items():
                self.assertIs(passed, True, name)

            current_release = distribution.assemble(SOURCE)[0]
            pillow_vulnerable = any(
                c.name == "pillow"
                and release.PILLOW_ADVISORY.specifier.contains(c.version, prereleases=True)
                for c in current_release.components
            )
            self.assertEqual(result["packaging"]["license"], "MIT")
            self.assertEqual(result["packaging"]["candidate_sha256"], current_release.sha256)
            self.assertEqual(result["packaging"]["pillow_advisory_active"], pillow_vulnerable)

            real = result["real_candidate"]
            self.assertEqual(real["distribution"], "held")
            self.assertIsNone(real["synthetic"])
            self.assertEqual(real["evidence_status"]["candidate"], "shown")
            for area in (
                "content",
                "dependencies_rights",
                "vulnerabilities",
                "compatibility",
                "access_audit",
                "recovery",
            ):
                self.assertEqual(real["evidence_status"][area], "held", area)
            self.assertEqual(
                real["tier_use"],
                {"fictional": "allowed", "internal": "held", "customer_trial": "held"},
            )
            self.assertIn(RIGHTS_HOLD, real["blockers"])
            self.assertIs(real["held_conditions"]["unresolved_names_and_rights"], True)
            self.assertIs(real["held_conditions"]["org_access"], True)
            self.assertIs(real["held_conditions"]["real_approval"], True)
            self.assertEqual(real["held_conditions"]["current_advisory"], pillow_vulnerable)

            controls = result["controls"]
            self.assertIs(controls["synthetic_approval"]["synthetic"], True)
            self.assertEqual(controls["synthetic_approval"]["distribution"], "held")
            self.assertEqual(
                controls["synthetic_approval"]["tier_use"],
                {"fictional": "allowed", "internal": "held", "customer_trial": "held"},
            )
            self.assertEqual(
                controls["synthetic_approval"]["advisory_held_despite_clean_scan"],
                pillow_vulnerable,
            )

            sim = controls["simulated_vulnerability"]
            self.assertIn(f"unresolved: {SIMULATED_ADVISORY}", sim["vulnerability_holds"])
            self.assertIn(CURRENT_ADVISORY, sim["assess_pillow_blockers"])
            self.assertIn(
                f"unresolved: {SIMULATED_ADVISORY}",
                sim["assess_expired_exception_blockers"],
            )

            changed = controls["changed_candidate"]
            self.assertEqual(changed["candidate_check_error"], "CANDIDATE_MISMATCH")
            self.assertEqual(changed["readiness_error"], "CANDIDATE_MISMATCH")
            self.assertIn("unverified build", changed["assess_tampered_blockers"])
            self.assertIn("unexpected files", changed["assess_unapproved_path_blockers"])

            audit = controls["missing_and_invalid_audit"]
            self.assertIn("no record for this candidate", audit["missing_holds"])
            self.assertIn("recorded check did not pass", audit["failed_holds"])
            self.assertIn("record file missing or changed", audit["changed_file_holds"])

            approvals = controls["expired_and_mismatched_approval"]
            self.assertEqual(approvals["expired_owner_decision"], "approval past its recheck date")
            self.assertEqual(
                approvals["wrong_candidate_owner_decision"],
                "approval for a different candidate",
            )
            self.assertEqual(approvals["conflicting_owner_decision"], "conflicting decisions")
            self.assertEqual(approvals["fictional_unapproved_info_use"], "held")

            raw_summary = summary_path.read_text(encoding="utf-8")
            for disallowed in ("bomFormat", "CycloneDX", "report_sha256", "plugin.zip"):
                self.assertNotIn(disallowed, raw_summary)

    def test_bad_scan_cannot_pass_as_a_successful_advisory_control(self):
        for injected, failed_check in (
            (False, "current_advisory_status_enforced"),
            (True, "simulated_known_vulnerability_held"),
        ):
            def broken_scan(*args, injected=injected, **kwargs):
                evidence, payload = _write_synthetic_evidence(*args, **kwargs)
                if bool(kwargs.get("extra_findings")) == injected:
                    path = evidence.parent / "scan.json"
                    scan = json.loads(path.read_text(encoding="utf-8"))
                    scan["scans"][0]["sbom_sha256"] = "0" * 64
                    path.write_text(json.dumps(scan), encoding="utf-8")
                return evidence, payload

            with self.subTest(injected=injected), TemporaryDirectory() as tmp:
                out = Path(tmp) / "release"
                with (
                    patch("tests.fictional_release._write_synthetic_evidence", side_effect=broken_scan),
                    self.assertRaises(Problem) as raised,
                ):
                    exercise(out)
                self.assertEqual(raised.exception.code, "FICTIONAL_RELEASE_CHECK_FAILED")
                self.assertEqual(raised.exception.path, failed_check)
                self.assertFalse((out / "summary.json").exists())

    def test_exercise_rejects_existing_directory(self):
        with TemporaryDirectory() as tmp:
            existing = Path(tmp) / "already-exists"
            existing.mkdir(mode=0o700)
            with self.assertRaises(FileExistsError):
                exercise(existing)
            self.assertEqual(list(existing.iterdir()), [])

            created = Path(tmp) / "fresh"
            first = exercise(created)
            before = (created / "summary.json").read_bytes()
            with self.assertRaises(FileExistsError):
                exercise(created)
            self.assertEqual((created / "summary.json").read_bytes(), before)
            self.assertIs(first["fictional"], True)


if __name__ == "__main__":
    unittest.main()
