"""One application form. Historical snippets never become extra résumé versions."""
import re
from datetime import date
from uuid import uuid4

from assistant.contracts.ports import Failure
from assistant.domains.career.applications import FIELDS, parse_resume

SCHEMA = {
    "基本信息": ("姓名", "性别", "手机", "邮箱", "所在城市", "出生日期"),
    "求职意向": ("意向岗位", "意向城市", "到岗时间", "每周出勤天数", "实习月数"),
    "教育经历": ("学校", "学历", "专业", "入学时间", "毕业时间", "成绩", "经历描述"),
    "实习经历": ("公司", "职位", "开始时间", "结束时间", "工作内容", "工作成果"),
    "项目经历": ("项目名称", "项目角色", "开始时间", "结束时间", "项目介绍", "个人职责", "技术栈", "难点与解决方案", "项目成果"),
    "科研成果": ("成果名称", "作者与分工", "发表时间", "成果描述"),
    "荣誉奖项": ("奖项名称", "获奖时间", "颁发单位", "奖项描述"),
    "语言与证书": ("证书或语言", "取得时间", "等级或成绩"),
    "专业技能": ("专业技能",),
    "自我评价": ("自我评价",),
}
SINGLE = ("基本信息", "求职意向", "专业技能", "自我评价")
LONG = (
    "经历描述",
    "工作内容",
    "工作成果",
    "项目介绍",
    "个人职责",
    "技术栈",
    "难点与解决方案",
    "项目成果",
    "成果描述",
    "奖项描述",
    "专业技能",
    "自我评价",
)
IDENTITY = {"教育经历": ("学校", "学历"), "实习经历": ("公司", "职位", "开始时间"), "荣誉奖项": ("奖项名称", "获奖时间")}
PATTERNS = {"毕业时间": r"20\d\d-(?:0[1-9]|1[0-2])", "每周出勤天数": "[1-7]", "实习月数": r"[1-9]\d?"}


def identity(group, fields):
    keys = () if group in SINGLE else IDENTITY.get(group, SCHEMA[group][:1])
    return (group, *(re.sub(r"\s+", "", fields.get(k, "")).casefold() for k in keys))


def make_row(group, fields, version, uid=None):
    if not isinstance(group, str) or group not in SCHEMA or not isinstance(fields, dict):
        raise Failure("invalid")
    values = {}
    for k, v in fields.items():
        if k not in SCHEMA[group] or not isinstance(v, str) or "\0" in v:
            raise Failure("invalid")
        v = v.strip()
        if not v:
            continue
        if len(v) > (4000 if k in LONG else 80) or (k not in LONG and re.search(r"[\r\n]", v)):
            raise Failure("invalid")
        if k in PATTERNS and not re.fullmatch(PATTERNS[k], v):
            raise Failure("invalid")
        values[k] = v
    keys = SCHEMA[group]
    if not values or (group not in SINGLE and not values.get(keys[0])):
        raise Failure("invalid")
    title = (
        group
        if group in SINGLE
        else " · ".join(values[k] for k in IDENTITY.get(group, keys[:1]) if k in values)
    )
    text = "\n".join((k + "：" if len(keys) > 1 else "") + values[k] for k in keys if k in values)
    return dict(
        id=uid or uuid4().hex,
        revision=uuid4().hex,
        group=group,
        title=title,
        fields=values,
        text=text,
        updated=date.today().isoformat(),
        resume=version,
    )


def education(text, degree=""):
    fields, _ = parse_resume(text)
    school = re.search(r"([\u4e00-\u9fff]{2,20}(?:大学|学院))", text)
    years = re.findall(r"((?:19|20)\d\d)[./年-](1[012]|0?[1-9])(?!\d)", text)
    level = re.search("本科|硕士|博士|专科", text)
    values = {k: fields[k] for k in ("学校", "学历", "专业", "毕业时间") if fields[k]}
    if school:
        values.setdefault("学校", school[1])
    if level or degree:
        values.setdefault("学历", degree or level[0])
    if len(years) == 2:
        for k, (y, m) in zip(("入学时间", "毕业时间"), years):
            values[k] = y + "-" + m.zfill(2)
    return values


def from_form(fields):
    return {
        g: {k: fields[k] for k in SCHEMA[g] if fields.get(k) and k in FIELDS}
        for g in ("基本信息", "求职意向", "教育经历")
    }


def current_education(rows):
    return max(
        (r for r in rows if r["group"] == "教育经历"),
        key=lambda r: r["fields"].get("毕业时间", ""),
        default=None,
    )


def form(rows):
    current = current_education(rows)
    fields = dict.fromkeys(FIELDS, "")
    for row in rows:
        if row["group"] in ("基本信息", "求职意向") or row is current:
            fields.update({k: v for k, v in row["fields"].items() if k in fields})
    return fields


def migrate(old, pdf):
    version = pdf.get("revision", "")
    groups = from_form(pdf.get("fields", {}))
    projects, schools, review, used = {}, [], [], []
    accepted = {
        ("个人总结", "通用 · 网申自我评价"): ("自我评价", "自我评价"),
        ("专业技能", "技术关键词 · 通用"): ("专业技能", "专业技能"),
        ("基本信息", "姓名"): ("基本信息", "姓名"),
        ("基本信息", "到岗时间"): ("求职意向", "到岗时间"),
        ("基本信息", "求职意向"): ("求职意向", "意向岗位"),
    }
    aliases = {"技术关键词": "技术栈", "技术难点与解决方案": "难点与解决方案"}
    for r in old:
        group, title, value = r["group"], r["title"], r["text"].strip()
        prefix, sep, label = title.partition(" · ")
        if r.get("resume", "") != version:
            review.append(r)
            continue
        if (group, title) in accepted:
            g, key = accepted[group, title]
            target = groups.setdefault(g, {})
        elif group == "项目经历":
            key = aliases.get(label, label) if sep else "项目介绍"
            if key not in SCHEMA[group]:
                review.append(r)
                continue
            target = projects.setdefault(prefix, {})
        elif group == "教育经历" and prefix in ("本科", "硕士", "博士", "专科"):
            target = education(value, prefix)
            if not target.get("学校"):
                review.append(r)
                continue
            schools.append(target)
            key = "经历描述"
        else:
            review.append(r)
            continue
        if (key in target and target[key] != value) or (
            key not in LONG and (len(value) > 80 or "\n" in value or "\r" in value)
        ):
            review.append(r)
            continue
        target[key] = value
        used.append((target, r))
    if not groups.get("专业技能") and pdf.get("skills"):
        groups["专业技能"] = {"专业技能": "、".join(pdf["skills"])}
    rows = []
    seen = set()

    def add(group, fields):
        if not fields:
            return
        try:
            row = make_row(group, fields, version)
            key = identity(group, fields)
            if key in seen:
                raise Failure("duplicate")
            seen.add(key)
            row["legacy"] = [r["id"] for target, r in used if target is fields]
            rows.append(row)
        except Failure:
            review.extend(r for target, r in used if target is fields)

    main = groups.pop("教育经历")
    for school in schools:
        if main and identity("教育经历", main) == identity("教育经历", school):
            school.update(main)
            main = {}
        add("教育经历", school)
    add("教育经历", main)
    for name, project in projects.items():
        project.setdefault("项目名称", name)
        add("项目经历", project)
    for group, fields in groups.items():
        add(group, fields)
    return dict(rows=rows, review=review, revision="")


def candidates(text, rows):
    """Only explicit fields and recognisable education lines. The user reviews every merge."""
    fields, skills = parse_resume(text)
    initial = from_form(fields)
    initial.pop("教育经历")
    parts = list(initial.items())
    block = None
    for line in text.splitlines():
        if re.search("大学|学院", line) and re.search("本科|硕士|博士|专科", line):
            parts.append(("教育经历", education(line)))
        match = re.match(r"^\s*([^：:\s]{2,10})\s*[：:]\s*(.+)$", line)
        if not match:
            continue
        key, value = match.groups()
        key = {"项目": "项目名称", "技能": "专业技能", "求职意向": "意向岗位"}.get(key, key)
        if block and key in SCHEMA[block[0]][1:] and key not in block[1]:
            block[1][key] = value
            continue
        for group, keys in SCHEMA.items():
            if group in initial and key in keys:
                initial[group][key] = value
                break
            if key == keys[0]:
                block = (group, {key: value})
                parts.append(block)
                break
    if skills and not any(g == "专业技能" for g, _ in parts):
        parts.append(("专业技能", {"专业技能": "、".join(skills)}))
    result = []
    for group, values in parts:
        if not values:
            continue
        try:
            values = make_row(group, values, "")["fields"]
        except Failure:
            continue
        current = next(
            (r for r in rows if identity(group, values) == identity(r["group"], r["fields"])), None
        )
        before = current["fields"] if current else {}
        changes = {k: v for k, v in values.items() if before.get(k) != v}
        if changes:
            result.append(
                dict(
                    group=group,
                    fields=values,
                    changes=changes,
                    before=before,
                    id=current["id"] if current else "",
                )
            )
    return result
