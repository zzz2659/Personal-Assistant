"""100 loopback requests against a temporary store of 100 threads / 10,000 messages."""
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from aiohttp.test_utils import TestClient, TestServer, unused_port
from assistant.adapters.storage.sqlite import SQLiteStore
from assistant.bootstrap import build
from tests.test_desktop import FakeModel


async def measure(folder):
    store = SQLiteStore(folder)
    for i in range(100):
        store.import_thread(
            f"Example {i}",
            [("user" if n % 2 == 0 else "assistant", "合成测试内容" * 20) for n in range(100)],
        )
    port = unused_port()
    app = build(folder, store=store, model=FakeModel(), host=f"127.0.0.1:{port}")
    async with TestClient(TestServer(app, port=port)) as client:
        for path in ["/state", "/v1/history?id=50"]:
            samples = []
            for i in range(105):
                start = perf_counter()
                async with client.get(path) as r:
                    assert r.status == 200
                    data = await r.json()
                if i >= 5:
                    samples.append(1000 * (perf_counter() - start))
            assert len(data.get("threads", data.get("messages"))) == (
                100 if path == "/state" else 50
            )
            print(path, "P95 ms", round(sorted(samples)[94], 2))


if __name__ == "__main__":
    with TemporaryDirectory() as d:
        asyncio.run(measure(Path(d)))
