"""Ordinary visible Edge pages only. Never export authentication or call private APIs."""
import asyncio
import re
from urllib.parse import quote, urlsplit
from assistant.adapters.application_window import Window
from assistant.contracts.ports import Failure
from assistant.domains.career.boss import terms

SITE = "https://www.zhipin.com"
JOBS = SITE + "/web/geek/jobs"
CHAT = SITE + "/web/geek/chat"
NAME = "#header .nav-figure .label-name:visible, .nav-figure .user-name:visible, .user-nav .user-name:visible"
CARDS = ".job-card-wrapper:visible, .job-card-box:visible, .job-list-box .job-card-body:visible"
READ = r"""nodes => nodes.map(card => {
 const pick = selector => (card.querySelector(selector)?.innerText || '').trim();
 const link = card.querySelector('a[href*="/job_detail/"]') || card.closest('a[href*="/job_detail/"]');
 if (!link || link.origin !== 'https://www.zhipin.com') return null;
 const id = link.pathname.match(/^\/job_detail\/([\w-]+)\.html$/)?.[1];
 if (!id) return null;
 return {id, title:pick('.job-name,.job-title .name').slice(0,100),
 company:pick('.company-name,.company-info .name').slice(0,80),
 city:pick('.job-area,.job-area-wrapper,.job-location').slice(0,50),
 salary:pick('.salary,.job-salary').slice(0,40),
 recruiter:pick('.boss-info .name,.boss-name,.job-card-footer .name,.info-public .name').slice(0,50),
 detail:card.innerText.trim().slice(0,1600)};
}).filter(Boolean)"""
BLOCK = "请完成安全验证|滑动验证|访问异常|操作过于频繁|安全校验|请完成验证|登录后继续"
INBOX = (
    ".chat-conversation .message-item,.message-content .message-item,.chat-message .message-item"
)
OUT = ".message-item.item-myself:visible,.message-item.is-me:visible,.message-item.myself:visible"
EDITOR = "#chat-input:visible,.chat-input [contenteditable=true]:visible,.chat-editor [contenteditable=true]:visible"


def detail(uid):
    if not re.fullmatch("[A-Za-z0-9_-]{5,100}", uid):
        raise Failure("invalid")
    return SITE + "/job_detail/" + uid + ".html"


def origin(page):
    parts = urlsplit(page.url)
    if parts.scheme != "https" or parts.netloc != "www.zhipin.com":
        raise Failure("boss_login")
    return parts.path


class BossEdge:
    def __init__(self, folder):
        self.folder = folder
        self.window = Window()

    async def open(self, account, url):
        await self.window.start(self.folder, account["id"], {"url": url})
        return self.window.page

    async def close(self):
        await self.window.close()

    async def identify(self, page, expected=""):
        origin(page)
        if await page.get_by_text(re.compile(BLOCK)).first.is_visible():
            raise Failure("boss_login")
        try:
            user = (await page.locator(NAME).first.inner_text(timeout=6000)).strip()
        except Exception:
            raise Failure("boss_login") from None
        if not user or user in ("登录", "注册") or (expected and user != expected):
            raise Failure("boss_login")
        return user

    async def read(self, account, prefs, expected):
        cards = {}
        for i, query in enumerate([""] + terms(prefs["terms"])):
            url = JOBS if not query else JOBS + "?city=100010000&query=" + quote(query + " 实习")
            if not i:
                page = await self.open(account, url)
            else:
                await page.goto(url, wait_until="domcontentloaded", timeout=20000)
            user = await self.identify(page, expected)
            expected = user
            rows = page.locator(CARDS)
            try:
                await rows.first.wait_for(timeout=7000)
            except Exception:
                if await page.get_by_text(re.compile("暂无相关职位|没有找到相关职位")).first.is_visible():
                    continue
                raise Failure("boss_page") from None
            for _ in range(4):
                await self.identify(page, expected)
                batch = await rows.evaluate_all(READ)
                if not any(r["title"] and r["company"] for r in batch):
                    raise Failure("boss_page")
                for r in batch:
                    if r["company"] and r["title"]:
                        cards.setdefault(r["id"], r)
                if len(cards) >= 300:
                    break
                n = await rows.count()
                await rows.last.scroll_into_view_if_needed()
                try:
                    await rows.nth(n).wait_for(timeout=1800)
                except Exception:
                    break
        return expected, list(cards.values())

    async def verify_job(self, page, job, user):
        await self.identify(page, user)
        if origin(page) != urlsplit(detail(job["id"])).path:
            raise Failure("boss_target")
        for value, selector in (
            (job["title"], ".job-banner h1,.job-primary h1,.job-banner .name"),
            (
                job["company"],
                ".company-info,.company-name,.job-sec.company-info,.job-banner .company,.sider-company",
            ),
        ):
            if (
                not value
                or not await page.locator(selector)
                .get_by_text(value, exact=True)
                .or_(page.locator(selector).and_(page.get_by_text(value, exact=True)))
                .first.is_visible()
            ):
                raise Failure("boss_target")

    async def inspect(self, account, job, user):
        page = await self.open(account, detail(job["id"]))
        await self.verify_job(page, job, user)
        names = page.locator(
            ".job-boss-info .name:visible,.job-boss-name:visible,.boss-info .boss-name:visible"
        )
        if await names.count() != 1:
            raise Failure("boss_target")
        name = (await names.first.inner_text()).splitlines()[0].strip()
        if not name or len(name) > 50 or (job["recruiter"] and name != job["recruiter"]):
            raise Failure("boss_target")
        description = await page.locator(
            ".job-sec-text:visible,.job-detail .text:visible"
        ).first.inner_text()
        return name, description.strip()[:4000]

    async def target(self, page, job, user, fresh):
        await self.verify_job(page, job, user)
        names = page.locator(".job-boss-info:visible,.boss-info:visible,.job-boss-name:visible")
        labels = {s.strip() for value in await names.all_inner_texts() for s in value.splitlines()}
        if not job["recruiter"] or job["recruiter"] not in labels:
            raise Failure("boss_target")
        label = "立即沟通" if fresh else "继续沟通"
        button = page.get_by_text(label, exact=True).filter(visible=True)
        if await button.count() != 1:
            raise Failure("boss_target")
        return button

    async def check_chat(self, page, job, user):
        await self.identify(page, user)
        if origin(page).rstrip("/") != "/web/geek/chat":
            raise Failure("boss_target")
        # Require the active conversation itself, never match the left-hand contact list.
        header = page.locator(
            ".chat-position:visible,.chat-conversation .chat-header:visible,"
            ".chat-conversation .boss-info:visible,.chat-info:visible,"
            ".chat-conversation .job-card:visible,.chat-conversation .job-info:visible"
        )
        labels = {s.strip() for v in await header.all_inner_texts() for s in v.splitlines()}
        for name in ("company", "title", "recruiter"):
            if not job[name] or job[name] not in labels:
                raise Failure("boss_target")

    async def conversation(self, page, job, user, fresh):
        await page.goto(detail(job["id"]), wait_until="domcontentloaded", timeout=18000)
        button = await self.target(page, job, user, fresh)
        before = set(page.context.pages)
        await button.click(timeout=3500)
        for _ in range(30):
            popups = set(page.context.pages) - before
            if len(popups) > 1:
                raise Failure("boss_target")
            chat = next(iter(popups), page)
            if chat.url.startswith(CHAT) and await chat.locator(EDITOR).first.is_visible():
                await self.check_chat(chat, job, user)
                return chat
            await asyncio.sleep(0.25)
        raise Failure("boss_target")

    async def deliver(self, page, job, user, kind, text):
        chat = await self.conversation(page, job, user, kind == "hello")
        if kind == "resume":
            selected = chat.locator(
                ".resume-card.selected:visible,.resume-item.active:visible,"
                ".resume-current:visible,.resume-item[aria-selected=true]:visible"
            )
            if (
                await selected.count() != 1
                or text not in (await selected.inner_text()).splitlines()
            ):
                raise Failure("boss_target")
            send = chat.get_by_text("发送简历", exact=True).filter(visible=True)
            if await send.count() != 1:
                raise Failure("boss_target")
            if await chat.get_by_text("简历发送成功", exact=True).is_visible():
                raise Failure("boss_target")
            await self.check_chat(chat, job, user)
            await send.click(timeout=3000)
            dialog = chat.get_by_role("dialog").filter(visible=True)
            if await dialog.count() == 1:
                labels = await dialog.inner_text()
                if text not in labels.splitlines():
                    raise Failure("boss_target")
                await self.check_chat(chat, job, user)
                await dialog.get_by_text("确认发送", exact=True).click(timeout=3000)
            await chat.get_by_text("简历发送成功", exact=True).wait_for(timeout=4000)
            await self.check_chat(chat, job, user)
            return
        # Do not append a second greeting when the official page already sent one.
        outgoing = chat.locator(OUT)
        if kind == "hello" and await outgoing.count():
            raise Failure("boss_target")
        if kind == "reply" and (await self.latest(chat)) != job["incoming"]:
            raise Failure("boss_target")
        editor = chat.locator(EDITOR)
        if await editor.count() != 1 or await editor.evaluate(
            "e => !!(e.value || e.innerText || '').trim()"
        ):
            raise Failure("boss_target")
        await editor.fill(text)
        await self.check_chat(chat, job, user)
        if await editor.evaluate("e => (e.value || e.innerText || '').trim()") != text:
            raise Failure("boss_target")
        count = await outgoing.count()
        if kind == "hello" and count:
            raise Failure("boss_target")
        if kind == "reply" and (await self.latest(chat)) != job["incoming"]:
            raise Failure("boss_target")
        await chat.get_by_text("发送", exact=True).filter(visible=True).click(timeout=3000)
        await outgoing.nth(count).get_by_text(text, exact=True).first.wait_for(timeout=5000)
        await asyncio.sleep(0.6)
        await self.check_chat(chat, job, user)
        if not await outgoing.nth(count).get_by_text(text, exact=True).first.is_visible():
            raise Failure("boss_target")
        if await outgoing.nth(count).locator(".fail,.error,.sending,.send-fail").count():
            raise Failure("boss_target")
        if chat != page:
            await chat.close()

    async def latest(self, chat):
        last = chat.locator(INBOX).last
        if not await last.count() or not await last.evaluate(
            "e=>e.matches('.item-friend,.item-other,.other,.is-friend')"
        ):
            return ""
        return (await last.inner_text()).strip()[:1500]
