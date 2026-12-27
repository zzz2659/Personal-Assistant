"""No live account, browser profile, credentials or external connections."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock
from assistant.contracts.ports import Failure
from assistant.domains.career.boss import DEFAULT, preferences, shortlist
from assistant.modules.career.boss import Boss, SITE, URL
from assistant.adapters.boss import BossEdge, detail, JOBS, CHAT


def card(n, **extra):
    values = dict(
        id=f"role{n}",
        title="Java 后端实习",
        company=f"示例公司{n}",
        city="上海",
        salary="面议",
        recruiter=f"招聘者{n}",
        detail="Java、Redis，2028届实习",
    )
    return {**values, **extra}


class BossTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.svc = Boss(self.root)
        self.svc.accounts.write([dict(id="a" * 32, revision="v", alias="示例", site=SITE, url=URL)])
        self.edge = self.svc.edge = AsyncMock()
        self.now = "2026-01-01 08:00"
        self.svc.clock = lambda: self.now
        self.edge.read.return_value = ("模拟账号", [card(i) for i in range(55)])
        self.state = self.svc.load(self.svc.account())

    async def call(self, op, **args):
        data = await self.svc.invoke(dict(op=op, revision=self.state["revision"], **args))
        if op not in ("preview", "stop"):
            self.state = data["result"]
        return data["result"]

    async def preview(self, *indexes, kind="hello"):
        return await self.call(
            "preview", kind=kind, items=[dict(id=f"role{i}", text=f"示例消息{i}") for i in indexes]
        )

    def test_filters(self):
        prefs = dict(DEFAULT, city="上海", facts="Java Redis")
        rows = shortlist(
            [
                card(1),
                card(2, city="北京"),
                card(3, detail="仅2027届"),
                card(4, title="销售实习", detail="实习"),
                card(5, company="示例公司1"),
                card(6, detail="继续沟通"),
                card(7),
                card(8, id="bad/link"),
                card(9, title="全职", detail="Java"),
            ],
            prefs,
            [],
            [dict(company="示例公司7", role="Java 后端实习", stage="已沟通")],
        )
        self.assertEqual([r["id"] for r in rows], ["role1"])
        self.assertIn("Redis", rows[0]["draft"])
        for change in (dict(limit=51), dict(at="25:00"), dict(enabled=1), dict(terms="")):
            with self.assertRaises(Failure):
                preferences({**prefs, **change})

    async def test_schedule(self):
        await self.svc.tick()
        self.edge.read.assert_not_awaited()
        await self.call("scan", confirmed=True)
        self.assertEqual(len(self.state["rows"]), 50)
        self.assertNotIn("模拟账号".encode(), self.svc.store.path.read_bytes())
        await self.call("ignore", id="role0", confirmed=True)
        await self.call("scan", confirmed=True)
        self.assertEqual(len(self.state["rows"]), 49)
        self.now = "2026-01-02 08:59"
        await self.svc.tick()
        self.assertEqual(self.edge.read.await_count, 2)
        self.now = "2026-01-02 09:00"
        await self.svc.tick()
        await self.svc.tick()
        self.assertEqual(self.edge.read.await_count, 3)
        rows = (await self.call("list"))["rows"]
        self.assertEqual(len(rows), 50)
        self.assertNotIn("role0", [r["id"] for r in rows])
        await self.call("settings", settings=dict(DEFAULT, enabled=False), confirmed=True)
        self.now = "2026-01-03 12:00"
        await self.svc.tick()
        self.assertEqual(self.edge.read.await_count, 3)
        self.edge.deliver.assert_not_awaited()

    async def test_batch(self):
        await self.call("scan", confirmed=True)
        p = await self.preview(2, 1)
        with self.assertRaises(Failure):
            await self.call("send", ticket=p["ticket"])
        self.edge.deliver.assert_not_awaited()
        await self.call("send", ticket=p["ticket"], confirmed=True, items=[{"text": "替换"}])
        self.assertEqual(
            [a.args[-1] for a in self.edge.deliver.await_args_list], ["示例消息2", "示例消息1"]
        )
        with self.assertRaises(Failure):
            await self.call("send", ticket=p["ticket"], confirmed=True)
        with self.assertRaises(Failure):
            await self.preview(1)
        self.edge.latest.return_value = "哪天到岗"
        await self.call("refresh", confirmed=True)
        self.assertEqual(self.state["rows"][1]["status"], "reply")
        for kind in ("reply", "resume"):
            p = await self.preview(1, kind=kind)
            await self.call("send", ticket=p["ticket"], confirmed=True)
        with self.assertRaises(Failure):
            await self.preview(1, kind="resume")

    async def test_unknown_survives_restart(self):
        await self.call("scan", confirmed=True)
        self.edge.deliver.side_effect = [None, Failure("boss_target")]
        p = await self.preview(0, 1, 2)
        with self.assertRaises(Failure):
            await self.call("send", ticket=p["ticket"], confirmed=True)
        reread = Boss(self.root).load(self.svc.account())
        self.assertEqual([r["status"] for r in reread["rows"][:3]], ["sent", "unknown", "new"])
        await self.call("list")
        with self.assertRaises(Failure):
            await self.preview(1)
        await self.call("resolve", id="role1", success=True, confirmed=True)
        self.assertEqual(self.edge.deliver.await_count, 2)

    async def test_stale_and_clock_failure(self):
        await self.call("scan", confirmed=True)
        p = await self.preview(0)
        await self.call("settings", settings=dict(DEFAULT, limit=20), confirmed=True)
        with self.assertRaises(Failure):
            await self.call("send", ticket=p["ticket"], confirmed=True)
        self.now = "2026-01-02 10:30"
        self.edge.read.side_effect = Failure("boss_login")
        with self.assertRaises(Failure):
            await self.svc.tick()
        await self.svc.tick()
        self.assertEqual(self.edge.read.await_count, 2)
        self.assertEqual((await self.call("list"))["issue"], "boss_login")
        self.edge.deliver.assert_not_awaited()

    async def test_offline_browser(self):
        from playwright.async_api import async_playwright

        edge = BossEdge(self.root)
        row = card(1)
        user = '<div id="header"><div class="nav-figure"><span class="label-name">模拟账号</span></div></div>'
        fixture = '<div class="job-card-wrapper"><a href="/job_detail/role1.html"><b class="job-name">Java 后端实习</b></a><div class="company-name">示例公司1</div><span class="boss-name">招聘者1</span></div>'
        job = '<div class="job-banner"><h1>Java 后端实习</h1></div><div class="company-name">示例公司1</div><div class="job-boss-name">招聘者1</div><a href="/web/geek/chat">立即沟通</a>'
        chat = """<div class="chat-position">示例公司1<br>Java 后端实习<br>招聘者1</div>
          <textarea id="chat-input"></textarea><button onclick="
            let out=document.createElement('div');out.className='message-item item-myself';
            out.appendChild(document.createElement('span')).innerText=document.querySelector('textarea').value;
            document.body.appendChild(out)">发送</button>"""
        job += '<div class="job-sec-text">Java 后端实习要求</div>'

        async def serve(route):
            url = route.request.url
            html = (
                fixture
                if url.startswith(JOBS)
                else job
                if url == detail("role1")
                else chat
                if url == CHAT
                else ""
            )
            await route.fulfill(
                status=200, body=user + html, content_type="text/html; charset=utf-8"
            )

        async with async_playwright() as pw:
            browser = await pw.chromium.launch(channel="msedge", headless=True)
            context = await browser.new_context(service_workers="block")
            await context.route("**/*", serve)
            page = await context.new_page()
            page.set_default_timeout(1500)
            await page.goto(JOBS)
            edge.open = AsyncMock(return_value=page)
            who, cards = await edge.read({}, dict(DEFAULT, terms="Java"), "")
            self.assertEqual(who, "模拟账号")
            self.assertEqual([c["id"] for c in cards], ["role1"])
            await page.goto(detail("role1"))
            self.assertEqual(await edge.inspect({}, row, who), ("招聘者1", "Java 后端实习要求"))
            with self.assertRaises(Failure):
                await edge.deliver(page, dict(row, recruiter="其他人"), who, "hello", "禁止发送")
            await edge.deliver(page, row, who, "hello", "核验招呼")
            self.assertEqual(await page.locator(".item-myself").inner_text(), "核验招呼")
            job = job.replace("立即沟通", "继续沟通")
            chat += '<div class="chat-conversation"><div class="message-item item-friend">可以聊聊吗</div></div>'
            with self.assertRaises(Failure):
                await edge.deliver(page, dict(row, incoming="旧消息"), who, "reply", "不应发出")
            await edge.deliver(page, dict(row, incoming="可以聊聊吗"), who, "reply", "可以")
            self.assertEqual(await page.locator(".item-myself").inner_text(), "可以")
            chat += """<div class="resume-current">示例.pdf</div><button
                onclick="this.innerText='简历发送成功'">发送简历</button>"""
            with self.assertRaises(Failure):
                await edge.deliver(page, row, who, "resume", "不匹配.pdf")
            await edge.deliver(page, row, who, "resume", "示例.pdf")
            await browser.close()
