"""Local matching for visible BOSS vacancies. No model calls or network access."""
import re
from datetime import date
from unicodedata import normalize
from assistant.contracts.ports import Failure, integer
from assistant.domains.career.evidence import SKILLS

DEFAULT = dict(
    terms="Java 后端、AI 应用开发、Agent 开发",
    city="",
    year=2028,
    facts="",
    limit=50,
    at="09:00",
    enabled=True,
)


def terms(value):
    return list(dict.fromkeys(t.strip() for t in re.split("[、,，\n]", value) if t.strip()))


def preferences(data):
    if not isinstance(data, dict) or data.keys() != DEFAULT.keys():
        raise Failure("invalid")
    out = dict(data)
    for key, limit in (("terms", 100), ("city", 60), ("facts", 12000), ("at", 5)):
        if not isinstance(out[key], str) or len(out[key]) > limit:
            raise Failure("invalid")
        out[key] = out[key].strip()
    if (
        type(out["enabled"]) is not bool
        or not 1 <= len(terms(out["terms"])) <= 5
        or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", out["at"])
    ):
        raise Failure("invalid")
    integer(out["limit"], 1, 50)
    integer(out["year"], 2020, 2100)
    return out


def skills(text):
    return {k for k in SKILLS if re.search(r"(?<![a-z])" + re.escape(k) + r"(?![a-z])", text, re.I)}


def key(row):
    return tuple(
        re.sub(r"\s+", "", normalize("NFKC", row[k])).casefold() for k in ("company", "title")
    )


def recent(row, today):
    # Older records have the recommendation day only. Never expire an uncertain send.
    if row["status"] not in ("sent", "reply", "observed"):
        return True
    try:
        when = date.fromisoformat(row.get("contacted_on") or row["day"])
        return (date.fromisoformat(today) - when).days < 30
    except (ValueError, TypeError, KeyError):
        return True


def contacted(card):
    return bool(re.search("继续沟通|已沟通|已打招呼", card["detail"]))


def observed(cards, previous, today):
    records = {r["id"]: r for r in previous if recent(r, today)}
    for c in cards:
        if contacted(c):
            records[c["id"]] = dict(
                id=c["id"],
                company=c["company"],
                title=c["title"],
                status="observed",
                recruiter="",
                contacted_on=today,
            )
    return list(records.values())


def visible_rows(state, today):
    history = [
        r
        for r in [*state["rows"], *state.get("observed", [])]
        if r["status"] != "new" and recent(r, today)
    ]
    ids = {r["id"] for r in history}
    titles = {key(r) for r in history}
    return [
        r
        for r in state["rows"]
        if r["status"] != "new"
        or (r["day"] == today and r["id"] not in ids and key(r) not in titles)
    ]


def shortlist(cards, prefs, history, board, today=None):
    if today:
        history = [r for r in history if recent(r, today)]
    used = {key(r) for r in history}
    used.update(
        key(dict(company=b["company"], title=b["role"]))
        for b in board
        if b["stage"] not in ("待筛选", "准备联系")
    )
    ids = {r["id"] for r in history}
    contacts = {
        (r["company"], r["recruiter"])
        for r in history
        if r["recruiter"] and r["status"] != "ignored"
    }
    cities = terms(prefs["city"])
    mine = skills(prefs["facts"])
    groups = [
        re.findall(r"[a-zA-Z+#]+|[\u4e00-\u9fff]+", t.casefold()) for t in terms(prefs["terms"])
    ]
    results = []
    for card in cards:
        text = card["title"] + " " + card["detail"]
        if (
            not re.fullmatch(r"[A-Za-z0-9_-]{5,100}", card["id"])
            or not card["company"]
            or not card["title"]
            or card["id"] in ids
            or key(card) in used
            or "实习" not in text
            or contacted(card)
            or re.search("职位关闭|已下线|停止招聘|不招实习", text)
            or (cities and "全国" not in cities and not any(c in card["city"] for c in cities))
        ):
            continue
        years = re.findall(r"(?<!\d)(?:20)?(\d\d)\s*届", text)
        if years and str(prefs["year"])[2:] not in years and not re.search(r"不限届|届别不限", text):
            continue

        def hit(word):
            return (
                re.search(r"(?<![a-z])" + re.escape(word) + r"(?![a-z])", text, re.I)
                if word.isascii()
                else word in text
            )

        matches = [g for g in groups if g and all(hit(w) for w in g)]
        # Titles often omit “开发” or “后端”, but a generic “开发” alone is insufficient.
        primary = [g[0] for g in groups if g and g[0] not in ("开发", "实习") and hit(g[0])]
        if not matches and not primary:
            continue
        common = sorted(mine & skills(text))
        score = 50 + (20 if matches else 0) + (5 if years else 0) + min(25, len(common) * 5)
        reason = ["方向匹配" if matches else "部分关键词匹配", "届别匹配" if years else "届别待核实"]
        if common:
            reason.append("简历交集 " + "、".join(common[:6]))
        intro = "我对" + "、".join(common[:3]) + "相关工作很感兴趣，" if common else ""
        draft = f"您好，关注到贵公司的{card['title']}岗位，{intro}想进一步了解实习内容和到岗要求，方便沟通吗？"
        results.append(dict(card, score=score, reason=" · ".join(reason), draft=draft))
    ranked = []
    for r in sorted(results, key=lambda x: -x["score"]):
        person = (r["company"], r["recruiter"])
        if r["id"] not in ids and key(r) not in used and person not in contacts:
            if r["recruiter"]:
                contacts.add(person)
            ranked.append(r)
            used.add(key(r))
            ids.add(r["id"])
    return ranked
