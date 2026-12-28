"""Offline interaction test. Intercepts every request, including the model."""
from pathlib import Path
from playwright.sync_api import sync_playwright
import os
from time import monotonic

web = Path(__file__).resolve().parents[1] / "web"
state = {
    "threads": [],
    "rev": 0,
    "desktop": True,
    "paired": True,
    "model": "gpt-6-sol",
    "models": ["gpt-6-sol", "gpt-other", "deepseek-flash", "deepseek-v4-pro"],
    "busy": False,
    "active": 0,
}
holds = []
history_requests = []


def route(r):
    path = r.request.url.split("9144/")[-1]
    if path in ("", "app.js", "providers.js", "github.js", "agent.js", "agent.css", "style.css", "shell.css"):
        return r.fulfill(path=web / (path or "index.html"))
    if path == "v1/providers":
        return r.fulfill(
            json={
                "presets": {"本机示例": "http://127.0.0.1:11434/v1"},
                "providers": state.get("providers", []),
            }
        )
    if path == "v1/providers/discover":
        assert r.request.post_data_json == {"base_url": "http://127.0.0.1:11434/v1", "key": ""}
        return r.fulfill(json={"models": ["org/demo:7b", "demo:13b", "other"]})
    if path in ("v1/providers/save", "v1/providers/remove"):
        body = r.request.post_data_json
        state["models"] = [m for m in state["models"] if not m.startswith("custom:")]
        if path.endswith("remove"):
            assert body == {"id": "demo"}
            state["providers"] = []
            return r.fulfill(json={"removed": True})
        provider = dict(
            id="demo",
            name=body["name"],
            base_url=body["base_url"],
            models=body["models"],
            has_key=False,
        )
        state["providers"] = [provider]
        state["models"] += ["custom:demo:" + m for m in body["models"]]
        return r.fulfill(json=provider)
    if path == "v1/invoke":
        req = r.request.post_data_json
        if req["action"] == "agent.plan":
            return r.fulfill(json={"result": None})
        if req["action"] == "agent.tasks":
            assert req["input"] == {"op": "list"}
            return r.fulfill(json={"result": []})
        assert req["action"] == "github.sync"
        data = req["input"]
        result = dict(
            repo="example/demo",
            head="e" * 40,
            ticket="a" * 64,
            canPrepare=True,
            ready=1,
            changes=[dict(path="web/app.js", kind="update")],
            blocked=[],
            excluded=12,
            cacheSeconds=12 if data["operation"] == "check" else None,
        )
        if data["operation"] == "prepare":
            assert data["ticket"] == result["ticket"]
            result.update(package="mock/packages/sample", count=1)
        if data["operation"] == "verify":
            result.update(remaining=[], count=1, verified=True)
        return r.fulfill(json={"result": result})
    if path == "state":
        return r.fulfill(json=state)
    if path == "send":
        holds.append(r)
        return
    if path.startswith("v1/history?id="):
        history_requests.append(path)
        older = "before=" in path
        return r.fulfill(
            json={
                "messages": [
                    {"role": "user", "content": "早期记录" if older else "示例"},
                    {
                        "role": "assistant",
                        "content": "测试回复",
                        "html": "<p>你好！有什么可以帮你的吗？</p>",
                        "model": "gpt-other",
                    },
                ],
                "next_before": None if older else 3,
            }
        )
    if path == "codex/list":
        return r.fulfill(json={"rows": [{"id": "test", "title": "分享示例", "updated": 1800000000}]})
    if path == "codex/preview":
        return r.fulfill(json={"ticket": "sample", "rows": [["user", "示例"], ["assistant", "测试回复"]]})
    if path == "codex/share":
        assert r.request.post_data_json == {"ticket": "sample"}
        state.update(threads=[{"id": 2, "title": "Codex · 示例"}] + state["threads"], rev=2, active=2)
        return r.fulfill(json={"id": 2})
    if path == "codex/export":
        assert r.request.post_data_json == {"id": 2}
        return r.fulfill(json={"path": "mock-export.md"})
    r.abort()


with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless=True)
    page = browser.new_page(viewport={"width": 1360, "height": 800}, color_scheme="light")

    def snapshot(name):
        if os.getenv("PA_UI_SHOTS"):
            page.screenshot(path=str(Path(os.environ["PA_UI_SHOTS"]) / (name + ".png")))

    page.set_default_timeout(4500)

    def pending_send():
        # Editing during agent.plan cancels the send. Wait for /send before drafting.
        deadline = monotonic() + 4.5
        while not holds and monotonic() < deadline:
            page.wait_for_timeout(20)
        assert len(holds) == 1
        return holds.pop()

    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/*", route)
    page.goto("http://127.0.0.1:9144/")
    page.locator("#chooser").wait_for()
    assert not page.locator("#side #ghOpen, #side #agentOpen").count()
    assert page.is_visible("#careerOpen") and page.is_visible("#import")
    assert page.is_visible("#empty") and not history_requests
    snapshot("pine-home")
    page.click("#find")
    page.get_by_text("暂无历史对话").wait_for()
    page.keyboard.press("Escape")
    snapshot("welcome")
    page.fill("#input", "/github")
    page.click("#send")
    page.locator("#ghFiles div").wait_for()
    assert not holds and "web/app.js" in page.inner_text("#ghFiles")
    assert "远端快照 12 秒前" in page.inner_text("#ghTarget")
    page.click("#ghPrepare")
    page.locator("#ghCopy").wait_for()
    assert "mock/packages" in page.input_value("#ghPath")
    assert "远端快照" not in page.inner_text("#ghTarget")
    assert "通过 Git 一次提交" in page.inner_text("#ghPanel")
    snapshot("github")
    page.click("#ghVerify")
    page.get_by_text("内容全部一致", exact=False).wait_for()
    page.click("#ghPanel .close")
    page.click("#more")
    page.click("#ghOpen")
    page.locator("#ghFiles div").wait_for()
    page.click("#ghPanel .close")
    page.click("#more")
    page.click("#agentOpen")
    page.locator("#agentPanel").wait_for()
    page.keyboard.press("Escape")
    page.click("#chooser")
    snapshot("picker")
    page.click('button[title="gpt-other"]')
    page.fill("#input", "示例")
    page.click("#send")
    page.locator("article.user").wait_for()
    held = pending_send()
    page.fill("#input", "下一条草稿")
    assert held.request.post_data_json["model"] == "gpt-other"
    state.update(threads=[{"id": 1, "title": "示例"}], rev=1, active=1)
    held.fulfill(json={"id": 1})
    page.locator("article.assistant").wait_for()
    snapshot("chat")
    page.click("#hide")
    page.click("#menu")
    page.click("#find")
    page.fill("#filter", "示例")
    page.click("#matches button")
    page.click("#chooser")
    page.click('button[title="deepseek-flash"]')
    page.click("#send")
    page.locator("#confirm").wait_for()
    assert not holds
    page.click('#confirm [value="cancel"]')
    page.click("#chooser")
    page.click('button[title="gpt-other"]')
    page.click("#settings")
    page.select_option("#theme", "dark")
    page.click("#prefs .close")
    snapshot("dark")
    assert page.input_value("#input") == "下一条草稿"
    page.click("#earlier")
    page.get_by_text("早期记录", exact=True).wait_for()
    assert page.locator("#pair").count() == 0
    page.click("#send")
    held = pending_send()
    page.fill("#input", "保留草稿")
    held.fulfill(status=502, json={"error": "429"})
    page.get_by_text("GPT 暂时达到用量限制", exact=False).wait_for()
    assert page.input_value("#input") == "保留草稿"
    page.click("#new")
    assert not page.input_value("#input")
    page.click("#threads button")
    page.wait_for_function("document.getElementById('input').value==='保留草稿'")
    page.fill("#input", "")
    page.click("#new")
    page.click("#chooser")
    page.click('button[title="deepseek-v4-pro"]')
    page.fill("#input", "本地测试")
    page.click("#send")
    held = pending_send()
    assert held.request.post_data_json["model"] == "deepseek-v4-pro"
    held.fulfill(status=502, json={"error": "ds_balance"})
    page.get_by_text("DeepSeek API 余额不足。").wait_for()
    page.fill("#input", "")
    page.click("#import")
    page.locator("#results button").first.click()
    page.get_by_text("分享给个人助手", exact=True).click()
    page.locator("#threads button").first.wait_for()
    page.wait_for_function("document.getElementById('title').textContent==='Codex · 示例'")
    page.click("#export")
    page.get_by_text("保存到电脑", exact=True).click()
    assert "mock-export.md" in page.input_value("#results textarea")
    page.click("#dismiss")
    page.click("#chooser")
    page.click("#addProvider")
    page.locator("#customDialog").wait_for()
    assert not page.is_visible("#removeProvider")
    page.fill("#providerKey", "dummy-credential")
    page.select_option("#preset", label="本机示例")
    assert page.input_value("#providerKey") == ""
    page.click("#discover")
    page.locator("#foundModels input").first.wait_for()
    page.fill("#modelFilter", "org/")
    page.check("#foundModels input")
    assert page.input_value("#modelIds") == "org/demo:7b"
    snapshot("custom")
    page.click("#saveProvider")
    page.get_by_text("本机示例 · org/demo:7b", exact=True).first.wait_for()
    page.fill("#input", "检查隐私")
    page.click("#send")
    page.locator("#confirm").wait_for()
    assert "127.0.0.1:11434" in page.inner_text("#confirmText") and not holds
    page.click('#confirm [value="cancel"]')
    history_requests.clear()
    page.reload()
    page.locator("#modelName").wait_for()
    assert page.inner_text("#modelName") == "本机示例 · org/demo:7b"
    assert page.is_visible("#empty") and not page.input_value("#input")
    assert not page.locator("#threads .selected, #messages article").count()
    assert page.locator("#threads button").count() == 2
    assert not history_requests
    snapshot("pine-dark")
    page.click("#settings")
    page.select_option("#theme", "light")
    page.click("#prefs .close")
    page.reload()
    page.locator("#empty").wait_for()
    assert not history_requests and page.locator("#input").evaluate("e => e === document.activeElement")
    state.update(rev=3, active=1)
    page.evaluate("sync()")
    assert page.is_visible("#empty") and not history_requests
    snapshot("new-chat")
    page.keyboard.press("Control+k")
    page.fill("#filter", "无结果")
    page.get_by_text("没有匹配的对话", exact=False).wait_for()
    page.fill("#filter", "示例")
    assert page.locator("#matches mark").count() == 2
    snapshot("search")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    page.locator("#messages article.assistant").wait_for()
    assert page.inner_text("#threads .selected") == "示例"
    page.click("#new")
    page.locator("#empty").wait_for()
    page.set_viewport_size({"width": 390, "height": 760})
    snapshot("narrow")
    page.click("#menu")
    page.click("#find")
    page.fill("#filter", "codex")
    page.click("#matches button")
    page.locator("#messages article.assistant").wait_for()
    assert not page.is_visible("#side") and page.title().startswith("Codex")
    page.set_viewport_size({"width": 1360, "height": 800})
    page.reload()
    page.locator("#empty").wait_for()
    page.click("#settings")
    page.click("#providerList button")
    assert page.locator("#providerUrl").evaluate("element => element.readOnly")
    page.fill("#modelIds", "manual, org/demo:7b")
    page.click("#saveProvider")
    page.get_by_text("本机示例 · manual", exact=True).first.wait_for()
    page.click("#settings")
    page.click("#providerList button")
    page.once("dialog", lambda dlg: dlg.accept())
    page.click("#removeProvider")
    page.locator("#customDialog").wait_for(state="hidden")
    page.click("#prefs .close")
    page.fill("#input", "检查移除")
    assert page.is_disabled("#send") and not holds
    page.click("#chooser")
    page.click('button[title="gpt-other"]')
    assert page.is_enabled("#send")
    page.click("#send")
    page.locator("article.user").wait_for()
    held = pending_send()
    assert held.request.post_data_json["id"] == 0
    held.fulfill(status=502, json={"error": "429"})
    page.locator("#empty").wait_for()
    assert not errors, errors
    print(
        "PASS Edge offline interactions: blank startup, search, sidebar, model, draft during reply, failure, preview, confirmation, export, provider add/edit/delete"
    )
    browser.close()
