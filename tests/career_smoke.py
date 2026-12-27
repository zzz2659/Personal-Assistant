"""Headless Edge against the real HTTP boundary, disposable database and fake model."""
from pathlib import Path
import os, sys, subprocess, tempfile, json, io, zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def server(folder):
    import asyncio
    from aiohttp.test_utils import TestServer, unused_port
    from assistant.bootstrap import build
    from assistant.adapters.storage import career_tools
    from assistant.adapters import career_search
    from assistant.adapters import application_services as workflow
    from assistant.domains.career.applications import detail

    async def openings(*args):
        return [
            detail(
                "https://jobs.bytedance.com/campus/position/" + "1" * 19 + "/detail",
                "登录\n后端实习生\n北京 · 实习\n职位描述\n在校生\n投递",
            )
        ], []

    workflow.discover = openings

    async def empty(*args):
        return []

    career_search.rss = career_search.hermes = empty

    def mock_launch(folder, uid, url):
        assert url == "https://www.zhipin.com/web/user/"

    career_tools.open_window = mock_launch
    from tests.test_desktop import FakeModel

    class Coach(FakeModel):
        async def complete(self, text, history, model, instruction):
            assert not history
            if "独立科研助手" in instruction:
                return "隔离科研上下文验证通过"
            if "意图分类器" in instruction:
                return '{"intent":"research"}'
            if "电脑端材料包" in instruction:
                return "已按模拟资料生成测试建议"
            assert "面试" in instruction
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
        click("求职资料库")
        click("＋ 新增资料")
        page.get_by_label("资料标题", exact=True).fill("技术方向 · 示例")
        page.get_by_label("资料正文", exact=True).fill("虚构的项目开发经历")
        click("保存资料")
        page.get_by_text("技术方向 · 示例", exact=True).wait_for()
        page.get_by_label("字数上限", exact=True).fill("3")
        page.get_by_text("没有匹配项", exact=True).wait_for()
        page.get_by_label("字数上限", exact=True).fill("100")
        page.get_by_label("搜索资料", exact=True).fill("开发")
        snap("profile")
        click("按岗位改写")
        page.get_by_label("岗位和改写要求", exact=True).fill("模拟后端岗位")
        click("预览改写请求")
        page.locator("#approve").wait_for()
        page.keyboard.press("Escape")
        click("返回资料库")
        click("关闭工具")
        click("实习投递")
        click("查找实习岗位")
        page.get_by_text("后端实习生", exact=True).wait_for()
        snap("apply")
        click("关闭工具")
        click("账号与登录")
        page.get_by_role("button", name="独立登录 ↗").first.wait_for()
        click("＋ 添加官网")
        page.get_by_label("官网公司名", exact=True).fill("示例公司")
        page.get_by_label("招聘地址", exact=True).fill("https://career.example.org/")
        click("保存官网")
        click("已核对")
        page.get_by_text("示例公司", exact=True).wait_for()
        click("从 BOSS 找公司")
        page.get_by_label("公司名单", exact=True).fill("商汤、美团、测试单位")
        click("按名单添加官网")
        page.get_by_text("新增 2 家 · 已有 0 家 · 待核对 1 家", exact=True).wait_for()
        page.get_by_label("实习方向", exact=True).select_option("医疗影像")
        click("检索并添加官网")
        page.get_by_text("新增 1 家 · 已有 0 家 · 待核对 0 家", exact=True).wait_for()
        page.get_by_text("本次实时检索匹配 0 条", exact=False).wait_for()
        snap("companies")
        click("查看招聘官网")
        page.get_by_label("筛选官网", exact=True).fill("3D重建")
        assert page.locator(".site-catalog .portal-row:visible").count() == 1
        official = page.get_by_role("link", name="BOSS 公开线索 ↗").first
        assert "noopener" in official.get_attribute("rel")
        page.get_by_label("筛选官网", exact=True).fill("")
        click("独立登录 ↗")
        page.locator("#toolBody").get_by_text("BOSS 直聘 · 个人求职", exact=True).wait_for()
        click("继续登录 ↗")
        page.get_by_text("已请求打开", exact=False).wait_for()
        click("移除")
        click("移除记录")
        page.locator("#toolBody").get_by_text("BOSS 直聘 · 个人求职", exact=True).wait_for(state="hidden")
        snap("accounts")
        click("＋ 添加账号")
        page.get_by_label("账号别名", exact=True).fill("测试校招")
        page.get_by_label("手机号或邮箱", exact=True).fill("138" + "00000000")
        click("保存账号")
        page.get_by_text("BOSS 直聘 · 测试校招", exact=True).wait_for()
        assert "138" + "00000000" not in page.locator("#toolBody").inner_text()
        click("编辑")
        page.get_by_label("账号别名", exact=True).fill("实习示例")
        click("保存账号")
        page.get_by_text("BOSS 直聘 · 实习示例", exact=True).wait_for()
        click("移除")
        click("移除记录")
        page.get_by_text("已保存到当前", exact=False).wait_for(state="hidden")
        click("关闭工具")
        click("BOSS 求职助手")
        click("从资料库选取")
        click("加入简历要点")
        page.get_by_text("已加入简历要点。内容仍在本机。", exact=True).wait_for()
        assert page.get_by_label("个人事实", exact=True).input_value() == "虚构的项目开发经历"
        page.get_by_label("BOSS 岗位", exact=True).fill("每周出勤4天。Java 实习生")
        page.get_by_label("个人事实", exact=True).fill("Java 项目，近期可到岗")
        click("本机筛选")
        page.locator("#toolBody .evidence").first.wait_for()
        click("生成草稿")
        click("确认发送")
        page.get_by_role("button", name="复制结果").wait_for()
        page.get_by_label("记录公司", exact=True).fill("示例")
        page.get_by_label("记录职位", exact=True).fill("研发实习")
        click("添加到看板")
        page.get_by_text("示例 · 研发实习", exact=True).wait_for()
        click("关闭工具")
        for key in ("面经与面试计划", "官网实习岗位"):
            click(key)
            page.get_by_label("公开岗位关键词", exact=True).fill("开发")
            page.get_by_label("资料包", exact=True).fill("虚构职位及公开说明")
            page.get_by_label("目标与偏好", exact=True).fill("开发")
            click("定制面试计划" if key == "面经与面试计划" else "合并去重并筛选")
            click("确认发送")
            page.get_by_role("button", name="复制结果").wait_for()
            click("关闭工具")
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
