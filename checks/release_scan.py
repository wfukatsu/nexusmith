"""Collect a runtime-specific, private release check without approving distribution."""

import argparse
import json
import platform
import subprocess
import sys
import tomllib
from collections import Counter
from configparser import ConfigParser
from email.parser import BytesParser
from hashlib import sha256
from io import BytesIO
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

from packaging.markers import Marker
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name
from PIL import Image

from nexusmith.brief import decode, require
from nexusmith.distribution import assemble, package_gaps
from nexusmith.release import PILLOW_ADVISORY


def wheel_requirements(project):
    """Include each optional requirement only under its declared extra."""
    for item in project["dependencies"]:
        yield Requirement(item)
    for extra, items in project.get("optional-dependencies", {}).items():
        for item in items:
            req = Requirement(item)
            condition = f'({req.marker}) and ' if req.marker else ""
            req.marker = Marker(f'{condition}extra == "{canonicalize_name(extra)}"')
            yield req


def wheel_sources(source, setup):
    """Map installed paths to the original files, including relocated course data."""
    files = {key: key for key in source.namelist() if key.startswith("nexusmith/")}
    for package, root in setup.get("package-dir", {}).items():
        for pattern in setup.get("package-data", {}).get(package, []):
            matches = [key for key in source.namelist() if PurePosixPath("/" + key).match(f"/{root}/{pattern}")]
            require(matches, "WHEEL_CONTENT_MISMATCH")
            for key in matches:
                dest = package.replace(".", "/") + "/" + key.removeprefix(root + "/")
                require(dest not in files, "WHEEL_CONTENT_MISMATCH")
                files[dest] = key
    return files


def check_wheel(plugin, wheel):
    """Check the same Python code, packaged data and MIT notice in both archives."""
    with ZipFile(BytesIO(plugin)) as source, ZipFile(BytesIO(wheel)) as built:
        names = built.namelist()
        metadata = [name for name in names if name.endswith(".dist-info/METADATA")]
        require(len(names) == len(set(names)) and len(metadata) == 1, "INVALID_WHEEL")
        info = BytesParser().parsebytes(built.read(metadata[0]))
        prefix = metadata[0].removesuffix("METADATA")
        require(
            info["Name"] == "nexusmith" and info["License-Expression"] == "MIT"
            and built.read(prefix + "licenses/LICENSE") == source.read("LICENSE"),
            "LICENSE_MISMATCH",
        )
        config = tomllib.loads(source.read("pyproject.toml").decode())
        project = config["project"]
        require(
            info.get_all("Version") == [project["version"]]
            and len(info.get_all("Requires-Python", [])) == 1
            and SpecifierSet(info["Requires-Python"]) == SpecifierSet(project["requires-python"])
            and sorted(info.get_all("Provides-Extra", []))
            == sorted(map(canonicalize_name, project.get("optional-dependencies", {})))
            and Counter(map(Requirement, info.get_all("Requires-Dist", []))) == Counter(wheel_requirements(project)),
            "WHEEL_METADATA_MISMATCH",
        )
        entry = prefix + "entry_points.txt"
        require(entry in names, "WHEEL_ENTRY_POINT_MISMATCH")
        commands = ConfigParser(interpolation=None)
        commands.optionxform = str
        commands.read_string(built.read(entry).decode())
        require(
            not commands.defaults() and commands.sections() == ["console_scripts"]
            and dict(commands["console_scripts"]) == project["scripts"],
            "WHEEL_ENTRY_POINT_MISMATCH",
        )
        files = wheel_sources(source, config.get("tool", {}).get("setuptools", {}))
        require(
            files.keys() == {key for key in names if not key.startswith(prefix)}
            and all(source.read(original) == built.read(name) for name, original in files.items()),
            "WHEEL_CONTENT_MISMATCH",
        )


def inspect(directory, wheel_path, cache):
    release, plugin, _ = assemble(Path.cwd())
    require((directory / "plugin.zip").read_bytes() == plugin, "CANDIDATE_MISMATCH")
    wheel = wheel_path.read_bytes()
    check_wheel(plugin, wheel)
    stream = BytesIO()
    Image.new("RGB", (4, 4), (20, 30, 40)).save(stream, format="PNG")
    with Image.open(stream, formats=["PNG"]) as image:
        require(image.size == (4, 4) and image.getpixel((0, 0)) == (20, 30, 40), "PNG_MISMATCH")
    runtime = f"{sys.version_info.major}.{sys.version_info.minor}"
    db = cache / "db/metadata.json"
    metadata = decode(db.read_bytes())
    sbom_path = directory / "sbom.cdx.json"
    sbom = sbom_path.read_bytes()
    output = subprocess.run(
        ["trivy", "sbom", "--cache-dir", cache, "--skip-db-update", "--offline-scan",
         "--scanners", "vuln", "--list-all-pkgs", "--format", "json", sbom_path],
        stdout=subprocess.PIPE, check=True, timeout=300,
    )
    report = json.loads(output.stdout)
    require(
        report["ArtifactType"] == "cyclonedx" and sbom_path.read_bytes() == sbom
        and metadata == decode(db.read_bytes()),
        "SCAN_INPUT_CHANGED",
    )
    fields = ("VulnerabilityID", "PkgName", "InstalledVersion", "FixedVersion", "Severity")
    row = {
        "runtime": runtime,
        "python": platform.python_version(),
        "sha256": release.sha256,
        "wheel_sha256": sha256(wheel).hexdigest(),
        "sbom_sha256": sha256(sbom).hexdigest(),
        "created": report["CreatedAt"],
        "tool": "Trivy " + report["Trivy"]["Version"],
        "database": {"version": metadata["Version"], "updated_at": metadata["UpdatedAt"]},
        "packages": sorted(
            p["Identifier"]["PURL"] for result in report["Results"] for p in result.get("Packages", [])
        ),
        "findings": [
            {k: item.get(k) for k in fields}
            for result in report["Results"] for item in result.get("Vulnerabilities", [])
        ],
        "affected_pillow": any(
            c.name == "pillow" and PILLOW_ADVISORY.specifier.contains(c.version, prereleases=True)
            for c in release.components
        ),
        "mit_notice_verified": True,
        "png_round_trip": True,
        "distribution": "held",
    }
    require(not package_gaps(runtime, sbom, row, release), "INCOMPLETE_SCAN")
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("wheel", type=Path)
    parser.add_argument("cache", type=Path)
    args = parser.parse_args()
    print(json.dumps(inspect(args.candidate, args.wheel, args.cache), indent=2))
