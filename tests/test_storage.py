import sqlite3
import tempfile
import unittest
from pathlib import Path
from assistant.adapters.storage.sqlite import SQLiteStore


class Migration(unittest.TestCase):
    def test_upgrade_and_legacy_reopen(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "chats.sqlite3"
            db = sqlite3.connect(path)
            db.executescript(
                """
             CREATE TABLE threads(id INTEGER PRIMARY KEY,title TEXT,updated INTEGER);
             CREATE TABLE messages(id INTEGER PRIMARY KEY,thread INTEGER,role TEXT,content TEXT);
             CREATE TABLE paired_devices(kind TEXT PRIMARY KEY, verifier BLOB NOT NULL, expires INTEGER NOT NULL);
             INSERT INTO threads VALUES(43,'旧记录',1);
             INSERT INTO messages VALUES(120,43,'user','旧消息');
             INSERT INTO paired_devices VALUES('apk',x'0001',2345678901);
            """
            )
            db.close()
            store = SQLiteStore(path.parent)
            self.assertEqual(store.messages(43)[0]["content"], "旧消息")
            store.append_turn(43, "新问题", "新回答", "one", "migration")
            with self.assertRaises(sqlite3.IntegrityError):
                store.append_turn(0, "bad", "duplicate", "one", "migration")
            self.assertEqual(len(store.threads()), 1)
            store.close()
            store = SQLiteStore(path.parent)
            store.close()
            db = sqlite3.connect(path)
            self.assertEqual(db.execute("SELECT id,title FROM threads").fetchall(), [(43, "旧记录")])
            self.assertEqual(
                db.execute("SELECT id FROM messages WHERE thread=43 ORDER BY id").fetchall(),
                [(120,), (121,), (122,)],
            )
            self.assertEqual(
                db.execute("SELECT * FROM paired_devices").fetchone(),
                ("apk", b"\x00\x01", 2345678901),
            )
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            db.close()
