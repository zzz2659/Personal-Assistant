"""Only an explicit preview ticket lets Codex text enter conversation storage."""
import asyncio
import secrets
import time
from assistant.contracts.ports import TranscriptSource, Documents, Failure, integer, string
from .conversations import Conversations


class Transfer:
    def __init__(self, chat: Conversations, reader: TranscriptSource, documents: Documents):
        self.chat = chat
        self.reader = reader
        self.documents = documents
        self.lock = asyncio.Lock()
        self.pending = None
        self.timer = None

    def clear(self):
        self.pending = None
        if self.timer:
            self.timer.cancel()
            self.timer = None

    async def _read(self, fn, *args):
        if self.lock.locked():
            raise Failure("busy")
        async with self.lock:
            try:
                return await fn(*args)
            except OverflowError:
                raise Failure("large") from None
            except Exception:
                raise Failure("reader") from None

    async def listing(self, body):
        cursor = body.get("cursor")
        search = body.get("search", "")
        if cursor is not None:
            cursor = string(cursor, 4096)
        if not isinstance(search, str):
            raise Failure("invalid")
        return await self._read(self.reader.listing, cursor, search[:100])

    async def preview(self, body):
        rows = await self._read(self.reader.preview, string(body.get("id"), 127))
        if not rows:
            raise Failure("empty")
        self.clear()
        ticket = secrets.token_urlsafe(24)
        self.pending = ticket, rows, time.monotonic() + 600
        self.timer = asyncio.get_running_loop().call_later(600, self.clear)
        return {"ticket": ticket, "rows": rows}

    async def share(self, body):
        if (
            not self.pending
            or self.pending[0] != body.get("ticket")
            or time.monotonic() >= self.pending[2]
        ):
            raise Failure("expired")
        rows = self.pending[1]
        title = "Codex · " + next((v.strip()[:28] for k, v in rows if k == "user"), "历史对话")
        self.chat.active = self.chat.store.import_thread(title, rows)
        self.clear()
        return {"id": self.chat.active}

    async def export(self, body):
        thread = integer(body.get("id"))
        rows = self.chat.store.messages(thread)
        if not rows:
            raise Failure("missing")
        path = await asyncio.to_thread(self.documents.export, thread, rows)
        return {"path": path}
