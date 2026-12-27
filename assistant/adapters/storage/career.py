"""Private career database, independent of the chat schema."""
from contextlib import contextmanager, closing
import sqlite3
import json
from assistant.contracts.ports import Failure


class CareerStore:
    def __init__(self, folder):
        self.path = folder / "career.sqlite3"
        with self.db() as db:
            db.executescript(
                """
            CREATE TABLE IF NOT EXISTS materials(
                id INTEGER PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL, text TEXT NOT NULL,
                created TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(kind,name,text));
            CREATE TABLE IF NOT EXISTS sessions(
                id INTEGER PRIMARY KEY, resume INTEGER NOT NULL REFERENCES materials(id),
                job INTEGER NOT NULL REFERENCES materials(id), rev INTEGER NOT NULL DEFAULT 1,
                phase TEXT NOT NULL, data TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP,
                updated TEXT DEFAULT CURRENT_TIMESTAMP);
            """
            )

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            yield db

    def library(self):
        with self.db() as db:
            materials = [
                dict(row) for row in db.execute("SELECT * FROM materials ORDER BY id DESC")
            ]
            sessions = [
                dict(row)
                for row in db.execute(
                    """
                SELECT s.id,s.job,s.resume,s.phase,s.updated,json_extract(s.data,'$.job_id') AS job_id,j.name AS title,r.name AS label
                FROM sessions s JOIN materials j ON j.id=s.job JOIN materials r ON r.id=s.resume
                ORDER BY s.updated DESC,s.id DESC"""
                )
            ]
        return dict(materials=materials, sessions=sessions)

    def create(self, resume, job, data):
        with self.db() as db:
            ids = []
            for kind, item in (("resume", resume), ("job", job)):
                fields = (kind, item["name"], item["text"])
                db.execute("INSERT OR IGNORE INTO materials(kind,name,text) VALUES(?,?,?)", fields)
                ids.append(
                    db.execute(
                        "SELECT id FROM materials WHERE kind=? AND name=? AND text=?", fields
                    ).fetchone()[0]
                )
            sid = db.execute(
                "INSERT INTO sessions(resume,job,phase,data) VALUES(?,?,?,?)",
                (*ids, data["phase"], json.dumps(data, ensure_ascii=False)),
            ).lastrowid
        return self.load(sid)

    def load(self, sid, rev=None):
        with self.db() as db:
            row = db.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
            if not row:
                raise Failure("missing")
            if rev is not None and row["rev"] != rev:
                raise Failure("conflict")
            versions = {
                k: dict(db.execute("SELECT * FROM materials WHERE id=?", (row[k],)).fetchone())
                for k in ("resume", "job")
            }
            return dict(
                id=sid,
                rev=row["rev"],
                created=row["created"],
                updated=row["updated"],
                data=json.loads(row["data"]),
                **versions
            )

    def update(self, item):
        data = item["data"]
        with self.db() as db:
            changed = db.execute(
                """UPDATE sessions SET phase=?, data=?, rev=rev+1,updated=CURRENT_TIMESTAMP
                                  WHERE id=? AND rev=?""",
                (data["phase"], json.dumps(data, ensure_ascii=False), item["id"], item["rev"]),
            )
            if changed.rowcount != 1:
                raise Failure("conflict")
        return self.load(item["id"])
