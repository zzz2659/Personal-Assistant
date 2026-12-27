"""The profile library is local and never writes the application resume."""
import unittest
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
        row = (await self.invoke("save", **item))["rows"][0]
        self.assertNotIn(item["text"].encode(), (self.folder / "career-profile.dpapi").read_bytes())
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
