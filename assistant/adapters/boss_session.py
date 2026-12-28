"""One Edge profile per BOSS binding. Only the blank session window is hidden."""
import asyncio
from contextlib import suppress
from uuid import uuid4
import win32gui
import win32process

from assistant.adapters.application_window import Window
from assistant.contracts.ports import Failure


async def window_handle(page):
    # Locate only our own freshly created blank window, before loading any site.
    marker = "PA-" + uuid4().hex
    if not page.url.startswith("about:blank"):
        raise Failure("applyedge")
    await page.evaluate("marker => { document.title = marker }", marker)
    for _ in range(30):
        found = []

        def check(handle, _):
            if win32gui.GetClassName(
                handle
            ) == "Chrome_WidgetWin_1" and marker in win32gui.GetWindowText(handle):
                found.append(handle)

        win32gui.EnumWindows(check, None)
        if len(found) == 1:
            return found[0]
        await asyncio.sleep(0.1)
    raise Failure("applyedge")


class BossSession:
    def __init__(self, folder):
        self.folder = folder
        self.window = Window()
        self.uid = None
        self.work = None
        self.handle = None
        self.pid = None

    async def ensure(self, account):
        uid = account["id"]
        if self.uid == uid and self.window.context and not self.window.page.is_closed():
            return
        await self.shutdown()
        try:
            await self.window.start(self.folder, uid, {"url": "about:blank"})
            handle = await window_handle(self.window.page)
            self.pid = win32process.GetWindowThreadProcessId(handle)[1]
            win32gui.ShowWindow(handle, 0)
            self.uid = uid
        except BaseException:
            await self.shutdown()
            raise

    async def separate(self):
        context = self.window.context
        marker = "about:blank#" + uuid4().hex
        channel = await context.new_cdp_session(self.window.page)
        try:
            async with context.expect_page(lambda p: p.url == marker, timeout=8000) as opened:
                await channel.send("Target.createTarget", {"url": marker, "newWindow": True})
            page = await opened.value
            page.set_default_timeout(5000)
            return page
        finally:
            await channel.detach()

    async def navigate(self, account, url, *, manual=False):
        await self.ensure(account)
        if manual or self.work is None:
            page = await self.separate()
            if not manual:
                self.work = page
                self.handle = await window_handle(page)
                if win32process.GetWindowThreadProcessId(self.handle)[1] != self.pid:
                    raise Failure("applyedge")
        elif self.work.is_closed():
            raise Failure("boss_cancelled")
        else:
            page = self.work
        try:
            await page.goto(
                url, wait_until="commit" if manual else "domcontentloaded", timeout=22000
            )
        except Exception:
            if page.is_closed():
                raise Failure("boss_cancelled") from None
            if page.url.startswith("about:blank"):
                await page.close()
            raise Failure("boss_page") from None
        return page

    async def release(self):
        page, self.work, self.handle = self.work, None, None
        if page and not page.is_closed():
            with suppress(Exception):
                await page.close()

    async def shutdown(self):
        self.uid = None
        await self.release()
        await self.window.close()
