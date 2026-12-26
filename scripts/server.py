"""Stable entry point for the desktop service."""
import asyncio
import logging
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

if __name__ == "__main__":
    from assistant.api.lifecycle import serve
    from assistant.bootstrap import build, private_dir

    logging.disable(logging.CRITICAL)
    folder = private_dir()
    asyncio.run(serve(build(folder), folder))
