import re
from .base import TECH
from assistant.domains.career.applications import job_site

name = "联影医疗"
topics = ("综合推荐", "AI", "医疗影像", "算法")
seeds = [
    "https://united-imaging.zhiye.com/intern/detail?jobAdId=10e1e00c-f6d9-4716-a8f7-d36c22ade543",
]


async def listing(page, term):
    await page.get_by_text(re.compile(r"\(J\d+\)")).first.wait_for()
    titles = [
        l
        for l in (await page.locator("body").inner_text()).splitlines()
        if re.search(r"\(J\d+\)", l)
        and TECH.search(l)
        and (term in ("综合推荐", "AI") or term in l or (term == "医疗影像" and re.search("医学|医疗|影像", l)))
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
