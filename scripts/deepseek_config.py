"""Validate before saving. No secrets in arguments, logs or console output."""
import asyncio
import getpass
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from assistant.adapters.deepseek.provider import DeepSeek
from assistant.contracts.ports import Failure


async def main():
    provider = DeepSeek(Path(os.environ["LOCALAPPDATA"]) / "Personal-Assistant")
    if "--test" in sys.argv:
        models = provider.available()
        if not models:
            raise Failure("ds_key")
        result = await provider.complete(
            "Reply OK", [], models[0], "Reply with only OK.", max_tokens=16
        )
        print("Chat response received:", bool(result), "model:", models[0])
        return
    if "--check" in sys.argv:
        models = await provider.configure()
    else:
        if not sys.stdin.isatty():
            raise Failure("interactive_console_required")
        key = getpass.getpass("DeepSeek API key (hidden): ").strip()
        models = await provider.configure(key)
    print("Verified model IDs:", ", ".join(models))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Failure as exc:
        print("Status:", exc.code)
        sys.exit(1)
