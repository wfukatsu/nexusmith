"""Exercise an installed plugin's launcher with short-lived fictional test grants."""

import argparse
import json
import os
import subprocess
from pathlib import Path

from tests.test_rollout import Rollout


def check(plugin):
    fixture = Rollout()
    fixture.setUp()
    results = {}
    env = dict(os.environ, NEXUSMITH_AUTHORITY=str(fixture.authority))
    env.pop("NEXUSMITH_KEY_REF", None)

    def expect(label, expected, *args):
        run = subprocess.run(
            ["sh", "scripts/nexusmith", *map(str, args)],
            check=False,
            cwd=plugin,
            env=env,
            capture_output=True,
            timeout=40,
        )
        result = json.loads(run.stdout)
        actual = result.get("grant") or result.get("status")
        if actual != expected or (run.returncode == 0) != (expected != "denied"):
            raise RuntimeError(f"{label} expected {expected}, got {actual}")
        results[label] = actual

    try:
        case = fixture.case
        scope = ("--customer", "client", "--project", "alpha")
        expect("preflight", "read_edit_verified", "access-check", *scope)
        expect(
            "create", "ok", "run", "nexusmith/examples/bakery.json", *scope, "--mode", "Auto", "--out", case
        )
        expect("resume", "ok", "resume", case)
        expect("self_review", "denied", "verify", case)
        expect("self_approval", "denied", "package", case)
        fixture.issue(subject="independent", permissions=["read", "verify"])
        expect("independent_verification", "ok", "verify", case)
        fixture.issue(subject="independent", permissions=["read"])
        expect("after_role_change", "denied", "verify", case)
        fixture.issue(project_id="beta")
        expect("other_project", "denied", "resume", case)
        fixture.issue(revoked=True)
        for action in ("build", "resume", "package"):
            expect("revoked_" + action, "denied", action, case)
        fixture.grant.unlink()
        expect("removed_grant", "denied", "resume", case)
        return results
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plugin", type=Path, help="Root of an installed test plugin after setup")
    print(json.dumps(check(parser.parse_args().plugin.resolve()), indent=2))
