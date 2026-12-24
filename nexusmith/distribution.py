"""Build a reproducible, local review candidate. No signing, publishing or license decision."""

from datetime import date
from hashlib import sha256
from importlib.metadata import distribution
from io import BytesIO
from pathlib import Path
import tomllib
from zipfile import ZipFile, ZipInfo

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from .brief import decode, encoded, require
from .release import Component, PLUGIN_FILES, Release, Scan, evidence
from .workspace import read_local

MODULES = """
__init__ __main__ advisory artifacts bridge brief calculation_inputs changes cli comparison contracts
delivery discovery distribution edits evaluation exchange finance inspection intake knowledge ledger
organization outcomes parallel playbooks project protection prototype reading refresh release render
resources reviewer runtime scene service sources specialists telemetry workspace
""".split()


def configure(commands):
    p = commands.add_parser(
        "candidate", help="Build or check a private plugin archive, inventory and release holds"
    )
    p.add_argument("root", type=Path)
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("--out", type=Path)
    target.add_argument("--check", type=Path)
    p.set_defaults(handler=candidate)


def inventory(requirements):
    todo = [("nexusmith", req) for req in requirements]
    components = {}
    edges = set()
    while todo:
        parent, item = todo.pop()
        req = Requirement(item)
        if req.marker and not req.marker.evaluate({"extra": ""}):
            continue
        require(not req.extras and not req.url, "UNSUPPORTED_DEPENDENCY")
        key = canonicalize_name(req.name)
        dist = distribution(key)
        require(req.specifier.contains(dist.version, prereleases=True), "VERSION_MISMATCH", key)
        edges.add((parent, key))
        if key in components:
            continue
        meta = dist.metadata
        license_name = meta.get("License-Expression") or meta.get("License")
        if not license_name or len(license_name) > 140:
            license_name = " / ".join(
                c.split(" :: ")[-1]
                for c in meta.get_all("Classifier", [])
                if c.startswith("License :: OSI Approved ::")
            )
        components[key] = Component(key, dist.version, license_name or "NOASSERTION")
        todo.extend((key, s) for s in dist.requires or [])
    return tuple(components[k] for k in sorted(components)), sorted(edges)


def assemble(root):
    names = set(PLUGIN_FILES)
    names.update("nexusmith/" + name + ".py" for name in MODULES)
    require({p.stem for p in (root / "nexusmith").glob("*.py")} == set(MODULES), "UNREVIEWED_MODULE")
    raw = {}
    for name in sorted(names):
        path = root / name
        require(root.resolve() in path.resolve().parents, "UNSAFE_FILE")
        if name in ("nexusmith/__main__.py", "nexusmith/__init__.py"):
            require(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1, "UNSAFE_FILE")
            raw[name] = path.read_bytes()
        else:
            raw[name] = read_local(path.parent, path.name)
    project = tomllib.loads(raw["pyproject.toml"].decode())["project"]
    for host in ("claude", "codex"):
        manifest = decode(raw[f".{host}-plugin/plugin.json"])
        require(
            manifest["version"] == project["version"]
            and manifest["name"] == project["name"] == "nexusmith",
            "HOST_MISMATCH",
        )
    require(
        b"name: proposal" in raw["skills/proposal/SKILL.md"]
        and project["scripts"]["nexusmith"] == "nexusmith.cli:main",
        "HOST_MISMATCH",
    )
    components, edges = inventory(project["dependencies"])
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        for name, data in raw.items():
            info = ZipInfo(name)
            info.create_system = 3
            info.external_attr = (0o100755 if name == "scripts/nexusmith" else 0o100644) << 16
            archive.writestr(info, data)
    bundle = stream.getvalue()
    hashes = {k: sha256(v).hexdigest() for k, v in raw.items()}
    revision = sha256(encoded(hashes)).hexdigest()
    release = Release(
        project["version"],
        revision,
        sha256(bundle).hexdigest(),
        tuple(raw),
        components,
        ("claude@pending", "codex@pending"),
        ("previous-stable",),
    )
    return release, bundle, encoded(dict(sha256=release.sha256, files=hashes, dependencies=edges))


def write(folder, release, bundle, manifest, day):
    scan = Scan(release.sha256, "", "", False, False, False, False)
    blockers = evidence(folder, release, bundle, scan, [], day)
    for name, data in (("plugin.zip", bundle), ("inventory.json", manifest)):
        with (folder / name).open("xb") as stream:
            stream.write(data)
    return blockers


def candidate(args):
    from tempfile import TemporaryDirectory

    release, bundle, manifest = assemble(args.root)
    day = date.today().isoformat()
    if args.check:
        with TemporaryDirectory() as tmp:
            expected = Path(tmp) / "expected"
            day = decode(read_local(args.check, "verification.json"))["checked_at"]
            date.fromisoformat(day)
            blockers = write(expected, release, bundle, manifest, day)
            for file in expected.iterdir():
                require(
                    read_local(args.check, file.name) == file.read_bytes(), "CANDIDATE_MISMATCH", file.name
                )
    else:
        require(not args.out.exists(), "DIRECTORY_NOT_EMPTY")
        blockers = write(args.out, release, bundle, manifest, day)
    return dict(
        sha256=release.sha256,
        components=len(release.components),
        files=len(release.files),
        checked=bool(args.check),
        distribution="held",
        blockers=[*blockers, "name and license undecided"],
    )
