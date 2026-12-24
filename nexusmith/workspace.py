"""One private workspace per project. SQLite is the commit point for every host."""

from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from uuid import uuid4

from .brief import Problem, digest, require


def read_local(directory, name, limit=32_000_000):
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}", name), "INVALID_REFERENCE")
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
    def __init__(self, root):
        self.root = Path(root).absolute()
        self.db = self.root / "history.sqlite"
        self.inbox = self.root / "inbox"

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
                db.execute("PRAGMA user_version=1")
                self.inbox.mkdir(mode=0o700, exist_ok=True)
            require(
                db.execute("PRAGMA user_version").fetchone()[0] == 1,
                "UNSUPPORTED_VERSION",
                status="unsupported",
            )
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def read(self, rev=None):
        with self.connect() as db:
            if rev is None:
                row = db.execute("SELECT snapshot FROM log ORDER BY seq DESC LIMIT 1").fetchone()
            else:
                row = db.execute(
                    "SELECT snapshot FROM log WHERE rev=? ORDER BY seq DESC LIMIT 1", (rev,)
                ).fetchone()
            require(row, "INVALID_REFERENCE")
            return json.loads(row[0])

    def write_files(self, files, version):
        # New directories only. Interruption can leave an unreferenced draft but
        # never modifies the previous generation or advances its receipt.
        name = f"draft-{version:04d}-{uuid4().hex[:12]}"
        path = self.root / name
        path.mkdir(mode=0o700)
        for filename, data in files.items():
            require(Path(filename).name == filename and filename not in ("", ".", ".."))
            with (path / filename).open("xb") as file:
                file.write(data)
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
                result[name] = read_local(self.root / bundle["directory"], name)
            except (OSError, Problem):
                continue
        return result

    def transact(self, req, operation):
        create = req["action"] == "project.create"
        intent = digest(req)
        with self.connect(create) as db:
            identity = db.execute("SELECT * FROM identity").fetchone()
            if identity:
                require(
                    req["customer_id"] == identity["customer"]
                    and req["project_id"] == identity["project"]
                    and req.get("project_uid", identity["uid"]) == identity["uid"]
                    and req["purpose"] == identity["purpose"],
                    "SCOPE_DENIED",
                    status="denied",
                )
                previous = db.execute(
                    "SELECT intent,receipt FROM log WHERE op=?", (req["operation_id"],)
                ).fetchone()
                if previous:
                    require(previous["intent"] == intent, "OPERATION_CONFLICT", status="conflict")
                    return json.loads(previous["receipt"])
                require(not create, "PROJECT_EXISTS", status="conflict")
                state = json.loads(
                    db.execute("SELECT snapshot FROM log ORDER BY seq DESC LIMIT 1").fetchone()[0]
                )
            else:
                require(create, "STORE_UNAVAILABLE", status="failed")
                uid = str(uuid4())
                db.execute(
                    "INSERT INTO identity VALUES(?,?,?,?)",
                    (uid, req["customer_id"], req["project_id"], req["purpose"]),
                )
                state = {
                    "project_uid": uid,
                    "customer_id": req["customer_id"],
                    "project_id": req["project_id"],
                    "purpose": req["purpose"],
                    "content_rev": 1,
                    "workflow_rev": 0,
                    "policy_ref": "POL-001@1",
                }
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
            if not readonly:
                state["workflow_rev"] += 1
            response = dict(
                operation_id=req["operation_id"],
                status="ok",
                committed=committed,
                content_rev=state["content_rev"],
                workflow_rev=state["workflow_rev"],
                result=result,
                issues=[],
            )
            if not readonly:
                db.execute(
                    "INSERT INTO log(rev,op,intent,snapshot,receipt) VALUES(?,?,?,?,?)",
                    (state["content_rev"], req["operation_id"], intent, dump(state), dump(response)),
                )
            return response
