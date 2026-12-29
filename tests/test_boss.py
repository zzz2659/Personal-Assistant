"""No live account, browser profile, credentials or external connections."""
import tempfile
from datetime import datetime
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from assistant.adapters.hermes.runtime import configure
from assistant.contracts.ports import Failure
from assistant.domains.career.boss import DEFAULT, preferences, shortlist
from assistant.modules.career.boss import Boss, SITE, URL
from assistant.adapters.boss import BossEdge, detail
from assistant.adapters import boss_reader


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
        self.edge.inspect.side_effect = lambda a, row, user: (row["recruiter"], row["detail"])
        self.now = "2026-01-01 08:00"
        configure(Path(__file__).resolve().parents[1], self.root)
        timer = patch(
            "cron.jobs._hermes_now",
            side_effect=lambda: datetime.fromisoformat(self.now).astimezone(),
        )
        timer.start()
        self.addCleanup(timer.stop)
        self.svc.clock = lambda: self.now
        self.edge.read.return_value = ("模拟账号", [card(i) for i in range(55)], False)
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

    async def test_detail_review_after_restart(self):
        await self.call("scan", confirmed=True)
        self.svc.verified_uid = None
        self.edge.inspect.side_effect = [Failure("boss_check_company"), ("招聘者1", "")]
        review = await self.preview(0, 1)
        self.assertIn("公司", review["skipped"][0]["reason"])
        self.assertEqual([r["id"] for r in review["items"]], ["role1"])
        current = await self.call("list")
        self.assertEqual(current["verified"], self.now)
        self.assertEqual(current["revision"], review["revision"])
        self.edge.deliver.assert_not_awaited()

    async def test_final_edit_and_uncheck(self):
        self.edge.read.return_value = ("模拟账号", [card(i, recruiter="") for i in range(3)], False)
        self.edge.inspect.side_effect = [("甲", ""), Failure("boss_page"), ("乙", "")]
        await self.call("scan", confirmed=True)
        review = await self.preview(0, 1, 2)
        self.assertEqual([r["id"] for r in review["skipped"]], ["role1"])
        deadline = self.svc.ticket[1]
        edited = await self.call(
            "preview",
            ticket=review["ticket"],
            kind="hello",
            items=[dict(id="role2", text="改过的招呼语")],
        )
        self.assertEqual(self.svc.ticket[1], deadline)
        self.assertNotEqual(edited["ticket"], review["ticket"])
        self.assertEqual(self.edge.inspect.await_count, 3)
        self.edge.deliver.assert_not_awaited()
        await self.call("send", ticket=edited["ticket"], confirmed=True)
        self.edge.deliver.assert_awaited_once()
        call = self.edge.deliver.await_args.args
        self.assertEqual((call[1]["id"], call[1]["recruiter"], call[-1]), ("role2", "乙", "改过的招呼语"))
        with self.assertRaises(Failure):
            await self.call("send", ticket=edited["ticket"], confirmed=True)

    async def test_reject_recipient_change_or_expired_edit(self):
        await self.call("scan", confirmed=True)
        original = dict(id="role0", text="测试")
        for items in (
            [dict(original, recruiter="其他人")],
            [dict(original, id="role3")],
            [original, original],
            [dict(original, text=" ")],
            [],
        ):
            p = await self.preview(0, 1)
            with self.assertRaises(Failure):
                await self.call("preview", ticket=p["ticket"], kind="hello", items=items)
            self.assertIsNone(self.svc.ticket)
        p = await self.preview(0)
        with patch("assistant.modules.career.boss.monotonic", return_value=self.svc.ticket[1] + 1):
            with self.assertRaises(Failure):
                await self.call("preview", ticket=p["ticket"], kind="hello", items=[original])
        self.edge.deliver.assert_not_awaited()

    async def test_stop_during_send(self):
        await self.call("scan", confirmed=True)
        p = await self.preview(0, 1, 2)

        async def deliver(*args):
            progress = (await self.svc.invoke(dict(op="progress")))["result"]
            self.assertEqual(progress["stage"], "sending")
            self.assertEqual(progress["total"], 3)
            if progress["index"] == 2:
                self.assertEqual(progress["count"], 1)
                await self.call("stop")

        self.edge.deliver.side_effect = deliver
        await self.call("send", ticket=p["ticket"], confirmed=True)
        self.assertEqual([r["status"] for r in self.state["rows"][:3]], ["sent", "sent", "new"])
        self.assertEqual(self.edge.deliver.await_count, 2)
        self.assertFalse(self.svc.progress)

    async def test_missing_contacts_and_private_template(self):
        self.edge.read.return_value = ("模拟账号", [card(i, recruiter="") for i in range(3)], False)
        await self.call("scan", confirmed=True)
        self.svc.greetings.write([dict(account="a" * 32, text="模拟通用问候")])
        await self.call("list")
        self.assertTrue(all(r["draft"] == "模拟通用问候" for r in self.state["rows"]))
        await self.call("detail", confirmed=True, id="role1")
        self.assertEqual(self.edge.show.await_args.args[1]["id"], "role1")
        with self.assertRaises(Failure):
            await self.call("detail", confirmed=True, id="https://invalid.example")
        self.edge.show.assert_awaited_once()
        self.edge.inspect.side_effect = [
            Failure("boss_target"),
            ("模拟联系人", "详情"),
            Failure("boss_target"),
        ]
        p = await self.preview(0, 1, 2)
        self.assertEqual([r["id"] for r in p["skipped"]], ["role0", "role2"])
        self.assertEqual(p["items"][0]["recruiter"], "模拟联系人")
        self.edge.deliver.assert_not_awaited()
        await self.call("send", confirmed=True, ticket=p["ticket"])
        self.edge.deliver.assert_awaited_once()
        self.assertEqual(self.edge.deliver.await_args.args[1]["recruiter"], "模拟联系人")
        self.assertEqual([r["status"] for r in self.state["rows"]], ["new", "sent", "new"])
        reopened = Boss(self.root)
        account = reopened.account()
        reopened.clock = self.svc.clock
        restored = reopened.view(account, reopened.load(account))
        self.assertFalse(restored["verified"])
        self.assertEqual(restored["rows"][0]["draft"], "模拟通用问候")

    async def test_no_verified_contacts_or_expired_session(self):
        self.edge.read.return_value = ("模拟账号", [card(1, recruiter="")], False)
        await self.call("scan", confirmed=True)
        self.edge.inspect.side_effect = Failure("boss_target")
        preview = await self.preview(1)
        self.assertFalse(preview["ticket"])
        self.assertFalse(preview["items"])
        self.assertIsNone(self.svc.ticket)
        self.edge.inspect.side_effect = Failure("boss_login")
        with self.assertRaises(Failure):
            await self.preview(1)
        self.assertFalse((await self.call("list"))["verified"])
        self.edge.deliver.assert_not_awaited()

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

    async def test_login_and_manual_scan(self):
        self.svc.edge = BossEdge(self.root)
        with self.assertRaises(Failure):
            await self.call("login")
        user = dict(user="模拟账号", redirected=True, resumed=True)
        item = dict(
            id="role1", title="Java 实习", company="示例公司", body="Java 实习\n面议\n本科\n示例公司\n上海·浦东"
        )
        result = dict(user="模拟账号", cards=[item, item, dict(item, id="bad/link")])
        with patch.object(
            boss_reader, "snapshot", AsyncMock(side_effect=[user, user, result])
        ) as read:
            await self.call("settings", confirmed=True, settings=dict(DEFAULT, terms="Java"))
            await self.call("login", confirmed=True)
            self.assertTrue(self.state["verified"])
            self.assertFalse(self.state["last"])
            self.now = "2026-01-01 10:00"
            await self.svc.tick()
            self.assertEqual(read.await_count, 1)
            self.assertEqual(read.await_args.args[2], boss_reader.JOBS)
            await self.call("scan", confirmed=True)
            self.assertEqual([c.args[3] for c in read.await_args_list], ["login", "scan", "scan"])
            self.assertEqual((self.state["seen"], self.state["added"]), (1, 1))
            self.assertEqual(self.state["rows"][0]["city"], "上海·浦东")
            self.assertEqual(self.state["rows"][0]["recruiter"], "")
            self.assertEqual(await self.svc.invoke({"op": "progress"}), {"result": {}})

    async def test_second_direction_fails(self):
        self.svc.edge = BossEdge(self.root)
        found = dict(user="模拟账号", cards=[card(1)])
        for failure in (dict(user="其他账号", cards=[]), Failure("boss_login")):
            with patch.object(boss_reader, "snapshot", AsyncMock(side_effect=[found, failure])):
                with self.assertRaises(Failure):
                    await self.call("scan", confirmed=True)
                self.assertFalse((await self.call("list"))["rows"])
        with patch.object(
            boss_reader, "snapshot", AsyncMock(side_effect=[found, Failure("boss_page")])
        ):
            await self.call("scan", confirmed=True)
            self.assertEqual(self.state["issue"], "boss_partial")
            self.assertEqual(self.state["added"], 1)

    async def test_account_change_and_cancel(self):
        await self.call("scan", confirmed=True)
        self.svc.edge = BossEdge(self.root)
        with patch.object(boss_reader, "snapshot", AsyncMock(return_value=dict(user="不同账号"))):
            with self.assertRaises(Failure) as exc:
                await self.call("login", confirmed=True)
            self.assertEqual(exc.exception.code, "boss_account")
        saved = await self.call("list")
        self.assertEqual(saved["user"], "模拟账号")
        self.assertFalse(saved["verified"])
        with patch.object(
            boss_reader, "snapshot", AsyncMock(side_effect=Failure("boss_cancelled"))
        ):
            with self.assertRaises(Failure):
                await self.call("scan", confirmed=True)
        self.assertEqual(len((await self.call("list"))["rows"]), 50)
        self.assertFalse(self.svc.progress)

    async def test_rolling_month(self):
        self.edge.read.return_value = ("模拟账号", [card(1)], False)
        await self.call("scan", confirmed=True)
        p = await self.preview(1)
        await self.call("send", ticket=p["ticket"], confirmed=True)
        self.assertEqual(self.state["rows"][0]["contacted_on"], "2026-01-01")
        self.svc = Boss(self.root)
        self.svc.edge = self.edge
        self.svc.clock = lambda: self.now
        self.edge.read.return_value = (
            "模拟账号",
            [card(1), card(2, company=" 示例公司１ ", title="JAVA 后端实习")],
            False,
        )
        self.now = "2026-01-30 09:00"
        await self.call("scan", confirmed=True)
        self.assertEqual([r["status"] for r in self.state["rows"]], ["sent"])
        self.now = "2026-01-31 09:00"
        await self.call("scan", confirmed=True)
        self.assertEqual([r["status"] for r in self.state["rows"]], ["new"])
        self.assertEqual(self.svc.load(self.svc.account())["archive"][0]["status"], "sent")

    async def test_website_history(self):
        self.edge.read.return_value = ("模拟账号", [card(1), card(2)], False)
        await self.call("scan", confirmed=True)
        self.edge.inspect.side_effect = Failure("boss_contacted")
        result = await self.preview(1)
        self.assertFalse(result["ticket"])
        self.assertEqual([r["id"] for r in (await self.call("list"))["rows"]], ["role2"])
        self.edge.read.return_value = ("模拟账号", [card(2, detail="继续沟通")], False)
        await self.call("scan", confirmed=True)
        self.assertFalse(self.state["rows"])
        self.now = "2026-01-30 09:01"
        self.edge.read.return_value = ("模拟账号", [card(1), card(3, company="示例公司2")], False)
        await self.call("scan", confirmed=True)
        self.assertFalse(self.state["rows"])
        self.edge.deliver.assert_not_awaited()

    async def test_unprompted_redirect_does_not_restart(self):
        with patch.object(
            boss_reader, "snapshot", return_value=dict(user="模拟账号", redirected=True)
        ) as visit:
            with self.assertRaises(Failure):
                await boss_reader.read_jobs(None, {}, DEFAULT, "", True, lambda *args: None)
            visit.assert_awaited_once()

    async def test_window_contract(self):
        edge = BossEdge(self.root)
        row = card(1)
        user = "模拟账号"
        with patch.object(boss_reader, "snapshot") as visit:
            for response in [
                dict(user="其他人"),
                dict(user=user, recruiter="其他人"),
                dict(user=user, contacted=True),
            ]:
                visit.return_value = response
                with self.assertRaises(Failure):
                    await edge.inspect({}, row, user)
            visit.return_value = dict(user=user, recruiter=row["recruiter"])
            self.assertEqual(await edge.inspect({}, row, user), (row["recruiter"], row["detail"]))
            self.assertEqual(visit.await_args.args[2], detail("role1"))
            with self.assertRaises(Failure):
                await edge.deliver({}, row, user, "hello", "示例")
            visit.return_value = dict(user=user, delivered=True)
            await edge.deliver({}, row, user, "hello", "示例")
            self.assertEqual(visit.await_args.args[-1]["recruiter"], row["recruiter"])
            with self.assertRaises(Failure):
                await edge.deliver({}, dict(row, recruiter=""), user, "hello", "示例")
