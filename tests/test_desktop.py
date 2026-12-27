"""HTTP contracts and workflow tests. All storage, sources and model responses are synthetic."""
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from aiohttp.test_utils import TestClient, TestServer, unused_port
from assistant.bootstrap import build
from assistant.contracts.ports import Failure
from assistant.application.registry import Registry, Action
from assistant.domains.career.matching import compare


class FakeModel:
    default = "one"

    def __init__(self):
        self.calls = []
        self.waiting = asyncio.Queue()
        self.resume = asyncio.Event()
        self.closed = False

    def available(self):
        return ["one", "two"]

    async def complete(self, text, history, model, instruction):
        self.calls.append((text, history, model, instruction))
        if text == "blocked":
            await self.waiting.put(text)
            await self.resume.wait()
        if text == "private-error":
            raise RuntimeError("do not return provider payload")
        if text == "quota":
            raise Failure("429")
        return f"seen={len(history)} {text}"

    def close(self):
        self.closed = True


class FakeReader:
    async def listing(self, cursor, search):
        return {"rows": [dict(id="chosen", title="示例")], "next": None}

    async def preview(self, thread):
        if thread == "large":
            raise OverflowError()
        return [("user", "示例"), ("assistant", "回答")] if thread == "chosen" else []


class Desktop(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        await self.start()

    async def start(self):
        self.model = FakeModel()
        port = unused_port()
        host = f"127.0.0.1:{port}"
        self.headers = {"Origin": "http://" + host}
        app = build(self.folder, model=self.model, source=FakeReader(), host=host)
        self.client = TestClient(TestServer(app, port=port))
        await self.client.start_server()

    async def asyncTearDown(self):
        self.model.resume.set()
        await self.client.close()
        self.assertTrue(self.model.closed)

    async def call(self, path, body=None, status=200):
        async with self.client.request(
            "GET" if body is None else "POST", path, json=body, headers=self.headers
        ) as r:
            self.assertEqual(r.status, status, (path, r.status))
            if status == 404 and r.content_type != "application/json":
                return None
            self.assertEqual(r.headers.get("Cache-Control"), "no-store")
            return await r.json()

    async def test_loopback_and_permissions(self):
        self.assertEqual(
            await self.call("/health"), {"service": "personal-assistant-p0", "desktop": True}
        )
        self.assertEqual((await self.call("/state"))["url"], "")
        for path in ["/assistant.apk", "/qr.png"]:
            await self.call(path, status=404)
        for path in ["/code", "/connect", "/disconnect"]:
            await self.call(path, {}, 404)
        for headers in [
            {},
            {"Origin": "https://other.invalid"},
            {**self.headers, "Host": "other.invalid"},
            {**self.headers, "Sec-Fetch-Site": "cross-site"},
        ]:
            async with self.client.post("/send", json={"text": "skip"}, headers=headers) as r:
                self.assertEqual(r.status, 403)
        self.assertFalse(self.model.calls)
        await self.call("/v1/invoke", {"action": "terminal", "input": {}}, 404)
        await self.call("/send", {"text": "x", "permission": "admin"}, 400)

    async def test_contract_context_and_page(self):
        tid = (await self.call("/send", {"text": "开始"}))["id"]
        for i in range(13):
            await self.call("/send", {"id": tid, "text": str(i), "model": "two"})
        old = await self.call(f"/history?id={tid}")
        self.assertEqual(len(old), 28)
        self.assertEqual(self.model.calls[-1][1], old[-26:-2])
        self.assertEqual(self.model.calls[-1][2], "two")
        self.assertIn("个人助手", self.model.calls[0][3])
        page = await self.call(f"/v1/history?id={tid}&limit=4")
        prior = await self.call(f"/v1/history?id={tid}&before={page['next_before']}")
        self.assertEqual(
            [m["content"] for m in prior["messages"] + page["messages"]],
            [m["content"] for m in old],
        )
        self.assertIsNone(prior["next_before"])
        await self.call(f"/v1/history?id={tid}&limit=501", status=400)
        await self.call("/send", {"text": "x", "id": 2**64}, 400)
        await self.call("/send", {"text": "x", "id": True}, 400)
        await self.call("/send", {"text": "x", "id": 2000}, 404)
        await self.call("/send", {"text": "x", "model": "bogus"}, 400)

    async def test_provider_errors_are_atomic(self):
        self.assertEqual(await self.call("/send", {"text": "quota"}, 502), {"error": "429"})
        self.assertEqual(
            await self.call("/send", {"text": "private-error"}, 502), {"error": "unknown"}
        )
        self.assertEqual((await self.call("/state"))["threads"], [])

    async def test_idempotent_across_restarts(self):
        body = {"text": "一次", "client_request_id": "test_request_01"}
        result = await self.call("/send", body)
        await self.client.close()
        await self.start()
        self.assertEqual(
            result, await self.call("/v1/invoke", {"action": "chat.send", "input": body})
        )
        await self.call("/send", {**body, "text": "不同"}, 409)
        self.assertFalse(self.model.calls)
        self.assertEqual(len(await self.call("/history?id=1")), 2)

    async def test_concurrent_admission(self):
        for text in ["A", "B", "C"]:
            await self.call("/send", {"text": text})

        async def hold(n):
            task = asyncio.create_task(self.call("/send", {"id": n, "text": "blocked"}))
            await asyncio.wait_for(self.model.waiting.get(), 3)
            return task

        a = await hold(1)
        await self.call("/send", {"id": 1, "text": "同话题重复"}, 409)
        await self.call("/send", {"id": 2, "text": "另一话题"})
        b = await hold(2)
        await self.call("/send", {"id": 3, "text": "排队上限"}, 409)
        self.assertCountEqual((await self.call("/state"))["busyThreads"], [1, 2])
        self.assertEqual(len(await self.call("/history?id=1")), 2)
        self.model.resume.set()
        await asyncio.gather(a, b)
        self.assertFalse((await self.call("/state"))["busy"])

    async def test_codex_confirmation_and_export(self):
        await self.call("/codex/list", {})
        await self.call("/codex/preview", {"id": "none"}, 422)
        await self.call("/codex/preview", {"id": "large"}, 413)
        preview = await self.call("/codex/preview", {"id": "chosen"})
        self.assertEqual((await self.call("/state"))["threads"], [])
        await self.call("/codex/share", {"ticket": "wrong"}, 410)
        grant = {"ticket": preview["ticket"]}
        data = await self.call("/codex/share", grant)
        await self.call("/codex/share", grant, 410)
        await self.call("/send", {**data, "text": "继续"})
        export = Path((await self.call("/codex/export", data))["path"])
        self.assertEqual(export.parent, self.folder / "exports")
        self.assertIn("seen=2 继续", export.read_text(encoding="utf8"))

    async def test_github_skill_and_local_boundary(self):
        caps = await self.call("/v1/capabilities")
        self.assertIn("github.sync", [a["name"] for a in caps["actions"]])
        for body in (
            {"operation": "push"},
            {"operation": "init"},
            {"operation": "prepare"},
            {"operation": "check", "path": "secret"},
            {"operation": "verify", "repo": "example/test"},
        ):
            await self.call("/v1/invoke", {"action": "github.sync", "input": body}, 400)
        self.assertFalse(self.model.calls)
        await self.call("/send", {"text": "/github 咨询 如何审查 PR"})
        self.assertIn("PR lifecycle", self.model.calls[-1][-1])
        await self.call("/send", {"text": "普通消息"})
        self.assertNotIn("PR lifecycle", self.model.calls[-1][-1])

    async def test_career_extension(self):
        caps = await self.call("/v1/capabilities")
        self.assertIn("career.compare", [a["name"] for a in caps["actions"]])
        sample = {
            "resume": {
                "version": "r1",
                "facts": {"技能": {"value": "Python", "evidence": "使用 Python"}},
            },
            "job": {
                "version": "j2",
                "facts": {
                    "技能": {"value": "Python", "evidence": "需 Python"},
                    "出勤": {"value": "4", "evidence": "每周 4 天"},
                },
            },
        }
        result = await self.call("/v1/invoke", {"action": "career.compare", "input": sample})
        self.assertEqual([r["status"] for r in result["items"]], ["符合", "待确认"])
        self.assertEqual(result["job_version"], "j2")
        self.assertFalse(self.model.calls)
        self.assertEqual((await self.call("/state"))["threads"], [])
        registry = Registry()
        action = Action("career.compare", "career.compare", compare, ("resume", "job"), ("items",))
        registry.add(action)
        with self.assertRaises(ValueError):
            registry.add(action)
        with self.assertRaisesRegex(Failure, "forbidden"):
            await registry.invoke(action.name, sample, frozenset())
