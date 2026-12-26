"""Run the real desktop routes against a disposable, loopback-only model server."""
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer, unused_port

from assistant.bootstrap import build, ROOT
from assistant.adapters.compatible import endpoint
from assistant.adapters.compatible.registry import Providers
from assistant.adapters.models import ModelRouter
from assistant.contracts.ports import Failure
from tests.test_desktop import FakeModel


class Compatible(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        repo = str(ROOT / "hermes-agent")
        sys.path.insert(0, repo)
        self.addCleanup(sys.path.remove, repo)
        self.calls = []

        async def fake(r):
            body = await r.json() if r.method == "POST" else None
            self.calls.append((r.path, r.headers.get("Authorization"), body))
            if r.path.startswith("/redirect"):
                raise web.HTTPFound("/v1/models")
            if r.path.startswith("/denied"):
                return web.Response(text="do not forward upstream body", status=401)
            if r.path == "/v1/models":
                return web.json_response(
                    {"data": [{"id": "org/demo:7b"}, {"id": "org/demo:7b"}, {"id": "<invalid>"}]}
                )
            if r.path == "/v1/chat/completions":
                return web.json_response({"choices": [{"message": {"content": "收到"}}]})
            raise web.HTTPNotFound()

        mock = web.Application()
        mock.router.add_route("*", "/{path:.*}", fake)
        self.server = TestServer(mock)
        await self.server.start_server()
        self.addAsyncCleanup(self.server.close)
        self.url = str(self.server.make_url("/")).rstrip("/")
        self.providers = Providers(self.folder)
        self.builtin = FakeModel()
        router = ModelRouter(self.builtin, self.builtin, self.providers)
        port = unused_port()
        host = f"127.0.0.1:{port}"
        self.headers = {"Origin": "http://" + host}
        app = build(self.folder, model=router, providers=self.providers, host=host)
        self.client = TestClient(TestServer(app, port=port))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def api(self, path, body=None, status=200):
        async with self.client.request(
            "GET" if body is None else "POST", path, headers=self.headers, json=body
        ) as r:
            self.assertEqual(r.status, status, (path, await r.text()))
            self.assertNotIn("dummy-credential", await r.text())
            return await r.json()

    async def test_presets_through_hermes_and_manual_fallback(self):
        for name, url in self.providers.presets.items():
            key = "" if url.startswith("http://127.") else "dummy-credential"
            result = await self.api(
                "/v1/providers/save",
                dict(base_url=url, name=name, models=["sample/模型:7b", "demo"], key=key),
            )
            self.assertEqual(result["base_url"], url)
            self.assertEqual(result["models"], ["sample/模型:7b", "demo"])
        self.assertFalse(self.calls)
        root = self.url + "/unlisted"
        await self.api("/v1/providers/discover", {"base_url": root}, 502)
        await self.api("/v1/providers/save", dict(base_url=root, name="手动", models=["demo"]))
        await self.api("/v1/providers/save", dict(base_url=root, name="手动", models=["demo"]), 400)
        await self.api("/v1/providers/save", dict(base_url=root, name="错误", models=[]), 400)
        await self.api("/send", dict(text="测试", model=self.providers.available()[-1]), 502)
        self.assertFalse(self.builtin.calls)
        self.assertFalse((await self.api("/state"))["threads"])

    async def test_listing_chat_history_and_removal(self):
        self.assertIn("Ollama · 本机", (await self.api("/v1/providers"))["presets"])
        data = {"base_url": self.url + "/v1/chat/completions"}
        ids = (await self.api("/v1/providers/discover", data))["models"]
        self.assertEqual(ids, ["org/demo:7b"])
        self.assertEqual(self.calls, [("/v1/models", None, None)])
        p = await self.api("/v1/providers/save", dict(data, name="本机测试", models=ids))
        self.assertEqual(p["base_url"], self.url + "/v1")
        self.assertFalse(p["has_key"])
        route = "custom:" + p["id"] + ":" + ids[0]
        self.assertIn(route, (await self.api("/state"))["models"])
        result = await self.api("/send", {"text": "第一条", "model": route})
        await self.api("/send", dict(result, text="第二条", model=route))
        path, auth, payload = self.calls[-1]
        self.assertEqual((path, auth, payload["model"]), ("/v1/chat/completions", None, ids[0]))
        self.assertEqual([m["content"] for m in payload["messages"][1:]], ["第一条", "收到", "第二条"])
        await self.api("/v1/providers/remove", {"id": p["id"]})
        self.assertFalse(Providers(self.folder).available())
        await self.api("/send", {"text": "不应发出", "model": route}, 400)
        page = await self.api("/v1/history?id=" + str(result["id"]))
        self.assertEqual(page["messages"][-1]["model"], route)
        self.assertEqual(len(self.calls), 3)
        self.assertFalse(self.builtin.calls)

    async def test_encrypted_reload_edit_distinct_names_and_no_relocation(self):
        data = dict(base_url=self.url, name="手动配置", models=["org/test:v1"], key="dummy-credential")
        first = await self.api("/v1/providers/save", data)
        second = await self.api("/v1/providers/save", dict(data, name="另一个", key=""))
        self.assertNotEqual(first["id"], second["id"])
        self.assertFalse(self.calls)
        loaded = Providers(self.folder)
        self.assertNotIn(data["key"].encode(), loaded.path.read_bytes())
        self.assertEqual(loaded.catalog(), [first, second])
        self.assertEqual(len(set(loaded.available())), 2)
        await loaded.discover({"id": first["id"]})
        self.assertEqual(self.calls[-1][1], "Bearer " + data["key"])
        for op in ["save", "discover"]:
            res = await self.api(
                "/v1/providers/" + op, dict(id=first["id"], base_url=self.url + "/other"), 400
            )
            self.assertEqual(res["error"], "provider_changed")
        self.assertEqual(len(self.calls), 1)
        edit = dict(id=first["id"], models=["demo"], name="已改名")
        await self.api("/v1/providers/save", edit)
        await self.api("/v1/providers/discover", {"id": first["id"]})
        self.assertEqual(self.calls[-1][1], "Bearer " + data["key"])
        await self.api("/v1/providers/save", dict(edit, key="dummy-credential-2"))
        await Providers(self.folder).discover({"id": first["id"]})
        self.assertEqual(self.calls[-1][1], "Bearer dummy-credential-2")
        loaded.path.write_bytes(b"corrupt")
        locked = Providers(self.folder)
        self.assertTrue(locked.locked)
        with self.assertRaisesRegex(Failure, "provider_storage"):
            locked.save(data)
        self.assertEqual(loaded.path.read_bytes(), b"corrupt")

    async def test_boundary_and_redirects(self):
        path = "/v1/providers/discover"
        async with self.client.post(
            path, json={"base_url": self.url}, headers={"Origin": "https://other.invalid"}
        ) as r:
            self.assertEqual(r.status, 403)
        for value in (
            "http://example.org",
            "https://user:pass@example.org",
            "https://192.168.0.2",
            "https://127.0.0.2",
            "https://[::ffff:127.0.0.1]",
            "https://example.org?key=abc",
            "http://127.0.0.1:9144",
            "file:///temp",
            "https://example.org/../api",
        ):
            res = await self.api(path, dict(base_url=value), 400)
            self.assertEqual(res["error"], "provider_url")
        self.assertEqual(
            (await self.api(path, {"base_url": "https://api.example.com"}, 400))["error"],
            "provider_key",
        )
        self.assertFalse(self.calls)
        for route, error, status in (
            ("redirect", "provider_redirect", 502),
            ("denied", "provider_key", 400),
        ):
            res = await self.api(path, {"base_url": self.url + "/" + route}, status)
            self.assertEqual(res, {"error": error})
        self.assertEqual(len(self.calls), 2)
        with patch(
            "aiohttp.resolver.ThreadedResolver.resolve",
            new=AsyncMock(return_value=[{"host": "10.0.0.1"}]),
        ):
            with self.assertRaisesRegex(Failure, "provider_url"):
                await endpoint.PublicResolver().resolve("api.example.com", 443, socket.AF_INET)
