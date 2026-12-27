"""Anonymous access to rendered official career pages. Never uses a signed-in context."""
import asyncio
import re
from urllib.parse import urlsplit
from assistant.contracts.ports import Failure
from assistant.domains.career.applications import SITES, TOPICS, detail, job_site
from assistant.adapters.career_edge import edge_path

# Public examples are rechecked like newly discovered links. No assumed availability.
STARTERS = [
    "https://hr-jobs.sensetime.com/edu/position/7712303389984655643/detail",
    "https://hr-jobs.sensetime.com/edu/position/7660821365331855642/detail",
    "https://hr-jobs.sensetime.com/edu/position/7660849769309161754/detail",
    "https://jobs.bytedance.com/campus/position/7723148670869096709/detail",
    "https://united-imaging.zhiye.com/intern/detail?jobAdId=10e1e00c-f6d9-4716-a8f7-d36c22ade543",
]
TECH = re.compile(r"开发|算法|视觉|图像|多模态|三维|3D|AI|后端|大模型|空间智能|重建|Agent|研发|影像", re.I)


async def listing(browser, name, term):
    context = await browser.new_context(locale="zh-CN")
    try:
        page = await context.new_page()
        page.set_default_timeout(8000)
        base = SITES[name]
        await page.goto(base, wait_until="domcontentloaded", timeout=14000)
        if urlsplit(page.url).hostname != urlsplit(base).hostname:
            return []
        if name == "联影医疗":
            await page.get_by_text(re.compile(r"\(J\d+\)")).first.wait_for()
            titles = [
                l
                for l in (await page.locator("body").inner_text()).splitlines()
                if re.search(r"\(J\d+\)", l) and TECH.search(l)
            ]
            urls = []
            for title in list(dict.fromkeys(titles))[:4]:
                try:
                    async with page.expect_popup(timeout=4500) as result:
                        await page.get_by_text(title, exact=True).first.click(timeout=3000)
                    tab = await result.value
                    await tab.wait_for_url("**/intern/detail?jobAdId=*", timeout=3500)
                    if job_site(tab.url) == name:
                        urls.append(tab.url)
                    await tab.close()
                except Exception:
                    continue
            return urls
        box = page.locator('input[placeholder="搜索职位"]:visible').first
        await box.fill(term)
        await box.press("Enter")
        await page.wait_for_url("**/*keywords=*", timeout=5000)
        await page.wait_for_timeout(1400)
        links = page.locator('a[href*="/detail"]')
        await links.first.wait_for(timeout=4500)
        cards = await links.evaluate_all("els => els.slice(0,20).map(e=>[e.href,e.innerText])")
        urls = []
        for url, text in cards:
            try:
                if (
                    "实习" in text
                    and not re.search(r"运营|产品经理|市场|策划", text.split("\n")[0])
                    and TECH.search(text.split("\n")[0])
                    and job_site(url) == name
                ):
                    urls.append(url)
            except Failure:
                continue
        return urls[:4]
    finally:
        await context.close()


async def read_detail(browser, url):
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
                sources = ["商汤科技", "字节跳动"]
                if term in ("综合推荐", "AI", "医疗影像", "算法"):
                    sources.append("联影医疗")
                keywords = {"商汤科技": "多模态", "字节跳动": "后端开发实习生"}
                batches = await asyncio.gather(
                    *(
                        listing(browser, name, keywords.get(name, "") if term == "综合推荐" else term)
                        for name in sources
                    ),
                    return_exceptions=True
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
