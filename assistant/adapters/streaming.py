"""Short-lived local decoder subprocess. No audio, transcript or paths in logs."""
import asyncio
import json
import subprocess
from assistant.contracts.ports import Failure, integer


class StreamingSpeech:
    def __init__(self, root, career):
        self.root, self.career = root, career
        self.lock = asyncio.Lock()
        self.idle = self.timer = None

    async def spawn(self):
        return await asyncio.create_subprocess_exec(
            str(self.root / "runtime/voice/Scripts/python.exe"),
            "-I",
            "-B",
            "scripts/stream-asr.py",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            cwd=self.root,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )

    async def warm(self, key):
        self.validate(key)
        if self.idle or self.lock.locked():
            return
        async with self.lock:
            try:
                self.idle = await self.spawn()
                self.timer = asyncio.get_running_loop().call_later(100, self.expire)
            except OSError:
                pass

    def expire(self):
        if self.idle:
            self.idle.stdin.close()
            self.idle = None

    async def close(self, app):
        if self.timer:
            self.timer.cancel()
        if self.idle:
            proc = self.idle
            self.expire()
            await proc.wait()

    def validate(self, key):
        if not isinstance(key, dict) or set(key) != {"id", "rev", "index"}:
            raise Failure("invalid")
        data = self.career.load(key)["data"]
        if data["phase"] != "active" or integer(key["index"], 0, 3) != sum(
            "answer" in t for t in data["turns"]
        ):
            raise Failure("conflict")

    async def run(self, key, read, send):
        self.validate(key)
        if self.lock.locked():
            raise Failure("busy")
        async with self.lock:
            if self.timer:
                self.timer.cancel()
            proc, self.idle = self.idle, None
            if not proc or proc.returncode is not None:
                proc = await self.spawn()
            try:
                previous = ""
                async with asyncio.timeout(135):
                    for i in range(600):
                        frame = await asyncio.wait_for(read(), 8)
                        if frame is None:
                            return
                        if len(frame) != 6400:
                            raise Failure("invalid")
                        if i % 10 == 0:
                            self.validate(key)
                        proc.stdin.write(frame)
                        await proc.stdin.drain()
                        text = json.loads(await asyncio.wait_for(proc.stdout.readline(), 10))
                        if text and text != previous:
                            self.validate(key)
                            await send(dict(partial=text[:4000]))
                            previous = text
            finally:
                if proc.returncode is None:
                    try:
                        proc.kill()
                    except ProcessLookupError:
                        pass
                await proc.wait()
