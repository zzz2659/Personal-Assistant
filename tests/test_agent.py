"""No external services. Exercise the real registry, queue and isolated encrypted storage."""
import asyncio
import time
import unittest
from unittest.mock import AsyncMock, patch
from tests import test_desktop as desktop
from tests.test_applications import PAGE, URL
from assistant.domains.career.applications import job_id, detail, job_site
from assistant.adapters.storage.career_tools import Records, Board
from assistant.adapters.recruiting import ADAPTERS
from assistant.contracts.ports import Failure


class Agent(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await desktop.Desktop.asyncSetUp(self)
        Records(self.folder, "career-apply-resume").write(
            [dict(revision="demo", fields={"每周出勤天数": "5", "实习月数": "6"}, skills=["Java", "后端"])]
        )

    asyncTearDown = desktop.Desktop.asyncTearDown
    start = desktop.Desktop.start
    call = desktop.Desktop.call

    async def action(self, action_name, status=200, **body):
        response = await self.call("/v1/invoke", dict(action=action_name, input=body), status)
        return response.get("result", response)

    async def test_memory_and_plan(self):
        for text, skill in (
            ("登录公司官网", "career-accounts"),
            ("来一场语音面试", "career.interview"),
            ("帮我打招呼", "career-boss"),
            ("我的求职资料", "career-profile"),
            ("提交申请", "career.apply"),
        ):
            self.assertEqual((await self.action("agent.plan", text=text))["skill"], skill)
        for text in ("官网搜索", "官网检索", "官网实习岗位"):
            link = await self.action("agent.plan", text=text)
            self.assertEqual((link["skill"], link["path"]), ("career.apply", "/career#apply"))
        for text in ("不要查找实习", "讲个笑话", "/聊天 开始模拟面试", "面试流程", "面经与面试计划"):
            self.assertIsNone(await self.action("agent.plan", text=text))
        skills = (await self.action("agent.catalog"))["skills"]
        self.assertNotIn("career-interview-research", {item["name"] for item in skills})
        self.assertIn("research-reader", {item["name"] for item in skills})
        b = dict(kind="方向", op="save", text="后端")
        await self.action("agent.memory", 403, **b)
        row = (await self.action("agent.memory", confirmed=True, **b))["rows"][0]
        self.assertNotIn("后端".encode(), (self.folder / "personal-memory.dpapi").read_bytes())
        self.assertEqual((await self.action("agent.plan", text="帮我查找实习"))["term"], "后端")
        self.assertEqual((await self.action("agent.plan", text="帮我查找算法实习"))["term"], "算法")
        await self.action("agent.memory", 409, op="remove", id=row["id"], confirmed=True)
        await self.action(
            "agent.memory", op="remove", id=row["id"], revision=row["revision"], confirmed=True
        )
        self.assertEqual((await self.action("agent.plan", text="查找实习"))["term"], "综合推荐")
        self.assertFalse(self.model.calls)

    async def wait_for(self, state):
        for _ in range(100):
            row = (await self.action("agent.tasks", op="list"))[0]
            if row["state"] == state:
                return row
            await asyncio.sleep(0.03)
        self.fail(row["state"])

    async def change(self, row, op, status=200):
        return await self.action(
            "agent.tasks", status, op=op, confirmed=True, id=row["id"], revision=row["revision"]
        )

    async def test_queue(self):
        data = dict(op="create", name="shortlist", term="后端")
        await self.action("agent.tasks", 403, **data)
        await self.action("agent.tasks", 400, **dict(data, name="submit", confirmed=True))
        row = (
            await self.action("agent.tasks", **data, confirmed=True, due=int(time.time()) + 300)
        )[0]
        paused = (await self.change(row, "pause"))[0]
        await self.change(row, "resume", 409)
        resumed = (await self.change(paused, "resume"))[0]
        cancelled = (await self.change(resumed, "cancel"))[0]
        self.assertEqual(await self.change(cancelled, "remove"), [])
        await self.action("agent.tasks", **data, confirmed=True, repeat=86400)
        for _ in range(60):
            r = (await self.action("agent.tasks", op="list"))[0]
            if r.get("result"):
                break
            await asyncio.sleep(0.05)
        self.assertGreater(r["due"], time.time())
        self.assertEqual(r["state"], "queued")

    async def test_recover_interrupted(self):
        await self.client.close()
        Records(self.folder, "assistant-tasks").write(
            [
                dict(
                    id="one",
                    state="running",
                    name="shortlist",
                    term="后端",
                    repeat=0,
                    due=1,
                    attempt=1,
                )
            ]
        )
        await self.start()
        r = await self.wait_for("done")
        self.assertEqual(r["attempt"], 2)
        self.assertEqual(r["result"]["items"], [])
        self.assertFalse(self.model.calls)

    async def test_interruption_and_retry(self):
        event = asyncio.Event()
        started = asyncio.Event()

        async def hanging(*args):
            started.set()
            await event.wait()

        with patch("assistant.adapters.application_services.discover", hanging):
            await self.action("agent.tasks", op="create", name="refresh", term="后端", confirmed=True)
            await asyncio.wait_for(started.wait(), 5)
            await self.change(await self.wait_for("running"), "pause")
            await asyncio.sleep(0.05)
        with patch(
            "assistant.adapters.application_services.discover", side_effect=Failure("jobpage")
        ):
            await self.change(await self.wait_for("paused"), "resume")
            row = await self.wait_for("failed")
        with patch(
            "assistant.adapters.application_services.discover",
            AsyncMock(return_value=([detail(URL, PAGE)], [])),
        ):
            await self.change(row, "retry")
            done = await self.wait_for("done")
            self.assertEqual(done["result"]["items"][0]["job_id"], job_id(URL))

    async def test_workflow_job_and_voice_boundary(self):
        for name, adapter in ADAPTERS.items():
            for url in adapter.seeds:
                self.assertEqual(job_site(url), name)
        old = detail(URL.replace("111", "222"), PAGE)
        Records(self.folder, "career-openings").write([old])
        with patch(
            "assistant.adapters.application_services.discover",
            AsyncMock(return_value=([detail(URL, PAGE)] * 2, ["partial"])),
        ):
            await self.action("agent.tasks", op="create", name="refresh", term="后端", confirmed=True)
            row = await self.wait_for("done")
        self.assertEqual(row["result"]["total"], 1)
        self.assertEqual(len((await self.action("career.apply", op="list"))["rows"]), 2)
        key = job_id(URL)
        opening = await self.action("career.apply", op="practice", job_id=key)
        b = dict(
            confirmed=True,
            resume=dict(name="样本", text="我在校期间参与了开发"),
            job=dict(name=opening["title"], text=opening["text"]),
            mode="practice",
            minutes=15,
            round="技术面",
            job_id=key,
        )
        await self.action("career.match", 409, **dict(b, job=dict(name="另一岗位", text="无关联")))
        s = (await self.action("career.match", **b))["session"]
        self.assertEqual((await self.action("career.library"))["sessions"][0]["job_id"], key)

        async def step(op, **extra):
            return (await self.action("career.step", id=s["id"], rev=s["rev"], op=op, **extra))[
                "session"
            ]

        path = "/v1/career/voice"
        await self.call(path, dict(op="speak", id=s["id"], rev=s["rev"], index=0), 409)
        s = await step("start")
        await self.call(path, dict(op="listen", id=s["id"], rev=s["rev"], index=0, pcm="bad"), 400)
        s = await step("answer", index=0, answer="我参与了服务端开发", spoken=True)
        s = await step("finish")
        self.assertEqual((await step("retest", index=0))["data"]["job_id"], key)
        self.assertFalse(self.model.calls)

    async def test_board_distinct_positions(self):
        board = Board(self.folder)
        for url in (URL, URL.replace("111", "222")):
            rows = (
                await board.invoke(
                    dict(
                        op="save",
                        job_id=job_id(url),
                        company=job_site(url),
                        role="同名实习",
                        stage="已投递",
                        note=url,
                    )
                )
            )["result"]["rows"]
        self.assertEqual(len(rows), 2)
        self.assertNotEqual(rows[0]["job_id"], rows[1]["job_id"])
