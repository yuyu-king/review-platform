"""Small transactional SQLite store; engine boundaries live in service contracts."""
from __future__ import annotations
import json
from contextlib import contextmanager
import sqlite3
import threading
from pathlib import Path
from .domain import DomainError, now

IMMUTABLE = {"dataset_versions", "evaluations", "annotation_revisions", "changes", "review_strategies", "project_knowledge"}

class Store:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "reviewlab.sqlite3"
        self.lock = threading.RLock()
        with self.connect() as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("""CREATE TABLE IF NOT EXISTS objects (
                kind TEXT NOT NULL, id TEXT NOT NULL, data TEXT NOT NULL,
                created_at TEXT NOT NULL, PRIMARY KEY (kind, id))""")
            con.execute("CREATE INDEX IF NOT EXISTS by_kind ON objects(kind, created_at)")

    @contextmanager
    def connect(self):
        con = sqlite3.connect(self.path, timeout=30)
        con.row_factory = sqlite3.Row
        try:
            with con:
                yield con
        finally:
            con.close()

    def get(self, kind, key):
        with self.connect() as con:
            row = con.execute("SELECT data FROM objects WHERE kind=? AND id=?", (kind, key)).fetchone()
        if row is None:
            raise DomainError(f"记录不存在：{kind}/{key}")
        return json.loads(row["data"])

    def list(self, kind):
        with self.connect() as con:
            rows = con.execute("SELECT data FROM objects WHERE kind=? ORDER BY created_at DESC, rowid DESC", (kind,)).fetchall()
        return [json.loads(row["data"]) for row in rows]

    def put(self, kind, obj):
        obj = dict(obj)
        obj.setdefault("created_at", now())
        with self.lock, self.connect() as con:
            if kind in IMMUTABLE:
                try:
                    con.execute("INSERT INTO objects VALUES(?,?,?,?)",
                                (kind, obj["id"], json.dumps(obj, ensure_ascii=False), obj["created_at"]))
                except sqlite3.IntegrityError:
                    raise DomainError("冻结版本和评分记录不可覆盖，请创建新版本")
            else:
                con.execute("""INSERT INTO objects VALUES(?,?,?,?)
                    ON CONFLICT(kind,id) DO UPDATE SET data=excluded.data""",
                    (kind, obj["id"], json.dumps(obj, ensure_ascii=False), obj["created_at"]))
        return obj

    def update(self, kind, key, changes):
        with self.lock:
            obj = self.get(kind, key)
            obj.update(changes)
            return self.put(kind, obj)

    def interrupt_orphans(self):
        for kind in ("runs", "experiments", "verifications"):
            for obj in self.list(kind):
                if obj.get("status") in ("queued", "running"):
                    self.update(kind, obj["id"], {"status": "interrupted", "finished_at": now(),
                                                "error": "服务重启中断了执行，可创建重试运行"})
