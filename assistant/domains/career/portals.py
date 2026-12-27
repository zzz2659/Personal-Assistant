"""Reviewed public destinations. Index references are leads, never proof of eligibility."""
from typing import NamedTuple
from urllib.parse import urlsplit

PORTALS = {
    "BOSS 直聘": "https://www.zhipin.com/web/user/",
    "字节跳动": "https://jobs.bytedance.com/campus/",
    "腾讯": "https://join.qq.com/",
    "百度": "https://talent.baidu.com/",
    "京东": "https://campus.jd.com/",
}

DIRECTIONS = ("后端", "AI", "算法", "三维重建", "医疗影像", "计算机视觉")


class Lead(NamedTuple):
    url: str
    directions: str
    source: str


LEADS = {
    "美团": Lead(
        "https://job.meituan.com/web/campus",
        "后端 AI",
        "https://www.zhipin.com/zhaopin/d4b86a7110bb074f0HB909i6/",
    ),
    "商汤科技": Lead(
        "https://hr-jobs.sensetime.com/edu/position",
        "三维重建 计算机视觉 AI 算法",
        "https://www.zhipin.com/zhaopin/dbd4f8006ff9ba211nR8096_GQ~~/",
    ),
    "联影医疗": Lead(
        "https://united-imaging.zhiye.com/campus/jobs",
        "医疗影像",
        "https://www.zhipin.com/zhaopin/411439640e1f28511nd63Ni5FQ~~/",
    ),
    "小米": Lead(
        "https://hr.xiaomi.com/website/campus.html",
        "计算机视觉 算法",
        "https://m.zhipin.com/zhaopin/b3ef01eb1f1d60c51nRy39y4Eg~~/",
    ),
    "华为": Lead(
        "https://career.huawei.com/cn/campus-recruitment",
        "后端",
        "https://www.zhipin.com/zhaopin/cb32c2fa533969a133d92tS6/",
    ),
    "快手": Lead(
        "https://campus.kuaishou.cn/",
        "算法",
        "https://www.zhipin.com/zhaopin/4d733f715f6924d31nNy2dS4Eg~~/",
    ),
    "哔哩哔哩": Lead(
        "https://jobs.bilibili.com/campus",
        "AI 算法",
        "https://www.zhipin.com/zhaopin/67e265de60c805a91XR60tS0GQ~~/",
    ),
    "阿里巴巴": Lead(
        "https://talent.alibaba.com/campus",
        "算法",
        "https://m.zhipin.com/zhaopin/e820fb028e56ea1f1nV-0tW5Fw~~/",
    ),
}

ALIASES = {
    "商汤": "商汤科技",
    "联影": "联影医疗",
    "小米科技": "小米",
    "华为技术有限公司": "华为",
    "阿里巴巴集团": "阿里巴巴",
    "bilibili": "哔哩哔哩",
    "B站": "哔哩哔哩",
    "腾讯科技": "腾讯",
    "京东集团": "京东",
}
VERIFIED = {**PORTALS, **{name: lead.url for name, lead in LEADS.items()}}


def canonical(name):
    return ALIASES.get(name, name)


def same_portal(row, site, url):
    """One local identity per company or exact recruitment host, across entry paths."""
    return (
        canonical(row["site"]).casefold() == canonical(site).casefold()
        or urlsplit(row["url"]).hostname == urlsplit(url).hostname
    )


def evidence(name, url):
    lead = LEADS.get(name)
    if not lead or lead.url != url:
        return {}
    return dict(source=lead.source, directions=lead.directions, checked="2026-12-27")
