"""Local retrieval only. The helper sees only the current query and selected notes."""
import asyncio
import json
import subprocess
from assistant.contracts.ports import Failure


class LocalVectors:
    def __init__(self, root):
        self.root = root
        self.lock = asyncio.Lock()

    async def rank(self, query, texts):
        if self.lock.locked():
            raise Failure("busy")
        if not texts:
            return []
        async with self.lock:
            try:
                p = await asyncio.to_thread(
                    subprocess.run,
                    [
                        str(self.root / "runtime/vectors/Scripts/python.exe"),
                        "-I",
                        "-B",
                        "scripts/embed.py",
                    ],
                    cwd=self.root,
                    input=json.dumps([query, *texts]).encode(),
                    capture_output=True,
                    check=True,
                    timeout=65,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                scores = json.loads(p.stdout)
                if (
                    not isinstance(scores, list)
                    or len(scores) != len(texts)
                    or not all(isinstance(x, (float, int)) and -1.01 <= x <= 1.01 for x in scores)
                ):
                    raise ValueError
                return scores
            except (ValueError, OSError, subprocess.SubprocessError):
                raise Failure("vectors") from None
