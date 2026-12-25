"""Negative as well as positive checks; no network or host credentials."""
import json
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

try:
    from checks import __main__ as contracts
except ModuleNotFoundError as error:
    if error.name not in {"jsonschema", "yaml"}:
        raise
    raise unittest.SkipTest("install checks/requirements.txt to run the contract checks") from error
from checks.schema import generate
from nexusmith.contracts import INPUTS, Action


class ContractTests(unittest.TestCase):
    def test_example_requires_a_mapping(self):
        with self.assertRaisesRegex(TypeError, "expected mapping"):
            contracts.check_example([], "concept", generate())

    def test_implementation_language(self):
        # Scope this check to shipped instructions, code, fixtures and configuration.
        # Customer workspaces and documentation may contain any language.
        root = contracts.ROOT
        paths = [root / "pyproject.toml", root / "scripts/nexusmith"]
        for directory in ("nexusmith", "tests", "checks", "skills", "schemas", ".github",
                          ".agents", ".claude-plugin", ".codex-plugin"):
            paths.extend(p for p in (root / directory).rglob("*")
                         if p.suffix in {".py", ".json", ".yaml", ".yml", ".sh"} or p.name == "SKILL.md")
        japanese = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uff66-\uff9f]")
        for path in paths:
            with self.subTest(path=path.relative_to(root)):
                text = path.read_text(encoding="utf-8")
                if path.suffix == ".json":
                    text = json.dumps(json.loads(text), ensure_ascii=False)
                self.assertNotRegex(text, japanese)

    def test_at58_workflow_parses_and_runs_contract_checks(self):
        path = contracts.ROOT / ".github/workflows/verify.yml"
        workflow = contracts.yaml.safe_load(path.read_text(encoding="utf-8"))
        steps = workflow["jobs"]["verify"]["steps"]
        self.assertIn("python -m checks", [step.get("run") for step in steps])

    def test_at58_all_examples_and_saved_schema(self):
        self.assertEqual(contracts.check(), [])
        self.assertEqual(set(Action), set(INPUTS))
        self.assertEqual(len(Action), 20)

    def test_at58_bad_requests_and_responses_include_path_and_line(self):
        name = "DETAILED_DESIGN.md"
        original = (contracts.ROOT / name).read_text(encoding="utf-8")
        for before, after in (
            ('"purpose": "internal_analysis",', ""),
            ('"action": "change.preview"', '"action": "change.silent"'),
            ('"expected_content_rev": 17', '"expected_content_rev": "17"'),
            ('"schema_version": "1.0"', '"schema_version": "2.0"'),
            ('"policy_ref": "POL-001@1"', '"policy_ref": "POL-001"'),
            ('"status": "conflict"', '"status": "unexpected"'),
            ('"retry": "after_refresh"', '"retry": "now"'),
            ('"action": "change.apply"', '"action": "change.apply", "action": "change.apply"'),
            ("min_independence: L2", "min_independence: L9"),
            ("<!-- example:fact -->", ""),
        ):
            with self.subTest(before=before):
                self.assertIn(before, original)
                errors = contracts.check_document(name, original.replace(before, after, 1), generate())
                self.assertRegex(errors[0], r"DETAILED_DESIGN\.md:\d+:")

    def test_at58_yaml_duplicate_and_unregistered_action(self):
        name = "BASIC_DESIGN.md"
        text = (contracts.ROOT / name).read_text(encoding="utf-8")
        for bad in ("action: change.hide", "action: change.preview\n  action: change.preview"):
            errors = contracts.check_document(name, text.replace("action: change.preview", bad, 1), generate())
            self.assertRegex(errors[0], r"BASIC_DESIGN\.md:\d+:")

    def test_at58_registry_table_and_saved_schema_drift(self):
        name = "DETAILED_DESIGN.md"
        text = (contracts.ROOT / name).read_text(encoding="utf-8")
        for before, after in (("`task.run`", "`task.unknown`"),
                              ("task_ref, input_refs, budget_request", "task_ref, input_refs")):
            self.assertTrue(contracts.check_document(name, text.replace(before, after), generate()))
        with patch.dict(INPUTS):
            del INPUTS[Action.RUN]
            with self.assertRaises(ValueError):
                generate()
        with TemporaryDirectory() as tmp:
            saved = Path(tmp) / "schema.json"
            saved.write_text("{}")
            with patch.object(contracts, "SCHEMA", saved):
                self.assertTrue(any("out of date" in issue for issue in contracts.check()))
