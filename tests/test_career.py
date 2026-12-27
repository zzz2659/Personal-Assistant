"""Career domain rules and HTTP acceptance with synthetic material only."""
import base64
import unittest
from pathlib import Path
from unittest.mock import patch
from assistant.domains.career.evidence import assess
from assistant.adapters.documents.career import redact
from tests import test_desktop as desktop


class Rules(unittest.TestCase):
    def test_conservative(self):
        job = "每周到岗 4 天；在校生；实习三个月；有生产环境经验优先；熟悉 Java；工作地点北京"
        for schedule, status in [
            ("近期可到岗", "待确认"),
            ("每周3天", "不符合"),
            ("每周四天", "符合"),
            ("每周至少3天", "待确认"),
            ("每周3至5天", "待确认"),
        ]:
            text = schedule + "。计算机硕士在读，实习4个月。用 Java 完成模拟测试。"
            rows = {x["label"]: x for x in assess(text, job)}
            self.assertEqual(rows["每周到岗"]["status"], status)
            self.assertEqual(rows["在读状态"]["status"], "符合")
            self.assertEqual(rows["实习时长"]["status"], "符合")
            self.assertEqual(rows["生产经历"]["status"], "待确认")
            self.assertEqual(rows["生产经历"]["group"], "加分项")
            self.assertEqual(rows["Java"]["status"], "有线索")
            self.assertEqual(rows["工作地点"]["status"], "待确认")
            for row in rows.values():
                self.assertIn(row["source"], job)
                self.assertIn(row["proof"], text)
        self.assertEqual(assess("JavaScript", "熟悉 Java")[0]["status"], "待确认")
        self.assertEqual(assess("我不会 Java", "熟悉 Java")[0]["status"], "待确认")

    def test_pdf(self):
        import io
        from pypdf import PdfWriter
        from pypdf.generic import NameObject, DictionaryObject, DecodedStreamObject
        from assistant.adapters.documents.career import extract

        pdf = PdfWriter()
        page = pdf.add_blank_page(width=256, height=256)
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        content = DecodedStreamObject()
        content.set_data(b"BT /F1 12 Tf 15 120 Td (Java sample) Tj ET")
        page[NameObject("/Contents")] = content
        file = io.BytesIO()
        pdf.write(file)
        result = extract(dict(format="pdf", data=base64.b64encode(file.getvalue()).decode()))
        self.assertEqual(result["text"], "Java sample")

    def test_filter(self):
        text = "姓名：示例\n" + "138" + "00000000" + " demo" + "@test.invalid"
        self.assertEqual(redact(text), "姓名：[姓名]\n[电话] [邮箱]")


class Workflow(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = desktop.Desktop.asyncSetUp
    asyncTearDown = desktop.Desktop.asyncTearDown
    start = desktop.Desktop.start
    call = desktop.Desktop.call

    async def invoke(self, name, params, status=200):
        result = await self.call("/v1/invoke", dict(action="career." + name, input=params), status)
        return result.get("session", result)

    async def new(self, extra="", confirmed=True, mode="strict"):
        return await self.invoke(
            "match",
            dict(
                resume=dict(name="示例", text="Java 书店项目通过模拟测试。" + extra),
                job=dict(name="后端实习", text="要求 Java，生产环境经验。每周四天。"),
                round="技术面",
                mode=mode,
                minutes=15,
                confirmed=confirmed,
            ),
            200 if confirmed else 403,
        )

    async def step(self, item, op, status=200, **fields):
        return await self.invoke(
            "step", dict(id=item["id"], rev=item["rev"], op=op, **fields), status
        )

    async def test_material_and_boundaries(self):
        await self.new(confirmed=False)
        self.assertEqual((await self.invoke("library", {}))["materials"], [])
        inp = base64.b64encode("模拟简历".encode()).decode()
        self.assertEqual(
            (await self.call("/v1/career/import", dict(format="txt", data=inp)))["text"], "模拟简历"
        )
        await self.call("/v1/career/import", dict(format="pdf", data=inp), 422)
        await self.call("/v1/career/import", dict(format="txt", data=inp, path="anything"), 400)
        one, two = await self.new(), await self.new("每周到岗四天")
        self.assertEqual(one["job"], two["job"])
        self.assertNotEqual(one["resume"], two["resume"])
        self.assertEqual(one, await self.invoke("session", dict(id=one["id"])))
        self.assertEqual((await self.call("/state"))["threads"], [])
        self.assertFalse(self.model.calls)

    async def test_restore_stale_retest_and_export(self):
        s = await self.step(await self.new(), "start")
        response = dict(answer="我用两个线程验证。", index=0)
        t = await self.step(s, "answer", **response)
        await self.step(s, "answer", 409, **response)
        self.assertNotIn("feedback", t["data"]["turns"][0])
        self.assertIn("模拟测试覆盖", t["data"]["turns"][1]["text"])
        self.assertIn(response["answer"], t["data"]["turns"][1]["text"])
        p = await self.step(t, "pause")
        await self.step(p, "answer", 409, index=1, answer="不能提交")
        for i in range(14):
            await self.call("/send", {"id": 0 if i == 0 else 1, "text": "其他会话"})
        await self.client.close()
        await self.start()
        self.assertEqual(p, await self.invoke("session", dict(id=s["id"])))
        r = await self.step(p, "resume")
        for i in range(1, 4):
            r = await self.step(r, "answer", answer=f"我负责模拟测试 {i}", index=i)
        self.assertEqual(r["data"]["phase"], "done")
        fields = dict(id=r["id"], rev=r["rev"])
        with patch("assistant.bootstrap.write_report", side_effect=OSError()):
            await self.invoke("export", fields, 502)
        path = Path((await self.invoke("export", fields))["path"])
        self.assertIn(response["answer"], path.read_text(encoding="utf-8"))
        child = await self.step(r, "retest", index=1)
        self.assertEqual(child["data"]["parent"]["id"], s["id"])
        await self.step(child, "answer", index=0, answer="复测回答")
        self.assertEqual(r, await self.invoke("session", dict(id=r["id"])))
        self.assertFalse(self.model.calls)

    async def test_preview_consent_and_model_failure(self):
        s = await self.step(await self.new(mode="practice"), "start")
        req = dict(id=s["id"], rev=s["rev"], index=0, model="one", task="ask")
        preview = await self.invoke("preview", req)
        auth = dict(req, ticket=preview["ticket"], consent=True)
        await self.invoke("coach", dict(auth, consent=False), 403)
        await self.invoke("coach", dict(auth, model="two"), 403)
        self.assertFalse(self.model.calls)
        await self.invoke("coach", auth, 502)
        self.assertEqual(self.model.calls[0][1], [])
        self.assertEqual(self.model.calls[0][0], preview["text"])
        self.assertEqual(await self.invoke("session", dict(id=s["id"])), s)
        t = await self.step(s, "answer", index=0, answer="通过模拟测试。")
        self.assertIn("feedback", t["data"]["turns"][0])
        await self.invoke("coach", auth, 409)
        d = await self.step(t, "finish")
        self.assertEqual(d["data"]["phase"], "done")
        self.assertEqual(len(d["data"]["turns"]), 4)
