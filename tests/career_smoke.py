"""Headless Edge against the real HTTP boundary, disposable database and fake model."""
from pathlib import Path
import os, sys, subprocess, tempfile, json, io, zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def server(folder):
    import asyncio
    from aiohttp.test_utils import TestServer, unused_port
    from assistant.bootstrap import build
    from tests.test_desktop import FakeModel

    class Coach(FakeModel):
        async def complete(self, text, history, model, instruction):
            assert not history and "面试" in instruction
            return (
                "如何避免库存扣减出现重复请求？"
                if json.loads(text)["task"] == "ask"
                else "建议区分模拟测试与生产环境，补充验证范围和失败条件。"
            )

    async def start():
        port = unused_port()
        async with TestServer(
            build(Path(folder), model=Coach(), host=f"127.0.0.1:{port}"), port=port
        ):
            print(port, flush=True)
            await asyncio.to_thread(sys.stdin.readline)

    asyncio.run(start())


def check(folder, url):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1360, "height": 820})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_default_timeout(5000)

        def click(text):
            page.get_by_role("button", name=text, exact=True).first.click()

        def snap(tag):
            if os.getenv("PA_UI_SHOTS"):
                page.screenshot(
                    path=str(Path(os.environ["PA_UI_SHOTS"]) / ("career-" + tag + ".png"))
                )

        page.goto(url + "/career")
        page.locator("#jobs option").first.wait_for(state="attached")
        snap("setup")
        click("试用示例")
        doc = io.BytesIO()
        with zipfile.ZipFile(doc, "w") as z:
            z.writestr(
                "word/document.xml", "<document><p><t>我负责 Java 数据库模拟测试</t></p></document>".encode()
            )
        page.set_input_files(
            "#file",
            {
                "name": "sample.docx",
                "mimeType": "application/octet-stream",
                "buffer": doc.getvalue(),
            },
        )
        page.get_by_text("已提取简历文字", exact=False).wait_for()
        assert "模拟测试" in page.input_value("#resume")
        click("预览脱敏结果")
        click("保存并匹配")
        page.get_by_text("岗位条件 · 每周到岗", exact=True).first.wait_for()
        snap("match")
        click("开始模拟面试")
        click("模型重新出题")
        click("确认发送")
        page.get_by_text("如何避免库存扣减出现重复请求？", exact=True).wait_for()
        page.fill("#answer", "我在模拟测试中使用条件更新。")
        click("提交回答")
        page.locator(".question").filter(has_text="模拟测试覆盖").wait_for()
        snap("interview")
        click("暂停")
        page.get_by_text("继续面试", exact=True).wait_for()
        page.reload()
        click("继续面试")
        for i in range(2, 5):
            page.get_by_text(f"第 {i} / 4 题", exact=False).wait_for()
            page.fill("#answer", f"测试回答 {i}")
            click("提交回答")
        click("模型点评")
        click("确认发送")
        page.get_by_text("建议区分模拟测试", exact=False).first.wait_for()
        snap("review")
        click("导出 Markdown")
        page.get_by_text("已保存到", exact=False).wait_for()
        report = next((Path(folder) / "career-reports").glob("*.md")).read_text(encoding="utf8")
        assert "测试回答 4" in report and "建议区分" in report
        click("复测此题")
        page.get_by_text("复测来源", exact=False).wait_for()
        assert not errors, errors
        browser.close()
        print("PASS Edge import, match, consent, resume, review, export, retest")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        server(sys.argv[1])
    else:
        with tempfile.TemporaryDirectory() as folder:
            with subprocess.Popen(
                [ROOT / "engine/Scripts/python.exe", "-I", "-B", "-X", "utf8", __file__, folder],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            ) as proc:
                try:
                    port = int(proc.stdout.readline())
                    check(folder, "http://127.0.0.1:" + str(port))
                finally:
                    proc.stdin.close()
                    proc.wait(timeout=10)
