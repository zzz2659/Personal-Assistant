from .base import keyword_list

name = "字节跳动"
topics = None
seeds = [
    "https://jobs.bytedance.com/campus/position/7723148670869096709/detail",
]


async def listing(page, term):
    return await keyword_list(page, name, "后端开发实习生" if term == "综合推荐" else term)
