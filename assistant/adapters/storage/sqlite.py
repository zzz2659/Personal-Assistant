"""SQLite stays on the event-loop thread. No await or inference inside transactions."""
from pathlib import Path
import sqlite3
import time
from assistant.contracts.ports import Failure, Message, Thread


class SQLiteStore:
    def __init__(self, folder: Path):
        self.db = sqlite3.connect(folder / "chats.sqlite3")
        try:
            self.db.executescript(
                """
            BEGIN IMMEDIATE;
            CREATE TABLE IF NOT EXISTS threads(id INTEGER PRIMARY KEY, title TEXT, updated INTEGER);
            CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, thread INTEGER, role TEXT, content TEXT);
            CREATE INDEX IF NOT EXISTS by_thread ON messages(thread,id);
            CREATE INDEX IF NOT EXISTS recent_threads ON threads(updated DESC,id DESC);
            CREATE TABLE IF NOT EXISTS turn_receipts(
              question INTEGER PRIMARY KEY, request_id TEXT UNIQUE, origin INTEGER NOT NULL, model TEXT NOT NULL
            );
            COMMIT;
            """
            )
        except Exception:
            self.db.close()
            raise

    def threads(self):
        return [
            Thread(id=k, title=v)
            for k, v in self.db.execute(
                "SELECT id,title FROM threads ORDER BY updated DESC,id DESC"
            )
        ]

    def exists(self, thread):
        return bool(self.db.execute("SELECT 1 FROM threads WHERE id=?", (thread,)).fetchone())

    def revision(self):
        return self.db.execute("SELECT COALESCE(MAX(id),0) FROM messages").fetchone()[0]

    def _recent(self, thread, limit, before):
        return self.db.execute(
            """SELECT m.id,m.role,m.content,r.model FROM messages m
            LEFT JOIN turn_receipts r ON r.question=m.id-1 AND m.role='assistant'
            WHERE m.thread=? AND m.id<? ORDER BY m.id DESC LIMIT ?""",
            (thread, before or 2**63 - 1, limit),
        ).fetchall()

    def messages(self, thread, limit=None, before=None):
        rows = self._recent(thread, limit or -1, before)
        return [Message(role=k, content=v) for _, k, v, _ in reversed(rows)]

    def page(self, thread, limit, before):
        rows = self._recent(thread, limit + 1, before)
        return {
            "messages": [
                dict(id=i, role=k, content=v, model=m) for i, k, v, m in reversed(rows[:limit])
            ],
            "next_before": rows[limit - 1][0] if len(rows) > limit else None,
        }

    def replay(self, request_id, thread, text, model):
        saved = self.db.execute(
            """SELECT m.thread,r.origin,m.content,r.model FROM turn_receipts r
            JOIN messages m ON m.id=r.question WHERE request_id=?""",
            (request_id,),
        ).fetchone()
        if saved and saved[1:] != (thread, text, model):
            raise Failure("conflict")
        return saved[0] if saved else None

    def _create(self, title, stamp):
        return self.db.execute(
            "INSERT INTO threads(title,updated) VALUES(?,?)", (title, stamp)
        ).lastrowid

    def append_turn(self, thread, text, reply, model, request_id):
        stamp = time.time_ns()
        with self.db:
            actual = thread or self._create(text[:28], stamp)
            if thread:
                self.db.execute("UPDATE threads SET updated=? WHERE id=?", (stamp, thread))
            sql = "INSERT INTO messages(thread,role,content) VALUES(?,?,?)"
            question = self.db.execute(sql, (actual, "user", text)).lastrowid
            self.db.execute(sql, (actual, "assistant", reply))
            self.db.execute(
                "INSERT INTO turn_receipts(question,request_id,origin,model) VALUES(?,?,?,?)",
                (question, request_id, thread, model),
            )
        return actual

    def import_thread(self, title, rows):
        with self.db:
            thread = self._create(title, time.time_ns())
            self.db.executemany(
                "INSERT INTO messages(thread,role,content) VALUES(?,?,?)",
                ((thread, k, v) for k, v in rows),
            )
        return thread

    def close(self):
        self.db.close()
