"""Offline Edge test using a synthetic Windows answer, never the user's microphone."""
import os
import subprocess
import tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright
from career_smoke import ROOT


def run(folder, base):
    answer = "我在学校开发了一个后端项目，使用数据库保存订单。"
    sound = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            "scripts/voice-speak.ps1",
        ],
        input=answer.encode(),
        capture_output=True,
        check=True,
        cwd=ROOT,
    )
    wav = Path(folder) / "demo.wav"
    wav.write_bytes(sound.stdout)
    assert sound.stdout.startswith(b"RIFF")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            channel="msedge",
            headless=True,
            args=[
                "--use-fake-device-for-media-stream",
                "--use-fake-ui-for-media-stream",
                "--use-file-for-fake-audio-capture=" + str(wav) + "%noloop",
                "--autoplay-policy=no-user-gesture-required",
            ],
        )
        page = browser.new_page(viewport={"width": 1360, "height": 870})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.route(
            "**/*",
            lambda route: route.continue_()
            if route.request.url.startswith(base + "/")
            else route.abort(),
        )
        page.set_default_timeout(20000)

        def click(label):
            page.get_by_role("button", name=label, exact=True).first.click()

        def snap(name):
            if os.getenv("PA_UI_SHOTS"):
                page.screenshot(path=str(Path(os.environ["PA_UI_SHOTS"]) / (name + ".png")))

        page.goto(base)
        page.fill("#input", "/助手 分析指标结果")
        page.click("#send")
        click("确认判断意图")
        page.get_by_label("从本次材料提取本地线索").check()
        click("预览助手请求")
        page.get_by_role("button", name="确认发送给", exact=False).click()
        page.get_by_text("隔离科研上下文验证通过", exact=True).wait_for()
        click("选择技能")
        page.get_by_text("research-reader", exact=True).wait_for()
        click("返回任务")
        click("工具权限")
        page.get_by_text("research.evidence", exact=True).wait_for()
        click("关闭")
        page.fill("#input", "帮我找后端实习")
        page.click("#send")
        click("确认创建任务")
        page.get_by_text("检查 1 个岗位", exact=False).wait_for()
        snap("tasks")
        click("长期记忆")
        page.get_by_label("笔记分类").select_option("科研")
        page.fill("#agentPanel textarea", "偏好简洁示例")
        click("保存笔记")
        page.get_by_text("笔记 · 偏好简洁示例", exact=True).wait_for()
        page.get_by_label("筛选分类").select_option("科研")
        page.get_by_placeholder("用含义搜索本机记忆").fill("喜欢简短说明")
        click("检索记忆")
        try:
            page.get_by_text("语义相似度", exact=False).wait_for()
        except Exception:
            raise AssertionError(page.inner_text("#agentPanel")[-550:]) from None
        click("编辑")
        page.fill("#agentPanel textarea", "修改示例")
        click("更新笔记")
        page.get_by_text("笔记 · 修改示例", exact=True).wait_for()
        page.once("dialog", lambda d: d.accept())
        click("删除")
        page.get_by_text("笔记 · 修改示例", exact=True).wait_for(state="detached")
        click("返回任务")
        page.get_by_role("link", name="字节跳动 · 后端实习生 ↗").click()
        page.get_by_text("岗位已带入", exact=False).wait_for()
        assert page.input_value("#title") == "后端实习生"
        assert page.input_value("#label") == "本次练习"
        page.fill("#resume", "我在学校负责后端开发，使用数据库保存订单。")
        click("预览脱敏结果")
        click("保存并匹配")
        click("开始模拟面试")
        page.locator('.speech-panel[data-mode="play"]').wait_for()
        page.get_by_text("面试官正在提问", exact=True).wait_for()
        click("开始回答")
        page.get_by_text("结束并转写", exact=True).wait_for()
        page.locator('.live-caption[data-partial="yes"]').wait_for(timeout=18000)
        assert page.locator(".live-caption").inner_text().strip()
        page.wait_for_timeout(4200)
        snap("voice")
        click("结束并转写")
        page.get_by_text("请核对转写", exact=False).wait_for()
        transcript = page.input_value("#answer")
        assert "数据库" in transcript or "开发" in transcript, transcript
        click("提交回答")
        page.get_by_text("第 2 / 4 题", exact=False).wait_for()
        page.get_by_label("连续对话", exact=False).check()
        page.locator('.speech-panel[data-mode="record"]').wait_for(timeout=17000)
        page.get_by_text("已打断提问", exact=False).wait_for(timeout=3000)
        page.get_by_text("第 3 / 4 题", exact=False).wait_for(timeout=35000)
        page.get_by_label("连续对话", exact=False).uncheck()
        click("提前结束")
        click("结束并复盘")
        click("导出 Markdown")
        page.get_by_text("已保存到", exact=False).wait_for()
        report = next((Path(folder) / "career-reports").glob("*.md")).read_text(encoding="utf8")
        assert transcript in report and "语音转写" in report and "byte-" in report
        assert not errors, errors
        print(
            "PASS agent workflow, memory, linked interview, synthesized mic, local ASR, continuous turn, follow-up, Markdown:",
            transcript,
        )
        browser.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        with subprocess.Popen(
            [
                ROOT / "engine/Scripts/python.exe",
                "-I",
                "-B",
                "-X",
                "utf8",
                ROOT / "tests/career_smoke.py",
                folder,
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        ) as proc:
            try:
                run(folder, "http://127.0.0.1:" + str(int(proc.stdout.readline())))
            finally:
                proc.stdin.close()
                proc.wait(timeout=10)
