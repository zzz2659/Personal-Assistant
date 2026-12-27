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
            feed.assert_not_called()
            result = await self.invoke("search", req)
            self.assertEqual(
                [r["url"] for r in result["rows"]], ["https://jobs.example.org/job?id=1"]
            )
            self.assertTrue(result["partial"])
            hits.append(dict(title="示例 面经", url="https://other.org/read"))
            hit = await self.invoke("search", dict(req, kind="research"))
            self.assertEqual(hit["rows"][0]["label"], "公开资料 · 待核实")
        self.assertFalse(self.model.calls)

    async def test_skills_and_isolation(self):
        seen = set()
        for skill in ("boss", "research", "internships"):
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
        await self.invoke("skillPreview", dict(req, skill="accounts"), 400)
        self.assertEqual((await self.call("/state"))["threads"], [])
