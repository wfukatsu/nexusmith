"""Run the isolated, installed course workflow with synthetic review decisions."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

import nexusmith
from nexusmith.cli import main
from nexusmith.learning_review import PERSPECTIVES
from nexusmith.learning_workflow import DEFAULTS


def run(source, *args):
    if main(["learning-slides", str(source), *map(str, args)]) != 0:
        raise RuntimeError(f"Failed to run {args[0]}")


def check(root):
    package = Path(nexusmith.__file__).resolve().parent
    assert package.is_relative_to(Path(sys.prefix).resolve())
    assert (package/"learning_assets/references/review-checklist.md").is_file()
    source = package/"learning_docs/examples"
    answers = root/"answers.json"
    answers.write_text(json.dumps(DEFAULTS))
    run(answers, "--intake", root/"settings")
    versions = []
    for lang in ("en", "ja"):
        manuscript = source/f"learning-slides.{lang}.json"
        draft = root/lang
        production = draft/"production"
        run(manuscript, "--course", draft, "--settings", root/"settings")
        manifest = json.loads((production/"manifest.json").read_bytes())
        assert len(manifest["pages"]) == 36
        assert all(not p["issues"] for p in manifest["pages"].values())
        versions.append((sorted(manifest["hashes"]), sorted(manifest["pages"])))
        for role in PERSPECTIVES:
            log = production/(role+".jsonl")
            rows = [json.loads(line) for line in log.read_bytes().splitlines()]
            for row in rows:
                row.update(decision="pass", evidence=f"Synthetic {role} fixture for {row['page']}")
            log.write_text("".join(json.dumps(row)+"\n" for row in rows))
        run(manuscript, "--finalize", draft)
        with ZipFile(draft/"delivery/course-bundle.zip") as bundle:
            assert len(bundle.namelist()) == 6 and bundle.testzip() is None
    assert versions[0] == versions[1]


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, patch("socket.socket.connect", side_effect=AssertionError):
        check(Path(tmp))
