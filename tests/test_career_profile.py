"""Local dossier, import review, single records and historical isolation."""
import base64
import unittest
from unittest.mock import patch
from assistant.adapters.storage.career_profile import ProfileLibrary
from assistant.adapters.storage.career_tools import Records
from tests import test_desktop as desktop


class CareerProfile(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = desktop.Desktop.asyncSetUp
    asyncTearDown = desktop.Desktop.asyncTearDown
    start = desktop.Desktop.start
    call = desktop.Desktop.call

    async def invoke(self, op, status=200, **params):
        reply = await self.call(
            "/v1/invoke", dict(action="career.profile", input=dict(op=op, **params)), status
        )
        return reply.get("result", reply)

    async def test_maintenance(self):
        first = await self.invoke("list")
        self.assertFalse(first["rows"])
        item = dict(
            title="示例", text="测试资料", source="本人确认", group="个人总结", baseline=first["baseline"]
        )
        await self.invoke("save", 400, **dict(item, group="无效"))
        await self.invoke("save", 400, **dict(item, text=" "))
        await self.invoke("save", 400, **item, filename="other")
        saved = await self.invoke("save", **item)
        row = saved["rows"][0]
        item["baseline"] = saved["baseline"]
        self.assertNotIn(item["text"].encode(), (self.folder / "career-dossier.dpapi").read_bytes())
        await self.invoke("save", 400, **item)
        await self.client.close()
        await self.start()
        self.assertEqual((await self.invoke("list"))["rows"], [row])
        ref = dict(id=row["id"], revision=row["revision"])
        update = dict(item, **ref, text="修改后")
        changed = (await self.invoke("save", **update))["rows"][0]
        await self.invoke("save", 409, **update)
        await self.invoke("remove", 409, **ref, confirmed=True)
        ref["revision"] = changed["revision"]
        await self.invoke("remove", 403, **ref)
        self.assertFalse((await self.invoke("remove", confirmed=True, **ref))["rows"])
        self.assertFalse(self.model.calls)

    async def test_review_after_resume_change(self):
        item = dict(title="经历", text="项目实践", source="个人核实", group="项目经历")
        db = ProfileLibrary(self.folder, lambda: {})
        db.seed([item])
        from assistant.contracts.ports import Failure

        with self.assertRaises(Failure):
            db.seed([item])
        old = await self.invoke("list")
        self.assertFalse(old["rows"][0]["stale"])
        pdf = Records(self.folder, "career-apply-resume")
        pdf.write([dict(revision="changed", data="do-not-expose")])
        latest = await self.invoke("list")
        self.assertNotIn("do-not-expose", str(latest))
        row = latest["rows"][0]
        self.assertTrue(row["stale"])
        update = dict(item, id=row["id"], revision=row["revision"])
        await self.invoke("save", 409, baseline=old["baseline"], **update)
        reviewed = await self.invoke("save", **update, baseline=latest["baseline"])
        self.assertFalse(reviewed["rows"][0]["stale"])
        self.assertEqual(pdf.read()[0]["data"], "do-not-expose")
        self.assertFalse(self.model.calls)

    async def tool(self, name):
        return (await self.call("/v1/invoke", dict(action="career." + name, input={"op": "list"})))[
            "result"
        ]

    async def test_migration_and_shared_facts(self):
        pdf = Records(self.folder, "career-apply-resume")
        pdf.write(
            [
                dict(
                    data="never-display",
                    filename="old.pdf",
                    revision="one",
                    fields={"手机": "demo-contact", "学校": "测试大学", "学历": "硕士", "毕业时间": "2028-06"},
                )
            ]
        )
        db = ProfileLibrary(self.folder, lambda: pdf.read()[0])
        db.seed(
            [
                dict(group="项目经历", title="示例 · " + k, text=v, source="示例")
                for k, v in [("项目名称", "演示项目"), ("个人职责", "开发"), ("技术栈", "Java"), ("职责短版", "旧短版")]
            ]
            + [dict(group="教育经历", title="硕士 · 教育经历", text="测试大学 硕士", source="示例")]
        )
        before = db.path.read_bytes()
        data = await self.invoke("list")
        self.assertEqual(len(data["rows"]), 3)
        self.assertEqual(data["review"], [])
        self.assertNotIn("旧短版", str(data))
        await self.invoke("archive", 400, baseline=data["baseline"], confirmed=True)
        self.assertNotIn("demo-contact", data["summary"])
        self.assertNotIn("never-display", str(data))
        self.assertIn("Java", (await self.tool("boss"))["facts"])
        self.assertIn("Java", (await self.tool("apply"))["profile"]["skills"])
        project = next(r for r in data["rows"] if r["group"] == "项目经历")
        self.assertEqual(project["fields"]["个人职责"], "开发")
        await self.invoke(
            "save", 400, group="项目经历", baseline=data["baseline"], fields={"项目名称": " 演示 项目 "}
        )
        updated = await self.invoke(
            "save",
            group="项目经历",
            fields={"项目名称": "演示项目", "技术栈": "Python"},
            baseline=data["baseline"],
            id=project["id"],
            revision=project["revision"],
        )
        self.assertEqual(len(updated["rows"]), 3)
        self.assertNotIn("旧短版", str(updated))
        self.assertEqual(db.store.read()[0]["review"][0]["text"], "旧短版")
        self.assertIn("Python", (await self.tool("boss"))["facts"])
        self.assertNotIn("Java", (await self.tool("apply"))["profile"]["skills"])
        self.assertEqual(db.path.read_bytes(), before)
        self.assertEqual(pdf.read()[0]["revision"], "one")
        self.assertFalse(self.model.calls)

    async def test_review_import(self):
        url = "/v1/career/resume"
        text = "姓名：测试人\n示例大学 本科 2020/09-2024/06\n示例大学 硕士 2024/09-2027/06\n项目名称：试验\n项目介绍：旧描述"

        def preview(text):
            return dict(
                filename="demo.txt", data=base64.b64encode(text.encode()).decode(), preview=True
            )

        options = await self.call(url, preview(text))
        self.assertEqual(len(options["options"]), 4)
        self.assertFalse((await self.invoke("list"))["rows"])
        save = dict(ticket=options["ticket"], selected=[0, 1, 2, 3], attach=False, confirmed=True)
        await self.call(url, dict(save, confirmed=False), 403)
        await self.call(url, dict(save, selected=[-1]), 400)
        await self.call(url, save)
        self.assertEqual(len((await self.invoke("list"))["rows"]), 4)
        self.assertFalse((await self.call(url, preview(text)))["options"])
        changed = await self.call(url, preview(text.replace("旧描述", "新描述")))
        self.assertEqual(changed["options"][0]["before"]["项目介绍"], "旧描述")
        await self.call(url, dict(save, ticket=changed["ticket"], selected=[0]))
        current = await self.invoke("list")
        self.assertEqual(len(current["rows"]), 4)
        self.assertIn("新描述", current["summary"])
        with patch(
            "assistant.adapters.application_services.extract", return_value={"text": "姓名：其他人"}
        ):
            pdf = await self.call(url, dict(filename="test.pdf", data="AAAA", preview=True))
        self.assertFalse(current["attachment"])
        await self.call(url, dict(save, ticket=pdf["ticket"], selected=[], attach=True))
        profile = (await self.tool("apply"))["profile"]
        self.assertEqual(profile["fields"]["姓名"], "测试人")
        self.assertEqual(profile["fields"]["毕业时间"], "2027-06")
        self.assertNotIn("data", profile)
        self.assertEqual(profile["filename"], "test.pdf")
        self.assertFalse(self.model.calls)

    async def test_conflict_before_import(self):
        url = "/v1/career/resume"
        ticket = (
            await self.call(
                url,
                dict(
                    filename="demo.md",
                    preview=True,
                    data=base64.b64encode("专业技能：Java".encode()).decode(),
                ),
            )
        )["ticket"]
        data = await self.invoke("list")
        await self.invoke(
            "save", baseline=data["baseline"], group="专业技能", fields={"专业技能": "Python"}
        )
        await self.call(url, dict(ticket=ticket, confirmed=True, selected=[0], attach=False), 409)
        self.assertEqual((await self.invoke("list"))["rows"][0]["text"], "Python")
        await self.call(url, dict(ticket=ticket, cancel=True))
        self.assertFalse(self.model.calls)
