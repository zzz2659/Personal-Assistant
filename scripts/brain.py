"""No-inference smoke check for the isolated model worker."""
import asyncio
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


async def check():
    from assistant.bootstrap import ROOT, private_dir
    from assistant.adapters.hermes.runtime import HermesModel, login

    model = HermesModel(ROOT, private_dir(), 1)
    try:
        print("Model:", model.default, "Codex login:", bool(login()), flush=True)
        if "--check" in sys.argv:
            print("Hermes worker and catalog:", await model.probe())
    finally:
        model.close()


if __name__ == "__main__":
    asyncio.run(check())
