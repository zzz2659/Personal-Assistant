"""Desktop-only reader. No turn creation, no transcript writes to Codex."""
import asyncio
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from contextlib import asynccontextmanager


@asynccontextmanager
async def reader():
    exe = os.environ.get("PA_CODEX_EXE") or shutil.which("codex.exe")
    if not exe or not Path(exe).is_absolute():
        raise FileNotFoundError()
    async with asyncio.timeout(65):
        proc = await asyncio.create_subprocess_exec(
            exe,
            "app-server",
            "--listen",
            "stdio://",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=64 * 1024 * 1024,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        sequence = 0

        async def request(method, params):
            nonlocal sequence
            sequence += 1
            msg = dict(method=method, params=params)
            if method != "initialized":
                msg["id"] = sequence
            proc.stdin.write(json.dumps(msg).encode() + b"\n")
            await proc.stdin.drain()
            if "id" not in msg:
                return
            while line := await proc.stdout.readline():
                event = json.loads(line)
                if event.get("id") == sequence and "method" not in event:
                    if "error" in event:
                        raise RuntimeError("codex_read")
                    return event["result"]
            raise EOFError()

        try:
            await request(
                "initialize", {"clientInfo": {"name": "personal_assistant", "version": "1.1.0"}}
            )
            await request("initialized", {})
            yield request
        finally:
            proc.stdin.close()
            if proc.returncode is None:
                try:
                    await asyncio.wait_for(proc.communicate(), 1.5)
                except (TimeoutError, OSError):
                    if proc.returncode is None:
                        proc.kill()
                    await proc.communicate()


async def listing(cursor=None, search=""):
    params = {"limit": 40, "sortKey": "updated_at", "archived": False, "useStateDbOnly": True}
    if cursor:
        params["cursor"] = cursor
    if search:
        params["searchTerm"] = search
    async with reader() as call:
        page = await call("thread/list", params)
    return {
        "rows": [
            {
                "id": t["id"],
                "title": redact(t.get("name") or t.get("preview") or "未命名对话")[:80],
                "updated": t.get("updatedAt"),
            }
            for t in page["data"]
        ],
        "next": page.get("nextCursor"),
    }


def redact(text):
    return re.sub(r"sk-[a-zA-Z0-9_-]{16,}", "[API 密钥已隐藏]", text)


def visible(item):
    if item.get("type") == "userMessage":
        text = "\n".join(x["text"] for x in item.get("content", []) if x.get("type") == "text")
        if text.strip():
            return ("user", redact(text))
    if item.get("type") == "agentMessage" and item.get("phase") in (
        None,
        "final_answer",
        "finalAnswer",
    ):
        text = item.get("text", "")
        if text.strip():
            return ("assistant", redact(text))


async def preview(thread):
    rows = []
    total = 0
    async with reader() as call:
        params = {"threadId": thread, "sortDirection": "asc", "limit": 8, "itemsView": "full"}
        while True:
            page = await call("thread/turns/list", params)
            for item in (item for turn in page["data"] for item in turn["items"]):
                row = visible(item)
                if row:
                    total += len(row[1].encode())
                    if total > 4_000_000:
                        raise OverflowError()
                    rows.append(row)
            if not page.get("nextCursor"):
                return rows
            params["cursor"] = page["nextCursor"]
