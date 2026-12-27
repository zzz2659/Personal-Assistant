"""Explicit personal notes, with a single opt-in structured preference."""
from assistant.application.agent import TOPIC_NAMES
from assistant.contracts.ports import Failure, string


CATEGORIES = ("通用", "求职", "科研", "学习", "生活")


class Memory:
    def __init__(self, store, vectors=None):
        self.vectors = vectors
        self.store = store

    def topic(self):
        return next((r["text"] for r in self.store.read() if r["kind"] == "方向"), TOPIC_NAMES[0])

    async def invoke(self, b):
        op = b.get("op")
        rows = self.store.read()
        if op in ("list", "search"):
            group = b.get("category", "全部")
            if group not in ("全部", *CATEGORIES):
                raise Failure("invalid")
            for r in rows:
                r.setdefault("category", "求职" if r["kind"] == "方向" else "通用")
            rows = [r for r in rows if group == "全部" or r["category"] == group]
            if op == "search":
                q = string(b.get("query"), 180)
                scores = await self.vectors.rank(q, [r["text"] for r in rows])
                revisions = {r["revision"] for r in self.store.read()}
                rows = [
                    dict(r, score=round(score, 3))
                    for r, score in zip(rows, scores)
                    if r["revision"] in revisions
                ]
                rows.sort(
                    key=lambda r: (q.casefold() in r["text"].casefold(), r["score"]), reverse=True
                )
                rows = rows[:10]
            return dict(result=dict(rows=rows, topics=TOPIC_NAMES, categories=CATEGORIES))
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
            category = "求职" if kind == "方向" else b.get("category", "通用")
            if category not in CATEGORIES:
                raise Failure("invalid")
            self.store.change(rows, b, dict(kind=kind, text=text, category=category))
        elif op == "remove":
            self.store.change(rows, b, None)
        else:
            raise Failure("invalid")
        return await self.invoke({"op": "list"})
