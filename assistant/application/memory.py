"""Explicit personal notes, with a single opt-in structured preference."""
from assistant.application.agent import TOPIC_NAMES
from assistant.contracts.ports import Failure, string


class Memory:
    def __init__(self, store):
        self.store = store

    def topic(self):
        return next((r["text"] for r in self.store.read() if r["kind"] == "方向"), TOPIC_NAMES[0])

    async def invoke(self, b):
        op = b.get("op")
        rows = self.store.read()
        if op == "list":
            return dict(result=dict(rows=rows, topics=TOPIC_NAMES))
        if b.get("confirmed") is not True:
            raise Failure("forbidden")
        if op == "save":
            kind = b.get("kind")
            text = string(b.get("text"), 600)
            if kind not in ("方向", "笔记") or (kind == "方向" and text not in TOPIC_NAMES):
                raise Failure("invalid")
            if kind == "方向" and any(r["kind"] == kind and r["id"] != b.get("id") for r in rows):
                raise Failure("duplicate")
            if not b.get("id") and len(rows) >= 100:
                raise Failure("large")
            self.store.change(rows, b, dict(kind=kind, text=text))
        elif op == "remove":
            self.store.change(rows, b, None)
        else:
            raise Failure("invalid")
        return dict(result=dict(rows=rows, topics=TOPIC_NAMES))
