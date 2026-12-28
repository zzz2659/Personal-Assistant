"""Native Edge windows. The browser owns the session, including all site verification."""
import asyncio
from contextlib import suppress
from pathlib import Path
import psutil
import win32api
import win32con
import win32gui
import win32process
import pywintypes
from assistant.adapters.career_edge import open_window, edge_path, profile_dir
from assistant.contracts.ports import Failure


def windows(pid):
    found = set()

    def collect(hwnd, _):
        with suppress(pywintypes.error):
            if (
                win32process.GetWindowThreadProcessId(hwnd)[1] == pid
                and win32gui.GetClassName(hwnd) == "Chrome_WidgetWin_1"
                and win32gui.IsWindowVisible(hwnd)
            ):
                found.add(hwnd)

    win32gui.EnumWindows(collect, None)
    return found


def existing_browser(folder, uid):
    """Reattach after a service restart only to the exact dedicated browser."""
    profile = profile_dir(folder, uid)
    exe = edge_path()
    for process in psutil.process_iter(["name"]):
        if process.info["name"] != "msedge.exe":
            continue
        with suppress(psutil.Error, OSError):
            if Path(process.exe()) != exe:
                continue
            args = process.cmdline()[1:]
            if any(arg.startswith("--type=") for arg in args):
                continue
            if [
                Path(arg.split("=", 1)[1]) for arg in args if arg.startswith("--user-data-dir=")
            ] == [profile]:
                return process
    return None


class NativeWindow:
    def __init__(self, pid, handle):
        self.pid, self.handle = pid, handle

    def is_closed(self):
        try:
            return (
                not win32gui.IsWindow(self.handle)
                or win32process.GetWindowThreadProcessId(self.handle)[1] != self.pid
            )
        except pywintypes.error:
            return True

    def focus(self):
        if not self.is_closed():
            with suppress(pywintypes.error):
                if win32gui.IsIconic(self.handle):
                    win32gui.ShowWindow(self.handle, win32con.SW_RESTORE)
                win32gui.SetForegroundWindow(self.handle)

    def fit(self):
        # A saved window position can put the sign-in panel below the current monitor.
        with suppress(pywintypes.error):
            monitor = win32api.MonitorFromWindow(self.handle, win32con.MONITOR_DEFAULTTONEAREST)
            left, top, right, bottom = win32api.GetMonitorInfo(monitor)["Work"]
            x, y, x2, y2 = win32gui.GetWindowRect(self.handle)
            if (
                x < left - 12
                or y < top - 12
                or x2 > right + 12
                or y2 > bottom + 12
                or x2 - x < min(1200, right - left)
            ):
                win32gui.ShowWindow(self.handle, win32con.SW_MAXIMIZE)

    async def close(self):
        if not self.is_closed():
            with suppress(pywintypes.error):
                win32gui.PostMessage(self.handle, win32con.WM_CLOSE, 0, 0)
            for _ in range(30):
                if self.is_closed():
                    break
                await asyncio.sleep(0.05)


class BossSession:
    def __init__(self, folder):
        self.folder = folder
        self.uid = self.browser = self.keeper = self.work = None
        self.manual = {}

    async def _created(self, before):
        for _ in range(100):
            if not self.browser.is_running():
                break
            created = windows(self.browser.pid) - before
            if len(created) == 1:
                return NativeWindow(self.browser.pid, created.pop())
            if len(created) > 1:
                break
            await asyncio.sleep(0.1)
        raise Failure("applyedge")

    async def ensure(self, account):
        uid = account["id"]
        if self.uid == uid and self.browser.is_running() and not self.keeper.is_closed():
            return
        await self.shutdown()
        existing = await asyncio.to_thread(existing_browser, self.folder, uid)
        before = windows(existing.pid) if existing else set()
        opened = open_window(self.folder, uid, "about:blank")
        try:
            self.browser = existing or psutil.Process(opened.pid)
        except psutil.Error:
            raise Failure("applyedge") from None
        keeper = await self._created(before)
        self.keeper = keeper
        self.uid = uid
        # Keep the session alive without hiding any site or verification prompt.
        win32gui.ShowWindow(keeper.handle, win32con.SW_HIDE)

    async def navigate(self, account, url, *, manual=False):
        await self.ensure(account)
        self.manual = {k: v for k, v in self.manual.items() if not v.is_closed()}
        if manual and url in self.manual:
            self.manual[url].focus()
            return self.manual[url]
        if not manual:
            await self.release()
        before = windows(self.browser.pid)
        open_window(self.folder, self.uid, url)
        window = await self._created(before)
        window.fit()
        if manual:
            self.manual[url] = window
        else:
            self.work = window
        return window

    async def release(self):
        if self.work:
            await self.work.close()
            self.work = None

    async def shutdown(self):
        await self.release()
        if self.keeper:
            await self.keeper.close()
        self.manual.clear()
        self.uid = self.browser = self.keeper = None
