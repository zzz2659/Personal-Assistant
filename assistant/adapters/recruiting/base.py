"""Shared rendering for public recruitment lists."""
import re
from assistant.contracts.ports import Failure
from assistant.domains.career.applications import job_site

TECH = re.compile(r"开发|算法|视觉|图像|多模态|三维|3D|AI|后端|大模型|空间智能|重建|Agent|研发|影像", re.I)


async def keyword_list(page, name, term):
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
