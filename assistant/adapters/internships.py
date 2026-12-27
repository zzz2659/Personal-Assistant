"""Anonymous access to rendered official career pages. Never uses a signed-in context."""
import asyncio
import re
from urllib.parse import urlsplit
from assistant.contracts.ports import Failure
from assistant.domains.career.applications import SITES, TOPICS, detail, job_site
from assistant.adapters.career_edge import edge_path

from assistant.adapters.recruiting import ADAPTERS

STARTERS = [url for adapter in ADAPTERS.values() for url in adapter.seeds]


async def listing(browser, name, term):
    context = await browser.new_context(locale="zh-CN")
    try:
        page = await context.new_page()
        page.set_default_timeout(8000)
        base = SITES[name]
        await page.goto(base, wait_until="domcontentloaded", timeout=14000)
        if urlsplit(page.url).hostname != urlsplit(base).hostname:
            return []
        return await ADAPTERS[name].listing(page, term)
    finally:
        await context.close()


async def read_detail(browser, url):
    job_site(url)
    async with asyncio.timeout(22):
        page = await browser.new_page(locale="zh-CN")
        try:
            page.set_default_timeout(9000)
            response = await page.goto(url, wait_until="domcontentloaded", timeout=14000)
            if not response or not response.ok or page.url != url:
                raise Failure("jobpage")
            await page.get_by_text(re.compile(r"^(职位要求|任职资格|岗位要求|职位描述|工作职责)$")).first.wait_for()
            await page.wait_for_timeout(500)
            if page.url != url:
                raise Failure("jobpage")
            return detail(url, await page.locator("body").inner_text())
        finally:
            await page.close()


async def discover(term, manual=""):
    from playwright.async_api import async_playwright

    if term not in ("综合推荐", *TOPICS):
        raise Failure("invalid")
    if manual:
        job_site(manual)
    async with async_playwright() as engine:
        browser = await engine.chromium.launch(executable_path=str(edge_path()), headless=True)
        try:
            warnings = []
            urls = [manual] if manual else []
            if not manual:
                sources = [a.name for a in ADAPTERS.values() if not a.topics or term in a.topics]
                batches = await asyncio.gather(
                    *(listing(browser, name, term) for name in sources), return_exceptions=True
                )
                for name, batch in zip(sources, batches):
                    if isinstance(batch, list) and batch:
                        urls.extend(batch)
                    else:
                        warnings.append(name + "列表未匹配或不可用")
                if term == "综合推荐":
                    urls.extend(STARTERS)
            unique = list(dict.fromkeys(urls))
            sem = asyncio.Semaphore(3)

            async def limited(url):
                async with sem:
                    return await read_detail(browser, url)

            hits = await asyncio.gather(*(limited(url) for url in unique), return_exceptions=True)
            rows = [r for r in hits if isinstance(r, dict)]
            if len(rows) < len(unique):
                warnings.append(str(len(unique) - len(rows)) + " 个详情未能核实")
            if manual and not rows:
                raise Failure("jobpage")
            return rows, warnings
        finally:
            await browser.close()
