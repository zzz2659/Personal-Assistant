"""Exercise the desktop boundary with disposable records, no site login."""
import unittest
from unittest.mock import patch, AsyncMock
from assistant.adapters import career_search
from tests import test_desktop as desktop


class Tools(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = desktop.Desktop.asyncSetUp
    asyncTearDown = desktop.Desktop.asyncTearDown
    start = desktop.Desktop.start
    call = desktop.Desktop.call

    async def invoke(self, key, args, status=200):
        result = await self.call("/v1/invoke", dict(action="career." + key, input=args), status)
        return result.get("result", result)

    async def test_accounts(self):
        info = await self.invoke("accounts", dict(op="list"))
        self.assertEqual(info["portals"]["BOSS 直聘"], "https://www.zhipin.com/web/user/")
        phone = "138" + "00000000"
        record = dict(
            op="save",
            site="示例公司",
            url="https://career.example.org/",
            alias="校招",
            identifier=phone,
            method="手机号",
        )
        for url in (
            "http://example.org",
            "https://localhost/",
            "https://example.org/?session=secret",
            "javascript:void(0)",
        ):
            await self.invoke("accounts", dict(record, url=url), 400)
        await self.invoke("accounts", dict(record, site="BOSS 直聘"), 400)
        await self.invoke("accounts", dict(record, password="bad"), 400)
        info = await self.invoke("accounts", record)
        self.assertNotIn(phone, str(info))
        self.assertNotIn(phone.encode(), (self.folder / "career-accounts.dpapi").read_bytes())
        await self.invoke("accounts", record, 400)
        row = info["rows"][0]
        params = dict(id=row["id"], revision=row["revision"])
        await self.invoke("accounts", dict(op="copy", **params), 403)
        copy = await self.invoke("accounts", dict(op="copy", confirmed=True, **params))
        self.assertEqual(copy["identifier"], phone)
        changed = await self.invoke(
            "accounts", dict(record, alias="日常实习", identifier=None, **params)
        )
        self.assertEqual(row["masked"], changed["rows"][0]["masked"])
        await self.invoke("accounts", dict(op="remove", confirmed=True, **params), 409)
        info = await self.invoke(
            "accounts",
            dict(
                op="remove", confirmed=True, id=row["id"], revision=changed["rows"][0]["revision"]
            ),
        )
        self.assertFalse(info["rows"])
        self.assertFalse(self.model.calls)

    async def test_directory(self):
        save = dict(op="saveSite", site="示例公司", url="https://jobs.example.org/#/campus")
        await self.invoke("accounts", save, 403)
        save["confirmed"] = True
        for extra in (
            dict(site="美团"),
            dict(site="__proto__"),
            dict(url=save["url"] + "?token=hidden"),
            dict(url="https://example.org/#//other.host"),
        ):
            await self.invoke("accounts", {**save, **extra}, 400)
        row = (await self.invoke("accounts", save))["sites"][0]
        await self.invoke("accounts", save, 400)
        key = dict(id=row["id"], revision=row["revision"])
        row = (
            await self.invoke("accounts", dict(save, **key, url="https://jobs.example.org/new"))
        )["sites"][0]
        await self.invoke("accounts", dict(op="dropSite", confirmed=True, **key), 409)
        await self.invoke(
            "accounts", dict(op="dropSite", confirmed=True, id=row["id"], revision=row["revision"])
        )
        req = dict(op="collect", companies=["美团", "商汤", "商汤科技", "腾讯", "示例公司"])
        await self.invoke("accounts", req, 403)
        response = await self.invoke("accounts", dict(req, confirmed=True))
        self.assertEqual(
            response["report"], dict(added=["美团", "商汤科技"], existing=["腾讯"], pending=["示例公司"])
        )
        self.assertEqual(response["portals"]["美团"], "https://job.meituan.com/web/campus")
        self.assertNotIn("示例公司", response["portals"])
        self.assertTrue(response["sites"][0]["source"].startswith("https://www.zhipin.com/"))
        await self.client.close()
        await self.start()
        second = await self.invoke("accounts", dict(req, confirmed=True))
        self.assertEqual(second["sites"], response["sites"])
        self.assertFalse(second["report"]["added"])
        self.assertNotIn(b"meituan", (self.folder / "career-sites.dpapi").read_bytes())

    async def test_isolated_edge(self):
        from assistant.adapters import career_edge

        dest = dict(site="示例公司", url="https://jobs.example.org/")
        site = (await self.invoke("accounts", dict(op="saveSite", confirmed=True, **dest)))[
            "sites"
        ][0]
        with patch.object(career_edge, "edge_path", return_value="msedge.exe"), patch.object(
            career_edge, "check_policy"
        ), patch.object(career_edge.subprocess, "Popen") as launch:
            start = dict(op="launch", **dest)
            await self.invoke("accounts", start, 403)
            await self.invoke(
                "accounts", dict(start, confirmed=True, url="https://other.example.org/"), 409
            )
            launch.assert_not_called()
            launch.side_effect = OSError
            await self.invoke("accounts", dict(start, confirmed=True), 503)
            self.assertFalse((await self.invoke("accounts", dict(op="list")))["rows"])
            launch.side_effect = None
            first = (await self.invoke("accounts", dict(start, confirmed=True)))["rows"][0]
            args = launch.call_args.args[0]
            self.assertIn(
                "--user-data-dir=" + str(self.folder.resolve() / "career-edge" / first["id"]), args
            )
            self.assertEqual(args[-1], dest["url"])
            self.assertIn("--new-window", args)
            self.assertFalse(launch.call_args.kwargs["shell"])
            self.assertNotIn("remote-debugging", str(args))
            key = dict(id=first["id"], revision=first["revision"])
            await self.invoke("accounts", dict(op="launch", confirmed=True, **key))
            self.assertEqual(args, launch.call_args.args[0])
            await self.invoke(
                "accounts",
                dict(op="dropSite", confirmed=True, id=site["id"], revision=site["revision"]),
                409,
            )
            save = dict(op="save", **dest, method="官网扫码", alias="另一个")
            await self.invoke("accounts", dict(save, **key, url="https://other.example.org/"), 409)
            await self.invoke("accounts", save, 400)
            await self.invoke(
                "accounts", dict(save, site="其他入口", url="https://jobs.example.org/other"), 400
            )
            self.assertEqual((await self.invoke("accounts", dict(op="list")))["rows"], [first])
            await self.invoke("accounts", dict(start, confirmed=True), 409)
            self.assertFalse(self.model.calls)

    async def test_recruiter_search(self):
        req = dict(kind="bossIndex", term="后端", consent=True)
        hit = dict(title="美团后端开发实习生", url="https://www.zhipin.com/zhaopin/test/")
        sources = [
            hit,
            dict(hit, url="https://www.zhipin.com.other.org/zhaopin/job/"),
            dict(hit, url=hit["url"] + "?id=1"),
            dict(hit, title="算法实习", url="https://m.zhipin.com/zhaopin/other/"),
        ]
        with patch.object(
            career_search, "rss", AsyncMock(return_value=sources)
        ) as feed, patch.object(career_search, "hermes", AsyncMock(side_effect=TimeoutError)):
            await self.invoke("search", dict(req, term="private"), 400)
            await self.invoke("search", dict(req, consent=False), 403)
            feed.assert_not_called()
            response = await self.invoke("search", req)
            self.assertEqual(response["rows"], [dict(hit, companies=["美团"])])
            feed.assert_awaited_once_with("site:zhipin.com 后端 实习生")
            unfamiliar = dict(hit, title="「后端实习生招聘」-示例科技-BOSS直聘")
            self.assertEqual(
                career_search.recruiter_hits([unfamiliar], "bossIndex", "", "后端")[0]["companies"],
                ["示例科技"],
            )
            sources.append(dict(title="示例公司校园招聘", url="https://hr.example.org/campus"))
            response = await self.invoke(
                "search", dict(kind="careerSite", company="示例公司", consent=True)
            )
            self.assertEqual(response["rows"], [sources[-1]])
            self.assertNotIn("示例公司", (await self.invoke("accounts", dict(op="list")))["portals"])

    async def test_board(self):
        req = dict(op="save", company="示例", role="Java 后端", note="下周跟进", stage="待筛选")
        row = (await self.invoke("board", req))["rows"][0]
        await self.invoke("board", req, 400)
        await self.client.close()
        await self.start()
        self.assertEqual((await self.invoke("board", dict(op="list")))["rows"], [row])
        changed = await self.invoke(
            "board", dict(req, id=row["id"], revision=row["revision"], stage="已投递")
        )
        self.assertEqual(changed["rows"][0]["stage"], "已投递")
        self.assertFalse(self.model.calls)

    async def test_search_limits(self):
        req = dict(
            kind="internships",
            company="示例",
            site="https://jobs.example.org",
            term="Java",
            consent=True,
        )
        hits = [
            dict(title="实习", url="https://jobs.example.org/job?id=1&utm_source=ref"),
            dict(title="实习", url="https://jobs.example.org/job?id=1"),
            dict(title="实习", url="https://jobs.example.org.other.org/job"),
            dict(title="实习", url="javascript:alert(0)"),
        ]
        with patch.object(career_search, "rss", AsyncMock(return_value=hits)) as feed, patch.object(
            career_search, "hermes", AsyncMock(side_effect=TimeoutError)
        ):
            await self.invoke("search", dict(req, term="138" + "00000000"), 400)
            await self.invoke("search", dict(req, consent=False), 403)
            await self.invoke("search", dict(req, site="https://www.zhipin.com/"), 400)
            await self.invoke("search", dict(req, kind="research"), 403)
            feed.assert_not_called()
            result = await self.invoke("search", req)
            self.assertEqual(
                [r["url"] for r in result["rows"]], ["https://jobs.example.org/job?id=1"]
            )
            self.assertTrue(result["partial"])
            self.assertEqual(result["rows"][0]["label"], "官网实习线索")
        self.assertFalse(self.model.calls)

    async def test_skills_and_isolation(self):
        seen = set()
        for skill in ("boss", "profile", "internships"):
            req = dict(skill=skill, model="one", text="我的岗位材料，电话 " + "138" + "00000000")
            result = await self.invoke("skillPreview", req)
            self.assertIn("[电话]", result["text"])
            params = dict(req, ticket=result["ticket"], consent=True)
            await self.invoke("skillRun", dict(params, text="替换原文"), 403)
            await self.invoke("skillRun", dict(params, consent=False), 403)
            await self.invoke("skillRun", params)
            call = self.model.calls[-1]
            self.assertEqual(call[0], result["text"])
            self.assertEqual(call[1], [])
            seen.add(call[3])
        self.assertEqual(len(seen), 3)
        await self.invoke("skillPreview", dict(req, skill="research"), 400)
        await self.invoke("skillRun", dict(params, skill="research"), 400)
        await self.invoke("skillPreview", dict(req, skill="accounts"), 400)
        self.assertEqual((await self.call("/state"))["threads"], [])
