"""Inspect visible Edge controls. Only confirmed operations receive a contact request."""
import asyncio
import json
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import quote

from assistant.contracts.ports import Failure
from assistant.adapters.boss_session import NativeWindow, windows
from assistant.domains.career.boss import terms

HOME = "https://www.zhipin.com/"
JOBS = HOME + "web/geek/jobs"
HELPER = Path(__file__).resolve().parents[2] / "scripts" / "boss-read.ps1"


def card(item):
    uid = item.get("id", "")
    title, company = (item.get(k, "").strip() for k in ("title", "company"))
    if not re.fullmatch(r"[a-zA-Z0-9_-]{5,100}", uid) or not title or not company:
        return None
    body = item.get("body", "")[:1600]
    lines = [x.strip() for x in body.splitlines() if x.strip() and x.strip() != "\ufffc"]
    after = body.rpartition(company)[2].strip() if company in body else ""
    city = after.splitlines()[0][:50] if after else ""
    # The site sometimes uses custom glyphs. Never infer a salary from unreadable digits.
    pay = lines[1] if len(lines) > 1 and lines[0] == title else ""
    if not re.fullmatch(r"[\d.万千元天月年薪面议以上以下kK/·\- ]{1,40}", pay):
        pay = ""
    detail = "\n".join(x for x in lines if not re.search(r"[\ue000-\uf8ff]", x))
    return dict(
        id=uid,
        title=title[:100],
        company=company[:80],
        city=city,
        salary=pay,
        recruiter="",
        detail=detail[:1600] or title,
    )


async def open_detail(session, account, url, job_id):
    """Reuse only a matching visible job page in the account's own browser."""
    await session.ensure(account)
    pid = session.browser.pid
    cached = session.manual.get(url)
    handles = windows(pid)
    if session.work:
        handles.discard(session.work.handle)
    if cached and cached.handle in handles:
        handles = {cached.handle}
    if len(handles) != 1:
        return None
    page = NativeWindow(pid, handles.pop())
    match = await read_window(page, "locate", None, {"id": job_id})
    if match.get("matched") is not True:
        return None
    page.focus()
    return page


async def snapshot(session, account, url, mode, progress, request=None):
    page = None
    if request and request["kind"] in ("inspect", "hello"):
        page = await open_detail(session, account, url, request["id"])
    if page is None:
        page = await session.navigate(account, url)
    return await read_window(page, mode, progress, request)


async def read_window(page, mode, progress, request):
    executable = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    helper = await asyncio.create_subprocess_exec(
        str(executable),
        "-NoProfile",
        "-NonInteractive",
        "-File",
        str(HELPER),
        "-BrowserId",
        str(page.pid),
        "-WindowHandle",
        str(page.handle),
        "-Mode",
        mode,
        stdin=asyncio.subprocess.PIPE if request else subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
        limit=1024 * 1024,
    )
    result = {}
    try:
        async with asyncio.timeout(220):
            if request:
                helper.stdin.write(json.dumps(request, ensure_ascii=True).encode("ascii"))
                await helper.stdin.drain()
                helper.stdin.close()
            async for line in helper.stdout:
                event = json.loads(line.decode("utf-8-sig"))
                if event.get("stage") in ("waiting", "resumed"):
                    progress(event["stage"])
                else:
                    result = event
            await helper.wait()
    finally:
        if helper.returncode is None:
            helper.kill()
            await helper.wait()
    if page.is_closed():
        raise Failure("boss_cancelled")
    if result.get("error"):
        raise Failure(result["error"])
    if mode != "locate" and not result.get("user"):
        raise Failure("boss_page")
    return result


def check_account(result, expected):
    name = result["user"]
    if expected and expected != name:
        raise Failure("boss_account")
    return name


async def login(session, account, expected, progress):
    # The marketing homepage does not consistently expose an accessible account menu.
    result = await snapshot(session, account, JOBS, "login", progress)
    return check_account(result, expected)


async def read_jobs(session, account, prefs, expected, interactive, progress):
    cards = {}
    queries = terms(prefs["terms"])
    mode = "scan" if interactive else "scheduled"
    for index, query in enumerate(queries, 1):
        progress("reading", index, len(queries), len(cards))
        url = JOBS + "?city=100010000&query=" + quote(query + " 实习", safe="")
        try:
            result = await snapshot(session, account, url, mode, progress)
            expected = check_account(result, expected)
            if result.get("redirected") and result.get("resumed") and interactive:
                # Sign-in can discard the search query. Resume the original read once.
                progress("reading", index, len(queries), len(cards))
                result = await snapshot(session, account, url, mode, progress)
                check_account(result, expected)
            if "cards" not in result:
                raise Failure("boss_page")
        except Failure as exc:
            # Keep earlier verified cards only for a page read failure, never for a
            # changed identity, expired session, or an explicit cancellation.
            if exc.code == "boss_page" and cards:
                return expected, list(cards.values()), True
            raise
        for item in result["cards"]:
            entry = card(item)
            if entry:
                cards.setdefault(entry["id"], entry)
    return expected, list(cards.values()), False
