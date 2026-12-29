"""Run Hermes memory edits under its file lock, persisting only DPAPI records."""
from tools.memory_tool_store import MemoryStore
from assistant.adapters.storage.career_tools import Records
from assistant.contracts.ports import Failure


class PrivateMemory(Records):
    def change(self, rows, body, data):
        edit = _Edit(self, body, data)
        old = next((r for r in rows if r["id"] == body.get("id")), None)
        if body.get("id") is not None and (not old or old["revision"] != body.get("revision")):
            raise Failure("conflict")
        target = "user" if (data or old or {}).get("kind") == "方向" else "memory"
        if data is None:
            if not old:
                raise Failure("missing")
            result = edit.remove(target, old["text"], matched_entry=old["text"])
        elif old:
            result = edit.replace(target, old["text"], data["text"], matched_entry=old["text"])
        else:
            result = edit.add(target, data["text"])
        if not result.get("success"):
            raise Failure("invalid")
        if result.get("unchanged"):
            raise Failure("duplicate")


class _Edit(MemoryStore):
    """Expose exactly the addressed entry to a mutation, including for duplicate legacy text."""

    def __init__(self, records, body, data):
        super().__init__(memory_char_limit=64000, user_char_limit=64000)
        self.records, self.body, self.data = records, body, data

    def _path_for(self, target):
        return self.records.path

    def _read_raw_checked(self, path):
        self.rows = self.records.read()
        uid = self.body.get("id")
        if uid is not None:
            row = next((r for r in self.rows if r["id"] == uid), None)
            if not row or self.body.get("revision") != row["revision"]:
                raise Failure("conflict")
            return row["text"], True
        # A new entry sees only its category for native deduplication.
        from tools.memory_tool_store import ENTRY_DELIMITER

        return (
            ENTRY_DELIMITER.join(
                r["text"]
                for r in self.rows
                if r["kind"] == self.data["kind"]
                and r.get("category", "通用") == self.data["category"]
            ),
            True,
        )

    def _parse_entries(self, raw):
        if self.body.get("id") is not None:
            return [raw]
        return super()._parse_entries(raw)

    def _write_file(self, path, entries, before_replace=None):
        if before_replace or bool(entries) != (self.data is not None):
            raise Failure("conflict")
        data = dict(self.data, text=entries[-1]) if self.data else None
        Records.change(self.records, self.rows, self.body, data)

    def _drift_backup(self, *args):
        # Never fall through to Hermes' unencrypted Markdown repair path.
        raise Failure("vault")
