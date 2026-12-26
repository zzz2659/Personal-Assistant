"""Snapshot or validate existing local records without printing personal data."""
import argparse
import os
from contextlib import closing
from pathlib import Path
import sqlite3
from datetime import datetime


def check(db):
    if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
        raise RuntimeError("SQLite verification failed")


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--verify", type=Path)
    folder = Path(os.environ["LOCALAPPDATA"]) / "Personal-Assistant"
    source = folder / "chats.sqlite3"
    backup_dir = folder / "backups"
    old = args.parse_args().verify
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
        check(db)
        if not old:
            backup_dir.mkdir(exist_ok=True)
            file = backup_dir / (
                "chats-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".sqlite3"
            )
            with closing(sqlite3.connect(file)) as snapshot:
                db.backup(snapshot)
                check(snapshot)
            print(file)
            return
        if old.resolve().parent != backup_dir.resolve():
            raise ValueError("Only local backups supported")
        db.execute("ATTACH DATABASE ? AS prior", (old.as_uri() + "?mode=ro",))
        for table in ("threads", "messages", "paired_devices"):
            if not db.execute(
                "SELECT 1 FROM prior.sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone():
                continue
            if db.execute(
                f"SELECT * FROM prior.{table} EXCEPT SELECT * FROM main.{table} LIMIT 1"
            ).fetchone():
                raise RuntimeError(f"changed existing rows: {table}")
        print("PASS integrity and pre-upgrade records")


if __name__ == "__main__":
    main()
