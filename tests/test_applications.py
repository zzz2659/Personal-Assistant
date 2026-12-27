"""The browser test fulfills every page locally and uses only synthetic materials."""
import base64
import unittest
from unittest.mock import patch, AsyncMock
from assistant.application.apply import Applications
from assistant.adapters.application_services import DesktopApplications
from assistant.domains.career.applications import detail, parse_resume, match_job, job_site
from assistant.contracts.ports import Failure
from tests import test_desktop as desktop

URL = "https://jobs.bytedance.com/campus/position/" + "1" * 19 + "/detail"
PAGE = "登录\n后端开发实习生\n北京\n实习\n职位 ID：A12345\n职位描述\n在校生 每周4天 实习3个月\n提交申请\n投递"
EXAMPLE = "示例人\n每周5天 可连续实习6个月\n示范大学（示例）计算机科学与技术 · 硕士 2025/09-2028/06\nJava"
HTML = """<meta charset="utf-8"><h1>后端开发实习生</h1>
<label>姓名<input id="person" required></label>
<label>学校<input id="school"></label>
<label>邮箱<input id="mail" type=email></label>
<label>专业<input id="major"></label>
<label>附件简历<input type=file></label>
<label>已阅读声明<input id="agree" type=checkbox required></label>
<button onclick="this.innerText='申请成功'">提交申请</button>"""


class Rules(unittest.TestCase):
    def test_match(self):
        fields, skills = parse_resume(EXAMPLE)
        self.assertEqual((fields["学校"], fields["实习月数"], fields["毕业时间"]), ("示范大学", "6", "2028-06"))
        for text, ok in [
            (PAGE, True),
            (PAGE + " 2027届", False),
            (PAGE + " 已截止", False),
            (PAGE.replace("每周4天", "每周6天"), False),
        ]:
            self.assertEqual(
                not match_job(detail(URL, text), dict(fields=fields, skills=skills))["issues"], ok
            )
        for u in (
            URL + "?next=other",
            URL.replace(".com/", ".com.example.org/"),
            "file:///example",
            URL.replace("https", "http"),
        ):
            with self.assertRaises(Failure):
                job_site(u)


class Actions(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = desktop.Desktop.asyncSetUp
    asyncTearDown = desktop.Desktop.asyncTearDown
    start = desktop.Desktop.start
    call = desktop.Desktop.call

    async def test_boundaries(self):
        async def api(op, status=200, **args):
            return await self.call(
                "/v1/invoke", dict(action="career.apply", input=dict(op=op, **args)), status
            )

        await self.call(
            "/v1/career/resume", dict(filename="test.pdf", data="", confirmed=False), 403
        )
        await self.call(
            "/v1/career/resume", dict(filename="test.pdf", data="AAAA", confirmed=True), 422
        )
        with patch(
            "assistant.adapters.application_services.extract", return_value={"text": EXAMPLE}
        ):
            await self.call(
                "/v1/career/resume", dict(filename="test.pdf", data="AAAA", confirmed=True)
            )
        profile = (await api("list"))["result"]["profile"]
        self.assertNotIn("data", profile)
        self.assertNotIn("示范大学".encode(), (self.folder / "career-apply-resume.dpapi").read_bytes())
        await api("save", 409, fields=profile["fields"], revision="old")
        await api("search", 400, url="https://example.org/fake")
        with patch(
            "assistant.adapters.application_services.discover",
            AsyncMock(return_value=([detail(URL, PAGE)] * 2, [])),
        ):
            rows = (await api("search"))["result"]["rows"]
            self.assertEqual(len(rows), 1)
        await api("start", 400, url=URL, revision=profile["revision"])
        await api("submit", 409, url=URL, revision=profile["revision"], confirmed=True)
        self.assertFalse(self.model.calls)

    async def test_edge_approval(self):
        from playwright.async_api import async_playwright

        app = Applications(DesktopApplications(self.folder))
        job = detail(URL, PAGE)
        app.jobs.write([job])
        fields, skills = parse_resume(EXAMPLE)
        fields.update(手机="138" + "00000000", 邮箱="demo" + "@example.org")
        app.resume.write(
            [
                dict(
                    fields=fields,
                    skills=skills,
                    data=base64.b64encode(b"%PDF-demo").decode(),
                    filename="sample.pdf",
                    revision="r",
                )
            ]
        )

        async def call(op, **extra):
            return (await app.invoke(dict(op=op, revision="r", url=URL, **extra)))["result"]

        async with async_playwright() as p:
            browser = await p.chromium.launch(channel="msedge", headless=True)
            context = await browser.new_context(service_workers="block")
            await context.route(
                "**/*", lambda r: r.fulfill(content_type="text/html;charset=utf-8", body=HTML)
            )
            page = await context.new_page()
            await page.goto(URL)
            with patch.object(app.window, "start", AsyncMock()):
                with self.assertRaises(Failure):
                    await call("start", account="stale")
                self.assertEqual(app.accounts.read(), [])
                await call("start")
                saved = app.accounts.read()
                await call("close")
                with self.assertRaises(Failure):
                    await call("start")
                await call("start", account=saved[0]["id"])
                self.assertEqual(app.accounts.read(), saved)
            app.window.context = context
            snap = await call("preview")
            self.assertEqual(snap["mode"], "fill")
            self.assertEqual(await page.locator("#person").input_value(), "")
            for bad in [
                dict(confirmed=False, ticket=snap["ticket"]),
                dict(confirmed=True, ticket="other"),
            ]:
                with self.assertRaises(Failure):
                    await call("fill", **bad)
            snap = await call("preview")
            await call("fill", confirmed=True, ticket=snap["ticket"])
            self.assertEqual(await page.locator("#person").input_value(), "示例人")
            self.assertEqual(
                await page.locator("input[type=file]").evaluate("e=>e.files[0].name"), "sample.pdf"
            )
            self.assertFalse(await page.locator("#agree").is_checked())
            self.assertEqual((await call("preview"))["mode"], "manual")
            await page.locator("#agree").check()
            snap = await call("preview")
            self.assertEqual(snap["mode"], "submit")
            await page.locator("#major").fill("修改")
            with self.assertRaises(Failure):
                await call("submit", confirmed=True, ticket=snap["ticket"])
            self.assertEqual(await page.locator("button").inner_text(), "提交申请")
            snap = await call("preview")
            ack = dict(confirmed=True, ticket=snap["ticket"])
            self.assertEqual((await call("submit", **ack))["state"], "已投递")
            with self.assertRaises(Failure):
                await call("submit", **ack)
            self.assertEqual(len(app.board.read()), 1)
            await app.close()
            await browser.close()
