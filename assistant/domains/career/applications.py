"""Local resume facts, official job identity and conservative internship matching."""
import re
from datetime import date
from assistant.contracts.ports import Failure

SITES = {
    "商汤科技": "https://hr-jobs.sensetime.com/edu/position",
    "字节跳动": "https://jobs.bytedance.com/campus/position",
    "联影医疗": "https://united-imaging.zhiye.com/intern/jobs",
}
TOPICS = ("三维重建", "计算机视觉", "医疗影像", "算法", "AI", "后端")
KEYWORDS = (
    "三维重建",
    "三维",
    "重建",
    "3DGS",
    "3D",
    "视觉",
    "点云",
    "内窥镜",
    "影像",
    "多模态",
    "大模型",
    "Agent",
    "算法",
    "Python",
    "Java",
    "后端",
    "Redis",
    "MySQL",
    "深度学习",
    "PyTorch",
    "C++",
    "机器学习",
    "计算机",
    "视频",
    "图像",
    "医学",
)
FIELDS = ("姓名", "手机", "邮箱", "学校", "专业", "学历", "毕业时间", "每周出勤天数", "实习月数", "到岗时间")


def job_site(url):
    for company, base in SITES.items():
        pattern = (
            re.escape(base.removesuffix("jobs"))
            + r"detail\?jobAdId=[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
            if company == "联影医疗"
            else re.escape(base) + r"/\d{14,22}/detail"
        )
        if isinstance(url, str) and re.fullmatch(pattern, url):
            return company
    raise Failure("joburl")


def job_id(url):
    company = job_site(url)
    code = url.rsplit("=", 1)[1].lower() if company == "联影医疗" else url.split("/")[-2]
    return {"商汤科技": "sense", "字节跳动": "byte", "联影医疗": "united"}[company] + "-" + code


def parse_resume(text):
    lines = [v.strip() for v in text.splitlines() if v.strip()]

    def match(p):
        found = re.search(p, text, re.I)
        return found[1] if found else ""

    education = re.search(
        r"([\u4e00-\u9fff]{2,20}(?:大学|学院))\s*(?:[（(][^)\n）]*[)）])?\s*([\u4e00-\u9fff]{2,24})\s*[·| ]*\s*(硕士|博士|本科)\s*\d{4}[./-]\d{1,2}\s*[-至—]\s*(20\d{2}[./-]\d{1,2})",
        text,
    )
    school, major, degree, graduation = education.groups() if education else ("", "", "", "")
    name = match(r"姓名[：: ]+([\u4e00-\u9fff·]{2,10})")
    if (
        not name
        and lines
        and re.fullmatch(r"[\u4e00-\u9fff]{2,4}", lines[0])
        and "简历" not in lines[0]
    ):
        name = lines[0]
    values = (
        name,
        match(r"(?<!\d)(1[3-9]\d{9})(?!\d)"),
        match(r"([\w.+-]+@[\w.-]+\.[a-z]{2,})"),
        school,
        major,
        degree,
        graduation.replace("/", "-").replace(".", "-"),
        match(r"每周\s*([1-7])\s*天"),
        match(r"实习\s*(\d{1,2})\s*个月"),
        "",
    )
    return dict(zip(FIELDS, values)), [k for k in KEYWORDS if k.casefold() in text.casefold()]


def detail(url, text):
    company = job_site(url)
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    stop = next((i for i, l in enumerate(lines) if l in ("职位描述", "工作职责", "岗位职责", "职位职责")), None)
    if not stop or stop < 2 or "实习" not in "".join(lines[:stop]):
        raise Failure("jobpage")
    if company == "联影医疗":
        start = next(
            (i for i, line in enumerate(lines[:stop]) if re.search(r"\(J\d+\)", line)), None
        )
    else:
        start = next(
            (i + 1 for i, line in enumerate(lines[:stop]) if line in ("登录", "登录/注册")), None
        )
        if start is None:
            start = next(
                (
                    i
                    for i, line in enumerate(lines[:stop])
                    if re.search(r"实习|Intern", line, re.I) and "职位 ID" not in line
                ),
                None,
            )
    if start is None or start >= stop:
        raise Failure("jobpage")
    title = lines[start][:115]
    info = " · ".join(lines[start + 1 : stop])[:155]
    if "职位 ID" in title or not re.search(r"实习|Intern", title + info, re.I):
        raise Failure("jobpage")
    active = any(
        l in ("投递", "立即投递", "申请职位", "立即申请", "投递简历", "申请该职位") for l in lines
    ) and not re.search(r"岗位已关闭|职位已关闭|职位已下线|已停止招聘|已结束招聘|已过期|已截止|停止投递", text)
    return dict(
        company=company,
        job_id=job_id(url),
        title=title,
        info=info,
        url=url,
        description="\n".join(lines[stop:])[:4800],
        active=active,
        checked=date.today().isoformat(),
    )


def match_job(job, profile):
    fields = profile.get("fields", {})
    title = job["title"]
    text = title + " " + job["info"] + " " + job["description"]
    known = [k for k in profile.get("skills", []) if k.lower() in text.lower()]
    score = sum((4 if k.lower() in title.lower() else 1) for k in known)
    if "三维重建" in known or (
        "三维重建" in profile.get("skills", []) and re.search("空间智能|三维|3DGS", title)
    ):
        score += 6
    issues = []
    if not job["active"] or job["checked"] != date.today().isoformat():
        issues.append("需刷新并核实投递入口")
    years = re.findall(r"(?<!\d)(?:20)?(2\d)\s*届", text)
    year = fields.get("毕业时间", "")[:4]
    if year and years and year[-2:] not in years:
        issues.append("届别不匹配 · " + "/".join(sorted(set(years))) + " 届")
    if re.search(r"仅限博士|博士在读|博士研究生及以上|在读博士生", text) and fields.get("学历") != "博士":
        issues.append("核对博士要求")
    norm = text.translate(str.maketrans("一二三四五六七八九", "123456789"))
    for label, pattern in (
        ("每周出勤天数", r"每周[^\n。，]{0,10}?(\d)\s*天"),
        ("实习月数", r"(?:实习|至少|不少于)[^\n。，]{0,10}?(\d{1,2})\s*个?月"),
    ):
        found = re.search(pattern, norm)
        value = fields.get(label, "")
        if found and (not value.isdecimal() or int(found[1]) > int(value)):
            issues.append("核对" + label)
    conditions = [
        l[:190]
        for l in job["description"].splitlines()
        if re.search(r"毕业|届|在读|在校|每周|个月|到岗|博士|截止", l)
    ]
    return dict(job, skills=known, score=score, issues=issues, conditions=conditions[:5])
