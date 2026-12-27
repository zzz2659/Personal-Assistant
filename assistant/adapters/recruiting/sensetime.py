from .base import keyword_list

name = "商汤科技"
topics = None
seeds = [
    "https://hr-jobs.sensetime.com/edu/position/7712303389984655643/detail",
    "https://hr-jobs.sensetime.com/edu/position/7660821365331855642/detail",
    "https://hr-jobs.sensetime.com/edu/position/7660849769309161754/detail",
]


async def listing(page, term):
    return await keyword_list(page, name, "多模态" if term == "综合推荐" else term)
