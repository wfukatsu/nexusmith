"""Release checks use local, synthetic archives only."""

import unittest
from io import BytesIO
from zipfile import ZipFile

from checks.release_scan import check_wheel
from nexusmith.brief import Problem


def archive(files):
    stream = BytesIO()
    with ZipFile(stream, "w") as output:
        for key, value in files.items():
            output.writestr(key, value)
    return stream.getvalue()


class ReleaseScan(unittest.TestCase):
    def test_pdf_pin_extras_and_relocated_learning_data_must_match(self):
        project = """[project]
version = "1.0"
requires-python = ">=3.11"
dependencies = ["pypdf==7.4.2"]
[project.optional-dependencies]
google = ["google-auth>=2.30,<3"]
[project.scripts]
nexusmith = "nexusmith.cli:main"
[tool.setuptools.package-dir]
"nexusmith.learning_docs" = "docs"
[tool.setuptools.package-data]
"nexusmith.learning_docs" = ["examples/learning-slides.*.json"]
"""
        plugin = archive({
            "LICENSE": "notice", "pyproject.toml": project, "docs/other.md": "not packaged",
            "docs/examples/learning-slides.en.json": "{}",
        })
        prefix = "nexusmith-1.dist-info/"
        metadata = (
            "Name: nexusmith\nLicense-Expression: MIT\nVersion: 1.0\nRequires-Python: >=3.11\n"
            "Requires-Dist: pypdf==7.4.2\nProvides-Extra: google\n"
            'Requires-Dist: google-auth<3,>=2.30; extra == "google"\n'
        )
        example = "nexusmith/learning_docs/examples/learning-slides.en.json"
        files = {
            prefix + "METADATA": metadata,
            prefix + "entry_points.txt": "[console_scripts]\nnexusmith = nexusmith.cli:main\n",
            prefix + "licenses/LICENSE": "notice",
            example: "{}",
        }
        check_wheel(plugin, archive(files))
        for changed in (
            metadata.replace("7.4.2", "6.21.4"),
            metadata.replace("Provides-Extra: google\n", ""),
            metadata.replace('; extra == "google"', ""),
            metadata.replace("google-auth<3", "google-auth<4"),
            metadata + "Requires-Dist: other\n",
        ):
            with self.subTest(metadata=changed), self.assertRaisesRegex(Problem, "WHEEL_METADATA_MISMATCH"):
                check_wheel(plugin, archive({**files, prefix + "METADATA": changed}))
        for changed in (
            {k: v for k, v in files.items() if k != example},
            {**files, example: "changed"},
            {**files, "nexusmith/learning_docs/other.md": "not packaged"},
        ):
            with self.subTest(files=changed.keys()), self.assertRaisesRegex(Problem, "WHEEL_CONTENT_MISMATCH"):
                check_wheel(plugin, archive(changed))

    def test_mit_notice_and_application_payload_must_match(self):
        prefix = "nexusmith-1.dist-info/"
        project = """[project]
version = "1.0"
requires-python = ">=3.11"
dependencies = ["Pillow>=11,<14"]
[project.scripts]
nexusmith = "nexusmith.cli:main"
"""
        plugin = archive({"LICENSE": "notice", "nexusmith/cli.py": "code", "pyproject.toml": project})
        metadata = ("Name: nexusmith\nLicense-Expression: MIT\nVersion: 1.0\n"
                    "Requires-Python: >=3.11\nRequires-Dist: pillow<14,>=11\n")
        files = {
            prefix + "METADATA": metadata,
            prefix + "entry_points.txt": "[console_scripts]\nnexusmith = nexusmith.cli:main\n",
            prefix + "licenses/LICENSE": "notice",
            "nexusmith/cli.py": "code",
        }
        check_wheel(plugin, archive(files))
        for key, value, code in (
            (prefix + "METADATA", "Name: nexusmith\n", "LICENSE_MISMATCH"),
            (prefix + "licenses/LICENSE", "other", "LICENSE_MISMATCH"),
            (prefix + "METADATA", metadata.replace("1.0", "2.0"), "WHEEL_METADATA_MISMATCH"),
            (prefix + "METADATA", metadata.replace("3.11", "3.14"), "WHEEL_METADATA_MISMATCH"),
            (prefix + "METADATA", metadata.replace("<14", "<15"), "WHEEL_METADATA_MISMATCH"),
            (prefix + "entry_points.txt", "[console_scripts]\nnexusmith = other:main\n",
             "WHEEL_ENTRY_POINT_MISMATCH"),
            ("nexusmith/cli.py", "changed", "WHEEL_CONTENT_MISMATCH"),
            ("other.py", "extra", "WHEEL_CONTENT_MISMATCH"),
        ):
            with self.subTest(key=key), self.assertRaisesRegex(Problem, code):
                check_wheel(plugin, archive({**files, key: value}))
