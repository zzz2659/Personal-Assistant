"""Windows launcher lifecycle. No hotspot discovery or secondary listener."""
import asyncio
import os
from aiohttp import web


async def serve(app, folder):
    runner = web.AppRunner(app, access_log=None, shutdown_timeout=155)
    await runner.setup()
    pid = folder / "service.pid"
    stop = folder / "stop.request"
    started = False
    try:
        await web.TCPSite(runner, "127.0.0.1", 9144).start()
        pid.write_text(str(os.getpid()), encoding="ascii")
        started = True
        print("Personal Assistant desktop ready", flush=True)
        while not stop.exists():
            await asyncio.sleep(0.5)
        stop.unlink(missing_ok=True)
    finally:
        await runner.cleanup()
        if started:
            pid.unlink(missing_ok=True)
