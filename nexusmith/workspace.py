"""One private workspace per project. SQLite is the commit point for every host."""

import json
import os
import re
import sqlite3
import stat
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

from .brief import Problem, digest, require


def read_local(directory, name, limit=32_000_000):
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}", name), "INVALID_REFERENCE")
    return read_input_file(Path(directory) / name, limit)


def read_input_file(path, limit=32_000_000):
    """Allow localized filenames only for explicit input paths, never embedded references."""
    directory, name = path.parent, path.name
    require(name and name not in (".", ".."), "INVALID_REFERENCE")
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb") as src:
            info = os.fstat(src.fileno())
            require(
                stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= limit,
                "UNSAFE_FILE",
                status="denied",
            )
            data = src.read(limit + 1)
            require(len(data) <= limit, "UNSAFE_FILE", status="denied")
            return data
    finally:
        os.close(fd)


def dump(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


class Workspace:
    def __init__(self, root, sealed=False):
        self.sealed = sealed
        self.private_metadata = False
        self.root = Path(root).absolute()
        self.db = self.root / "history.sqlite"
        self.inbox = self.root / "inbox"

    def protect(self, data):
        if not self.sealed:
            return data
        from .protection import cipher

        return cipher().encrypt(data)

    def reveal(self, data):
        if not self.sealed:
            return data
        from .protection import open_bytes

        return open_bytes(data)

    def pack(self, data):
        return self.protect(dump(data).encode()).decode()

    def unpack(self, data):
        return json.loads(self.reveal(data.encode()))

    def read_file(self, directory, name, limit=32_000_000):
        data = self.reveal(read_local(directory, name, 2 * limit + 256 if self.sealed else limit))
        require(len(data) <= limit, "UNSAFE_FILE")
        return data

    @contextmanager
    def connect(self, create=False):
        if create:
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        require(self.root.is_dir() and not self.root.is_symlink(), "STORE_UNAVAILABLE", status="denied")
        info = self.root.stat()
        require(
            info.st_uid == os.getuid() and not info.st_mode & 0o077,
            "PRIVATE_DIRECTORY_REQUIRED",
            status="denied",
        )
        if create and not self.db.exists():
            require(not any(self.root.iterdir()), "DIRECTORY_NOT_EMPTY", status="denied")
        if create and self.db.exists():
            require(
                self.db.is_file() and self.db.stat().st_nlink == 1, "STORE_UNAVAILABLE", status="denied"
            )
        require(
            not self.db.is_symlink() and (create or self.db.is_file()), "STORE_UNAVAILABLE", status="denied"
        )
        with closing(sqlite3.connect(self.db, timeout=30, isolation_level=None)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            if create and db.execute("PRAGMA user_version").fetchone()[0] == 0:
                require(
                    not db.execute("SELECT name FROM sqlite_master").fetchone(),
                    "UNSUPPORTED_VERSION",
                    status="unsupported",
                )
                db.execute(
                    "CREATE TABLE IF NOT EXISTS identity(uid TEXT PRIMARY KEY, customer TEXT, project TEXT, purpose TEXT)"
                )
                db.execute(
                    "CREATE TABLE IF NOT EXISTS log(seq INTEGER PRIMARY KEY, rev INTEGER, op TEXT UNIQUE,"
                    "intent TEXT, snapshot TEXT, receipt TEXT)"
                )
                db.execute("PRAGMA user_version=3" if self.sealed else "PRAGMA user_version=1")
                self.inbox.mkdir(mode=0o700, exist_ok=True)
            version = db.execute("PRAGMA user_version").fetchone()[0]
            require(
                version in (1, 2, 3),
                "UNSUPPORTED_VERSION",
                status="unsupported",
            )
            self.sealed = version in (2, 3)
            self.private_metadata = version == 3
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def read(self, rev=None):
        from .organization import access

        with self.connect() as db:
            latest = db.execute("SELECT snapshot FROM log ORDER BY seq DESC LIMIT 1").fetchone()
            require(latest, "INVALID_REFERENCE")
            current = self.unpack(latest[0])
            actor = access(current)
            if rev is None:
                return current
            row = db.execute(
                "SELECT snapshot FROM log WHERE rev=? ORDER BY seq DESC LIMIT 1", (rev,)
            ).fetchone()
            require(row, "INVALID_REFERENCE")
            snapshot = self.unpack(row[0])
            self.check_replay(current, snapshot)
            require(actor == access(current), "GRANT_CHANGED", status="denied")
            return snapshot

    def check_replay(self, current, snapshot):
        """An old revision or cached operation cannot restore withdrawn evidence."""
        from .changes import source_holds

        require(
            not source_holds(self, current) and not source_holds(self, snapshot),
            "SOURCE_UNVERIFIED",
            status="denied",
        )
        imports = snapshot.get("imports", {})
        current_imports = current.get("imports", {})
        sources = snapshot.get("sources", {})
        current_sources = current.get("sources", {})
        if (
            imports
            or current_imports
            or sources
            or current_sources
            or snapshot.get("knowledge")
            or current.get("knowledge")
        ):
            require(
                all(
                    all(
                        current_imports.get(key, {}).get(field) == item[field]
                        for field in ("ref", "retrieved_at", "digest")
                    )
                    for key, item in imports.items()
                )
                and all(
                    item.get("revision") == 1
                    for key, item in current_imports.items()
                    if key not in imports
                )
                and all(
                    current_sources.get(sid, {}).get("ref") == item.get("ref")
                    and not current_sources.get(sid, {}).get("unverified")
                    for sid, item in sources.items()
                )
                and all(
                    item.get("ref") == f"{sid}@1" and not item.get("unverified")
                    for sid, item in current_sources.items()
                    if sid not in sources
                )
                and snapshot.get("knowledge") == current.get("knowledge"),
                "SOURCE_UNVERIFIED",
                status="denied",
            )

    def check_review_replay(self, state, snapshot, request):
        """A cached success is evidence about a particular review, never a fresh grant."""
        from . import assurance, handover
        from .service import gate, verify

        review = snapshot.get("review") or {}
        if review.get("level") in ("L3", "L4") and not review.get("issues"):
            require(
                review == state.get("review") and assurance.current(state) and not verify(self, state),
                "RECHECK_REQUIRED", status="denied",
            )
        if (snapshot.get("package") or {}).get("status") == "ready":
            require(
                snapshot["package"] == state.get("package") and handover.valid_package(self, state),
                "PACKAGE_NOT_READY", status="denied",
            )
        if request.get("challenge_id") == "handover" and request.get("response") == "approve":
            require(
                snapshot["confirmations"].get("handover") == state["confirmations"].get("handover")
                and not handover.manifest(self, state)["issues"],
                "RECHECK_REQUIRED", status="denied",
            )
            gate(state, "handover")

    def prior_resources(self, state):
        """Recover file/version pairs for cases written before receipts tracked prior copies."""
        imports = state.get("imports", {})
        prior = {
            key: {tuple(pair) for pair in item.get("prior_copies", [])} for key, item in imports.items()
        }
        missing = {k for k, i in imports.items() if i["revision"] > 1 and "prior_copies" not in i}
        if missing:
            with self.connect() as db:
                for row in db.execute("SELECT snapshot FROM log ORDER BY seq"):
                    old = self.unpack(row[0])
                    require(old["project_uid"] == state["project_uid"], "SCOPE_DENIED", status="denied")
                    for key in missing:
                        item = old.get("imports", {}).get(key)
                        if item and item["revision"] < imports[key]["revision"]:
                            prior[key].add((item["file"], item["version"]))
        return prior

    def write_files(self, files, version):
        # New directories only. Interruption can leave an unreferenced draft but
        # never modifies the previous generation or advances its receipt.
        name = f"draft-{version:04d}-{uuid4().hex[:12]}"
        path = self.root / name
        path.mkdir(mode=0o700)
        for filename, data in files.items():
            require(Path(filename).name == filename and filename not in ("", ".", ".."))
            with (path / filename).open("xb") as file:
                file.write(self.protect(data))
                file.flush()
                os.fsync(file.fileno())
        for directory in (path, self.root):
            fd = os.open(directory, os.O_DIRECTORY | os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        return name

    def files(self, bundle):
        result = {}
        for name in bundle["hashes"]:
            try:
                result[name] = self.read_file(self.root / bundle["directory"], name)
            except (OSError, Problem):
                continue
        return result

    def history(self):
        """Only expose operation identifiers after authorization and decryption."""
        from .organization import access

        with self.connect() as db:
            latest = db.execute("SELECT snapshot FROM log ORDER BY seq DESC LIMIT 1").fetchone()
            require(latest, "INVALID_REFERENCE")
            current = self.unpack(latest[0])
            actor = access(current)
            rows = []
            for row in db.execute("SELECT seq,rev,op,intent FROM log ORDER BY seq"):
                item = dict(row)
                if self.private_metadata:
                    item["op"], item["intent"] = self.unpack(item["intent"])
                rows.append(item)
            require(actor == access(current), "GRANT_CHANGED", status="denied")
            return rows

    def transact(self, req, operation):
        from .organization import access, enroll, operation_permission

        create = req["action"] == "project.create"
        intent = digest(req)
        with self.connect(create) as db:
            identity = db.execute("SELECT * FROM identity").fetchone()
            identify = digest if self.sealed and not self.private_metadata else lambda value: value
            operation_id = req["operation_id"]
            if identity:
                if self.private_metadata:
                    identity = self.unpack(identity["uid"])
                uid = identity["uid"]
                require(
                    identify(req["customer_id"]) == identity["customer"]
                    and identify(req["project_id"]) == identity["project"]
                    and req.get("project_uid", uid) == uid
                    and identify(req["purpose"]) == identity["purpose"],
                    "SCOPE_DENIED",
                    status="denied",
                )
                state = self.unpack(
                    db.execute("SELECT snapshot FROM log ORDER BY seq DESC LIMIT 1").fetchone()[0]
                )
                require(state["project_uid"] == uid, "SCOPE_DENIED", status="denied")
                permission = operation_permission(state, req)
                actor = access(state, permission)
                previous = db.execute(
                    "SELECT intent,receipt,snapshot FROM log WHERE op=?",
                    (digest([uid, operation_id]) if self.private_metadata else operation_id,),
                ).fetchone()
                if previous:
                    expected = self.unpack(previous["intent"]) if self.private_metadata else previous["intent"]
                    require(
                        expected == ([operation_id, intent] if self.private_metadata else intent),
                        "OPERATION_CONFLICT", status="conflict",
                    )
                    snapshot = self.unpack(previous["snapshot"])
                    self.check_replay(state, snapshot)
                    self.check_review_replay(state, snapshot, req)
                    receipt = self.unpack(previous["receipt"])
                    require(actor == access(state, permission), "GRANT_CHANGED", status="denied")
                    return receipt
                require(not create, "PROJECT_EXISTS", status="conflict")
            else:
                require(create, "STORE_UNAVAILABLE", status="failed")
                uid = str(uuid4())
                identity = {
                    "uid": uid,
                    "customer": identify(req["customer_id"]),
                    "project": identify(req["project_id"]),
                    "purpose": identify(req["purpose"]),
                }
                if self.private_metadata:
                    db.execute("INSERT INTO identity(uid) VALUES(?)", (self.pack(identity),))
                else:
                    db.execute("INSERT INTO identity VALUES(:uid,:customer,:project,:purpose)", identity)
                state = {
                    "project_uid": uid,
                    "customer_id": req["customer_id"],
                    "project_id": req["project_id"],
                    "purpose": req["purpose"],
                    "content_rev": 1,
                    "workflow_rev": 0,
                    "policy_ref": "POL-001@1",
                }
                permission = "edit"
                actor = enroll(state, req["initial_policy"])
            require(
                req.get("policy_ref", state["policy_ref"]) == state["policy_ref"],
                "SCOPE_DENIED",
                status="denied",
            )
            require(
                req.get("expected_content_rev", state["content_rev"]) == state["content_rev"],
                "STALE_REVISION",
                status="conflict",
            )
            if "workflow_id" in req:
                require(req["workflow_id"] == state.get("workflow_id"), "STALE_WORKFLOW", status="conflict")
            result, committed = operation(state, req)
            readonly = req["action"] in ("project.status", "project.open", "project.resume")
            if actor:
                require(actor == access(state, permission), "GRANT_CHANGED", status="denied")
            if not readonly:
                state["workflow_rev"] += 1
                if actor:
                    subject = actor["subject"]
                    if permission == "edit" and subject not in state["authors"]:
                        state["authors"].append(subject)
                    state["actors"].append(
                        {
                            "subject": subject,
                            "action": req["action"],
                            "permission": permission,
                            "operation": req["operation_id"],
                            "decision": "allowed",
                        }
                    )
            response = {
                "operation_id": req["operation_id"],
                "status": "ok",
                "committed": committed,
                "content_rev": state["content_rev"],
                "workflow_rev": state["workflow_rev"],
                "result": result,
                "issues": [],
            }
            if not readonly:
                db.execute(
                    "INSERT INTO log(rev,op,intent,snapshot,receipt) VALUES(?,?,?,?,?)",
                    (
                        state["content_rev"],
                        digest([uid, operation_id]) if self.private_metadata else operation_id,
                        self.pack([operation_id, intent]) if self.private_metadata else intent,
                        self.pack(state),
                        self.pack(response),
                    ),
                )
            return response
