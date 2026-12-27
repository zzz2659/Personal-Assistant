"""Only invoke this project's fixed local planner. No shell or user-provided paths."""
import asyncio
import json
import re
import subprocess
import sys
from assistant.contracts.ports import Failure


class GitHubSync:
    def __init__(self, root):
        self.root = root
        self.lock = asyncio.Lock()

    def _run(self, op, ticket):
        script = self.root / "skills/github-safe-sync/scripts/sync.py"
        args = [sys.executable, "-I", "-B", "-X", "utf8", str(script), op]
        if ticket:
            args.extend(["--ticket", ticket])
        proc = subprocess.run(
            args,
            cwd=self.root,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=85,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        data = json.loads(proc.stdout)
        if proc.returncode and "error" not in data:
            raise ValueError()
        return data

    async def invoke(self, body):
        op = body.get("operation")
        ticket = body.get("ticket")
        if op not in ("check", "prepare", "verify"):
            raise Failure("invalid")
        if op == "prepare":
            if not isinstance(ticket, str) or not re.fullmatch("[a-f0-9]{64}", ticket):
                raise Failure("invalid")
        elif "ticket" in body:
            raise Failure("invalid")
        if self.lock.locked():
            return {"result": {"error": "busy"}}
        async with self.lock:
            try:
                result = await asyncio.to_thread(self._run, op, ticket)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                result = {"error": "local"}
            return {"result": result}
