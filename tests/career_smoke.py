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
    from assistant.adapters.boss import BossEdge
    from assistant.contracts.ports import Failure

    async def fake_login(self, account, expected, progress):
        return "示例用户"

    async def fake_read(self, account, prefs, expected, *, interactive, progress):
        assert interactive and expected == "示例用户"
        progress("waiting")
        await asyncio.sleep(1.3)
        progress("reading", 1, 1, 0)
        return "示例用户", [
            dict(id=f"job{i:04}", title="Java 后端实习生", company=f"示例科技 {i + 1}",
                 city="北京", salary="300 元/天", recruiter="",
                 detail="Java 后端实习生 · 2028 届 · Redis、Spring Boot")
            for i in range(55)
        ], False

    async def fake_inspect(self, account, job, user):
        assert user == "示例用户"
        index = int(job["id"][3:])
        if index == 1:
            raise Failure("boss_target")
        return f"招聘专员 {index + 1}", job["detail"]

    async def fake_show(self, account, job):
        assert account["id"] and (job is None or job["id"] == "job0000")

    async def fake_deliver(self, account, row, user, kind, text):
        assert user == "示例用户" and kind == "hello"
        assert row["id"] in ("job0000", "job0002")
        if row["id"] == "job0000":
            assert text == "您好，想进一步了解这个岗位。"
        else:
            await asyncio.sleep(1.8)

    BossEdge.login = fake_login
    BossEdge.inspect, BossEdge.show = fake_inspect, fake_show
    BossEdge.read, BossEdge.deliver = fake_read, fake_deliver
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
        page = browser.new_page(viewport={"width": 1360, "height": 820}, color_scheme="light")
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_default_timeout(5000)

        def click(text):
            button = page.get_by_role("button", name=text, exact=True).first
            button.wait_for()
            # New practice controls render before the library refresh completes.
            if text in ("模型重新出题", "暂停", "提交回答", "模型点评", "导出 Markdown", "复测此题"):
                page.locator("main[aria-busy=true]").wait_for(state="hidden")
            button.click()

        def snap(tag):
            if os.getenv("PA_UI_SHOTS"):
                page.screenshot(
                    path=str(Path(os.environ["PA_UI_SHOTS"]) / ("career-" + tag + ".png"))
                )

        page.goto(url + "/")
        page.locator("#careerOpen").wait_for()
        def sidebar_style(p):
            return p.evaluate("""() => ['#side', '#home', '#new'].map(id => {
              const style = getComputedStyle(document.querySelector(id));
              return [style.backgroundColor, style.color, style.width, style.height, style.fontFamily];
            })""")

        def brand(p):
            return p.locator("#homeMark path").evaluate_all(
                "paths => paths.map(el => [el.getAttribute('d'), getComputedStyle(el).fill])"
            )

        home = sidebar_style(page)
        with page.expect_popup() as popup:
            click("求职助手")
        chat, page = page, popup.value
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_default_timeout(6000)
        page.locator("#jobs option").first.wait_for(state="attached")
        assert not page.locator('a[href="/#tasks"]').count()
        assert page.locator('.tool-links button').all_text_contents() == [
            "账号与登录", "求职资料库", "实习投递", "BOSS 求职助手",
        ]
        assert not page.locator("#research, #internships").count()
        career = sidebar_style(page)
        assert home[0][:3] == career[0][:3] and home[2][:2] == career[2][:2]
        assert home[1][-1] == career[1][-1]
        daytime = brand(page)
        assert daytime == brand(chat) and len(daytime) == 2 and daytime[0][1] != daytime[1][1]
        for screen in (chat, page):
            assert screen.locator('h1 use[href="#homeMark"]').first.evaluate("el => el.getBBox().width > 0")
        snap("setup")
        page.fill("#title", "未保存练习")
        click("收起侧栏")
        assert not page.is_visible("#side")
        click("展开侧栏")
        click("账号与登录")
        assert page.is_visible("#side") and not page.is_visible("#practice")
        assert not page.locator("dialog[open]").count()
        page.locator("#accounts[aria-current=page]").wait_for()
        page.goto(url + "/career#research")
        page.wait_for_url(url + "/career")
        assert page.is_visible("#practice") and not page.is_visible("#tools")
        assert page.input_value("#title") == "未保存练习"
        page.goto(url + "/career#internships")
        page.wait_for_url(url + "/career#apply")
        page.locator("#apply[aria-current=page]").wait_for()
        page.get_by_role("button", name="查找实习岗位").wait_for()
        assert not page.get_by_label("公开岗位关键词").count()
        click("返回练习")
        assert page.input_value("#title") == "未保存练习"
        page.fill("#title", "")
        click("求职资料库")
        page.get_by_role("heading", name="自我评价").wait_for()
        assert not page.locator(".dossier-archive").count()
        assert page.locator("#toolBody > :last-child h3").inner_text() == "自我评价"
        click("填写专业技能")
        page.get_by_label("专业技能", exact=True).fill("虚构的项目开发经历")
        click("保存资料")
        page.get_by_text("虚构的项目开发经历", exact=True).wait_for()
        page.set_input_files("#profileImport", {
            "name": "example.txt", "mimeType": "text/plain",
            "buffer": "项目名称：示例系统\n项目角色：开发\n个人职责：本地验证".encode(),
        })
        page.get_by_text("项目经历 · 新增", exact=True).wait_for()
        page.locator(".dossier-choice input").first.check()
        click("确认保存所选内容")
        item = page.locator(".dossier-item").filter(has_text="示例系统")
        item.locator("summary").click()
        item.get_by_role("button", name="编辑", exact=True).click()
        page.get_by_label("个人职责", exact=True).fill("本地验证与回归")
        click("保存资料")
        item.locator("summary").click()
        item.get_by_text("本地验证与回归", exact=True).wait_for()
        assert item.count() == 1
        snap("profile")
        page.set_viewport_size({"width": 390, "height": 760})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        snap("profile-narrow")
        page.set_viewport_size({"width": 1360, "height": 820})
        page.locator(".dossier-section").filter(has_text="专业技能").get_by_text("按岗位改写").click()
        page.get_by_label("岗位和改写要求", exact=True).fill("模拟后端岗位")
        click("预览改写请求")
        page.locator("#approve").wait_for()
        page.keyboard.press("Escape")
        click("返回资料库")
        click("返回练习")
        click("使用求职档案")
        page.locator("main[aria-busy=true]").wait_for(state="hidden")
        assert "示例系统" in page.input_value("#resume")
        page.fill("#resume", "")
        click("实习投递")
        click("查找实习岗位")
        page.get_by_text("后端实习生", exact=True).wait_for()
        snap("apply")
        click("返回练习")
        click("账号与登录")
        page.get_by_role("button", name="首次登录 ↗").first.wait_for()
        click("＋ 添加官网")
        page.get_by_label("官网公司名", exact=True).fill("示例公司")
        page.get_by_label("招聘地址", exact=True).fill("https://career.example.org/")
        click("保存官网")
        click("已核对")
        page.get_by_text("示例公司", exact=True).wait_for()
        assert "从 BOSS 找公司" not in page.inner_text("#toolBody")
        page.get_by_label("筛选官网", exact=True).fill("示例")
        assert page.locator(".site-catalog .portal-row:visible").count() == 1
        page.get_by_label("筛选官网", exact=True).fill("")
        boss = page.locator(".site-catalog .portal-row").filter(has=page.get_by_text("BOSS 直聘", exact=True))
        assert boss.count() == 1
        boss.get_by_text("首次登录 ↗").click()
        boss.get_by_text("已配置").wait_for()
        assert "添加账号" not in page.inner_text("#toolBody") and "我的账号" not in page.inner_text("#toolBody")
        snap("accounts")
        page.get_by_label("筛选官网", exact=True).fill("BOSS")
        boss.get_by_text("进入官网 ↗").click()
        page.get_by_text("已请求打开", exact=False).wait_for()
        assert page.get_by_label("筛选官网", exact=True).input_value() == "BOSS"
        page.get_by_label("筛选官网", exact=True).fill("")
        boss.locator("summary").click()
        click("编辑账号")
        page.get_by_label("账号别名", exact=True).fill("测试校招")
        page.get_by_label("手机号或邮箱", exact=True).fill("138" + "00000000")
        click("保存账号")
        page.get_by_text("账号信息已保存", exact=False).wait_for()
        assert "138" + "00000000" not in page.locator("#toolBody").inner_text()
        chat.click("#settings")
        chat.select_option("#theme", "dark")
        page.wait_for_selector("html[data-dark]")
        assert brand(page) == brand(chat) and brand(page) != daytime
        snap("dark")
        page.set_viewport_size({"width": 390, "height": 760})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        snap("narrow")
        click("展开侧栏")
        click("求职资料库")
        assert not page.is_visible("#side")
        click("展开侧栏")
        click("账号与登录")
        page.set_viewport_size({"width": 1360, "height": 820})
        chat.select_option("#theme", "light")
        page.wait_for_selector("html:not([data-dark])")
        page.reload()
        boss.get_by_text("已配置").wait_for()
        snap("directory")
        def legacy_accounts(route):
            if route.request.post_data_json["action"] != "career.accounts":
                return route.continue_()
            res = route.fetch()
            payload = res.json()
            rows = payload["result"]["rows"]
            rows.append(dict(rows[0], id="legacy", alias="旧记录"))
            route.fulfill(response=res, json=payload)

        page.route("**/v1/invoke", legacy_accounts)
        page.reload()
        boss.get_by_text("需核对").wait_for()
        assert boss.count() == 1 and not boss.get_by_text("进入官网 ↗").count()
        boss.get_by_text("核对记录").click()
        boss.get_by_text("解除绑定 · 旧记录", exact=False).wait_for()
        page.unroute("**/v1/invoke", legacy_accounts)
        page.reload()
        boss.get_by_text("已配置").wait_for()
        boss.locator("summary").click()
        click("解除绑定")
        page.keyboard.press("Escape")
        boss.get_by_text("已配置").wait_for()
        boss.locator("summary").click()
        click("解除绑定")
        click("确认解除")
        boss.get_by_text("首次登录 ↗").wait_for()
        click("BOSS 求职助手")
        page.get_by_text("尚未绑定 BOSS 直聘", exact=True).wait_for()
        click("首次登录 ↗")
        page.get_by_text("已登录 · 示例用户", exact=True).wait_for()
        click("筛选设置")
        assert page.get_by_label("每日上限", exact=True).input_value() == "50"
        page.get_by_label("简历要点", exact=True).fill("Java 后端项目，使用 Redis")
        click("保存筛选设置")
        click("立即筛选")
        page.get_by_text("筛选中…", exact=True).wait_for()
        page.get_by_text("并继续本次筛选", exact=False).wait_for()
        assert page.locator(".boss-meta b").inner_text() == "等待官网验证"
        page.locator(".boss-row").first.wait_for()
        page.get_by_text("本次读取 55 个岗位", exact=False).wait_for()
        assert "核实招聘者" not in page.locator("#toolBody").inner_text()
        click("官网详情 ↗")
        assert not page.locator(".boss-row a").count()
        assert page.locator(".boss-row").count() == 50
        assert page.locator(".boss-row input[type=checkbox]").count() == 50
        page.get_by_label("全选", exact=True).check()
        page.get_by_text("已选 50 个岗位", exact=True).wait_for()
        page.get_by_label("全选", exact=True).uncheck()
        page.locator(".boss-row input").first.check()
        snap("boss")
        click("编辑招呼语")
        page.locator(".boss-row textarea:visible").fill("您好，想了解实习岗位。")
        page.locator(".boss-row input").nth(1).check()
        page.locator(".boss-row input").nth(2).check()
        sends = []
        def count_sends(request):
            if request.url.endswith("/v1/invoke") and request.method == "POST":
                payload = request.post_data_json
                if payload.get("action") == "career.boss" and payload["input"]["op"] == "send":
                    sends.append(payload["input"])
        page.on("request", count_sends)
        click("去待确认")
        page.get_by_role("button", name="一键发送（2）").wait_for()
        assert not sends and page.locator(".boss-row").count() == 2
        assert "发送账号 示例用户" in page.locator("#toolBody").inner_text()
        assert "接收人 招聘专员 1" in page.locator(".boss-row").first.inner_text()
        assert "未能确认接收人" in page.locator(".boss-skipped").text_content()
        assert page.locator(".boss-row textarea").first.input_value() == "您好，想了解实习岗位。"
        page.get_by_label("选择 示例科技 3 · Java 后端实习生", exact=True).click()
        assert page.locator(".boss-row").count() == 1
        page.locator(".boss-row textarea").fill(" ")
        assert page.get_by_role("button", name="一键发送（0）").is_disabled()
        page.locator(".boss-row textarea").fill("您好，想进一步了解这个岗位。")
        assert not sends
        snap("boss-send")
        click("一键发送（1）")
        page.get_by_role("button", name="检查回复", exact=True).wait_for()
        assert len(sends) == 1 and sends[0]["confirmed"] and sends[0]["ticket"]
        assert "已发送 1 个 · 跳过 1 个" in page.locator("#toolStatus").inner_text()
        assert page.locator(".boss-row").count() == 1
        click("今日推荐")
        page.locator(".boss-row input").nth(1).check()
        page.locator(".boss-row input").nth(2).check()
        click("待确认")
        click("一键发送（2）")
        page.get_by_text("已发送 0 / 2", exact=False).wait_for()
        click("停止后续发送")
        page.get_by_text("已发送 1 个 · 跳过 0 个 · 待核实 0 个 · 未发送 1 个。", exact=True).wait_for()
        assert len(sends) == 2 and page.locator(".boss-row").count() == 1
        assert page.get_by_role("button", name="重新核对接收人").is_visible()
        page.locator(".boss-row input").click()
        click("今日推荐")
        page.locator(".boss-row input").first.check()
        click("去待确认")
        page.get_by_text("没有可发送的岗位，未发送任何消息。", exact=True).wait_for()
        assert len(sends) == 2 and not page.get_by_text("一键发送", exact=False).count()
        click("今日推荐")
        page.set_viewport_size({"width": 390, "height": 760})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        snap("boss-narrow")
        page.set_viewport_size({"width": 1360, "height": 820})
        click("手动分析与看板")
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
        click("返回练习")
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
        click("求职资料库")
        click("返回练习")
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
        print("PASS Edge shared navigation, account reuse, legacy conflicts, import, match, consent, resume, review, export, retest")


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
