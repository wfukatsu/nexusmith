"""Rehearse an interrupted setup with a disposable cache and a fictional case."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def snapshot(root):
    return {
        file.relative_to(root): hashlib.sha256(file.read_bytes()).hexdigest()
        for file in root.rglob("*")
        if file.is_file()
    }


def exercise(plugin):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        case = root / "case"
        env = dict(os.environ, XDG_CACHE_HOME=tmp, NEXUSMITH_PYTHON=sys.executable)
        for key in ("NEXUSMITH_AUTHORITY", "NEXUSMITH_KEY_REF"):
            env.pop(key, None)

        def launch(*args, expected=0, **settings):
            result = subprocess.run(
                ["sh", "scripts/nexusmith", *args],
                check=False,
                cwd=plugin,
                env=dict(env, **settings),
                timeout=180,
                capture_output=True,
            )
            if result.returncode != expected:
                raise RuntimeError(f"Unexpected {args[0]} exit status {result.returncode}")
            if args[0] != "setup" and not expected and json.loads(result.stdout)["status"] != "ok":
                raise RuntimeError(f"Could not verify {args[0]}")

        # Force a build dependency failure before the installation can become ready.
        launch("setup", expected=1, PIP_CONFIG_FILE=os.devnull, PIP_NO_INDEX="1", PIP_FIND_LINKS="")
        launch("demo", "--out", case, expected=22)
        if case.exists() or list((root / "nexusmith").glob("*/ready")):
            raise RuntimeError("Incomplete setup became usable")
        launch("setup")
        launch("demo", "--out", case)
        launch("verify", case)
        before = snapshot(case)
        (marker,) = (root / "nexusmith").glob("*/ready")
        marker.write_text("wrong-environment\n")
        launch("resume", case, expected=22)
        launch("setup")
        launch("resume", case)
        launch("verify", case)
        if not before or snapshot(case) != before:
            raise RuntimeError("Recovery changed the original case")
        return {
            "failed_install_blocked": True,
            "wrong_marker_blocked": True,
            "recovered": True,
            "preserved_files": len(before),
            "python": sys.version.split()[0],
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plugin", type=Path, help="Trusted test installation of the plugin")
    print(json.dumps(exercise(parser.parse_args().plugin.resolve())))
