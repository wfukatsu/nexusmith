"""Keep ImageMath out of the application and the release smoke test (#50)."""

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN = {"ImageMath", "_imagingmath"}
MODULES = {f"PIL.{name}" for name in FORBIDDEN}


def forbidden_lookup(call, loaders):
    func = call.func
    name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
    if name == "getattr" and len(call.args) >= 2:
        attr = call.args[1]
        return isinstance(attr, ast.Constant) and attr.value in FORBIDDEN
    if name not in loaders:
        return False
    args = [*call.args, *(kw.value for kw in call.keywords)]
    literals = {arg.value for arg in args if isinstance(arg, ast.Constant)}
    if literals & MODULES:
        return True
    if "PIL" not in literals:
        return False
    if name == "__import__":
        return any(isinstance(item, ast.Constant) and item.value in FORBIDDEN
                   for arg in args if isinstance(arg, (ast.List, ast.Tuple)) for item in arg.elts)
    return any(f".{module}" in literals for module in FORBIDDEN)


def forbidden_lines(source):
    """Inspect source without importing the application or evaluating expressions."""
    tree = ast.parse(source)
    loaders = {"__import__", "import_module"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "importlib":
            loaders.update(a.asname for a in node.names if a.name == "import_module" and a.asname)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(a.name in MODULES for a in node.names):
                yield node.lineno
        elif isinstance(node, ast.ImportFrom):
            if node.module in MODULES or (
                node.module == "PIL" and any(a.name in FORBIDDEN or a.name == "*" for a in node.names)
            ):
                yield node.lineno
        elif (
            isinstance(node, ast.Attribute) and node.attr in FORBIDDEN
            or isinstance(node, ast.Call) and forbidden_lookup(node, loaders)
        ):
            yield node.lineno


class PillowPolicy(unittest.TestCase):
    def test_no_imagemath_in_application_or_release_checks(self):
        paths = sorted((ROOT / "nexusmith").rglob("*.py"))
        self.assertTrue(paths)
        paths.append(ROOT / "checks/release_scan.py")
        violations = [
            f"{path.relative_to(ROOT)}:{line}"
            for path in paths for line in forbidden_lines(path.read_bytes())
        ]
        self.assertFalse(violations, "Forbidden Pillow ImageMath access (#50) at " + ", ".join(violations))

    def test_reject_imports_aliases_and_literal_lookups(self):
        for source in (
            "from PIL import Image, ImageMath as math",
            "from PIL import _imagingmath",
            "from PIL import *",
            "import PIL.ImageMath as math",
            "from PIL.ImageMath import lambda_eval",
            "import PIL as p\np.ImageMath",
            "getattr(PIL, '_imagingmath')",
            "__import__('PIL.ImageMath')",
            "__import__('PIL', fromlist=['ImageMath'])",
            "importlib.import_module('PIL._imagingmath')",
            "importlib.import_module('.ImageMath', package='PIL')",
            "from importlib import import_module as load\nload(name='PIL.ImageMath')",
        ):
            with self.subTest(source=source):
                self.assertEqual(list(forbidden_lines(source)), [len(source.splitlines())])

    def test_allow_other_pillow_uses_and_documentation(self):
        source = '''
"""Do not use PIL.ImageMath."""
from PIL import Image, ImageDraw, ImageFont
import PIL.Image as raster
image = raster.open(path)  # ImageMath is prohibited.
'''
        self.assertEqual(list(forbidden_lines(source)), [])
