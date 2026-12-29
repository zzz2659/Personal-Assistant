"""Delegation, runtime discovery, privacy boundaries and concurrent task behavior."""
import asyncio
import time
import unittest
from unittest.mock import AsyncMock
from assistant.adapters.storage.career_tools import Records
from assistant.application.tasks import Scheduler
from assistant.adapters.documents.catalog import Catalog
from assistant.contracts.ports import Failure
from tests import test_desktop as desktop


class Intelligence(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = desktop.Desktop.asyncSetUp
    asyncTearDown = desktop.Desktop.asyncTearDown
    start = desktop.Desktop.start
    call = desktop.Desktop.call

    async def api(self, action, code=200, **payload):
        answer = await self.call(
            "/v1/invoke", {"action": "agent." + action, "input": payload}, code
        )
        return answer.get("result", answer)

    async def test_controlled_classifier(self):
        self.assertEqual((await self.api("plan", text="/助手 规划下一步"))["skill"], "classify")
        self.assertEqual((await self.api("plan", text="找后端实习", smart=True))["name"], "refresh")
        self.assertEqual((await self.api("plan", text="/科研 分析实验"))["domain"], "research")
        self.assertFalse(self.model.calls)
        await self.api("classify", 403, model="one", text="求职")
        mock = self.model.complete = AsyncMock()
        for reply, skill in [
            ('{"intent":"research"}', "specialist"),
            ('{"intent":"shortlist","topic":"AI"}', "workflow"),
            ('{"intent":"submit"}', "chat"),
            ('{"intent":"career","tool":"submit"}', "chat"),
            ("oops", "chat"),
        ]:
            mock.return_value = reply
            p = await self.api("classify", model="one", text="示例", consent=True)
            self.assertEqual(p["skill"], skill)

    async def test_two_agents_and_ticket(self):
        for domain, other, text in (
            ("research", "career-advisor", "虚构 AUC 结果"),
            ("career", "research-reader", "Java 实习"),
        ):
            args = dict(domain=domain, text=text, model="one", local=True)
            await self.api("delegate", 404, op="preview", skill=other, **args)
            preview = await self.api("delegate", op="preview", **args)
            key = preview["ticket"]
            await self.api("delegate", 403, op="run", ticket=key, **args)
            await self.api(
                "delegate", 410, op="run", ticket=key, consent=True, **dict(args, text="被修改")
            )
            key = (await self.api("delegate", op="preview", **args))["ticket"]
            await self.api("delegate", op="run", ticket=key, consent=True, **args)
            await self.api("delegate", 410, op="run", ticket=key, consent=True, **args)
            user, history, _, instruction = self.model.calls[-1]
            self.assertEqual((user, history), (text, []))
            self.assertEqual(instruction, preview["instruction"])
        self.assertNotIn("AUC", self.model.calls[-1][3])

    async def test_dynamic_catalog(self):
        root = self.folder / "skills"
        catalog = Catalog(root)
        folder = root / "research" / "fixture"
        folder.mkdir(parents=True)
        path = folder / "SKILL.md"
        path.write_text(
            "---\nname: research-example\ndescription: hello\n---\nread only", encoding="utf8"
        )
        self.assertEqual(catalog.match("/技能 research-example")["domain"], "research")
        path.write_text(path.read_text(encoding="utf8").replace("only", "again"), encoding="utf8")
        self.assertEqual(catalog.get("research-example", "research")["body"], "read again")
        path.write_text("---\nname: ../evil\n---\nbad", encoding="utf8")
        with self.assertRaises(Failure):
            catalog.get("research-example", "research")
        self.assertEqual(catalog.rejected, 1)
        items = (await self.api("catalog"))["skills"]
        self.assertTrue(any(x["name"] == "research-reader" for x in items))

    async def test_permissions(self):
        await self.call("/v1/invoke", dict(action="jobs.search", input=dict(term="AI")), 403)
        await self.api("tools", 403, op="set", name="career.apply", enabled=True, confirmed=True)
        await self.api("tools", op="set", name="research.evidence", enabled=False, confirmed=True)
        await self.api(
            "delegate", 403, op="preview", domain="research", local=True, text="abc", model="one"
        )
        await self.api(
            "delegate", op="preview", domain="career", local=True, text="abc", model="one"
        )
        self.assertFalse(self.model.calls)

    async def test_pipeline_and_dependencies(self):
        b = dict(
            op="create", name="shortlist", term="AI", confirmed=True, due=int(time.time()) + 240
        )
        for order in (
            ["source", "submit"],
            ["filter", "source"],
            ["source", "filter", "focus", "focus"],
            ["source", "filter", {}],
        ):
            await self.api("tasks", 400, order=order, **b)
        await self.api("tasks", 400, depends=["unknown"], **b)
        row = (await self.api("tasks", order=["source", "filter", "focus"], **b))[0]
        await self.api("tasks", 400, depends=[row["id"]], repeat=86400, **b)
        await self.api("tasks", depends=[row["id"]], **b)
        await self.api("tasks", op="cancel", id=row["id"], revision=row["revision"], confirmed=True)
        for _ in range(50):
            rows = await self.api("tasks", op="list")
            if rows[0]["state"] == "failed":
                break
            await asyncio.sleep(0.02)
        self.assertEqual(rows[0]["state"], "failed")

    async def test_concurrency_and_dependency_order(self):
        store = Records(self.folder, "parallel-test")
        ready = asyncio.Event()
        release = asyncio.Event()
        last = asyncio.Event()
        started = []

        class Workflow:
            async def run(self, name, term, progress, stages):
                started.append(term)
                if len(started) == 2:
                    ready.set()
                if len(started) == 3:
                    last.set()
                await release.wait()
                return {}

        from assistant.adapters.hermes.timers import Timers

        scheduler = Scheduler(store, Workflow(), Timers(self.folder), 2)

        async def add(term, deps):
            return (
                await scheduler.invoke(
                    dict(op="create", confirmed=True, name="shortlist", term=term, depends=deps)
                )
            )["result"][0]["id"]

        ids = [await add("AI", []), await add("后端", [])]
        await add("算法", ids)
        await scheduler.start(None)
        try:
            await asyncio.wait_for(ready.wait(), 4)
            self.assertCountEqual(started, ["AI", "后端"])
            release.set()
            await asyncio.wait_for(last.wait(), 5)
            self.assertEqual(started[-1], "算法")
        finally:
            await scheduler.stop(None)

    async def test_memory_filter_and_deletion(self):
        for kind, text in (("科研", "实验笔记"), ("求职", "岗位分析")):
            await self.api("memory", op="save", category=kind, kind="笔记", text=text, confirmed=True)
        from unittest.mock import patch

        with patch(
            "assistant.adapters.semantic.LocalVectors.rank", new=AsyncMock(return_value=[0.8])
        ) as rank:
            rows = (await self.api("memory", op="search", query="研究", category="科研"))["rows"]
            rank.assert_awaited_once_with("研究", ["实验笔记"])
        self.assertEqual(len(rows), 1)
        await self.api(
            "memory", op="remove", id=rows[0]["id"], revision=rows[0]["revision"], confirmed=True
        )
        self.assertFalse((await self.api("memory", op="list", category="科研"))["rows"])

    async def test_socket_origin(self):
        import aiohttp

        with self.assertRaises(aiohttp.WSServerHandshakeError):
            await self.client.ws_connect("/v1/career/stream", origin="https://example.org")
        async with self.client.ws_connect("/v1/career/stream", origin=self.headers["Origin"]) as ws:
            await ws.send_json(dict(id=1, rev=1, index=0))
            self.assertEqual((await ws.receive()).type, aiohttp.WSMsgType.CLOSE)
