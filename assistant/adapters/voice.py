"""Local TTS and offline STT, tied to a live interview turn."""
import asyncio
import base64
import subprocess
from assistant.contracts.ports import Failure, integer


class Voice:
    def __init__(self, root, career):
        self.root, self.career = root, career
        self.lock = asyncio.Lock()

    async def invoke(self, body):
        if not isinstance(body, dict) or set(body) - {"id", "rev", "index", "op", "pcm"}:
            raise Failure("invalid")
        item = self.career.load(body)
        data = item["data"]
        idx = integer(body.get("index"), 0, 3)
        if data["phase"] != "active" or idx != sum("answer" in t for t in data["turns"]):
            raise Failure("conflict")
        speak = body.get("op") == "speak"
        if speak:
            payload = data["turns"][idx]["text"].encode()
            command = [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                "scripts/voice-speak.ps1",
            ]
        elif body.get("op") == "listen":
            try:
                payload = base64.b64decode(body.get("pcm"), validate=True)
            except (ValueError, TypeError):
                raise Failure("invalid") from None
            if not 6400 <= len(payload) <= 16000 * 2 * 120 or len(payload) % 2:
                raise Failure("invalid")
            command = [
                str(self.root / "runtime/voice/Scripts/python.exe"),
                "-I",
                "-B",
                "scripts/voice-recognize.py",
            ]
        else:
            raise Failure("invalid")
        if self.lock.locked():
            raise Failure("busy")
        async with self.lock:
            try:
                raw = await asyncio.to_thread(
                    subprocess.run,
                    command,
                    cwd=self.root,
                    input=payload,
                    capture_output=True,
                    timeout=80,
                    check=True,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                self.career.load(body)
                if speak:
                    if not raw.stdout.startswith(b"RIFF"):
                        raise Failure("voice")
                    return dict(wav=base64.b64encode(raw.stdout).decode("ascii"))
                return dict(text=raw.stdout.decode("utf-8").strip())
            except (OSError, UnicodeError, subprocess.SubprocessError):
                raise Failure("voice") from None
