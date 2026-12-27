"""Per-user local records. Browser authentication stays entirely on the website."""
import json
import os
import re
from uuid import uuid4
from urllib.parse import urlsplit
import win32crypt
from assistant.contracts.ports import Failure, string

PORTALS = {
    "BOSS 直聘": "https://www.zhipin.com/web/user/",
    "字节跳动": "https://jobs.bytedance.com/campus/",
    "腾讯": "https://join.qq.com/",
    "百度": "https://talent.baidu.com/",
    "京东": "https://campus.jd.com/",
}
METHODS = ("官网扫码", "手机号", "邮箱", "第三方登录", "其他")
STAGES = ("待筛选", "准备联系", "已沟通", "已投递", "笔试", "面试", "已录用", "已结束")


def portal(value):
    value = string(value, 260)
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?:/[\w./~-]*)?", value):
        raise Failure("portal")
    parts = urlsplit(value)
    host = parts.hostname or ""
    labels = host.split(".")
    if (
        len(labels) < 2
        or not re.fullmatch("[a-z]{2,24}", labels[-1])
        or labels[-1] in ("localhost", "local", "internal", "lan", "home")
        or any(
            not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", v) or v.startswith("xn--")
            for v in labels
        )
        or ".." in parts.path
        or "//" in parts.path
        or re.search(r"[\w-]{38,}", parts.path)
    ):
        raise Failure("portal")
    return "https://" + host + (parts.path or "/")


class Records:
    def __init__(self, folder, name):
        self.path = folder / (name + ".dpapi")
        self.name = name

    def read(self):
        if not self.path.exists():
            return []
        try:
            raw = win32crypt.CryptUnprotectData(self.path.read_bytes(), None, None, None, 1)[1]
            return json.loads(raw)
        except Exception:
            raise Failure("vault") from None

    def write(self, rows):
        tmp = self.path.with_suffix("." + uuid4().hex + ".tmp")
        try:
            content = json.dumps(rows, ensure_ascii=False).encode()
            tmp.write_bytes(win32crypt.CryptProtectData(content, self.name, None, None, None, 1))
            os.replace(tmp, self.path)
        except Exception:
            raise Failure("vault") from None
        finally:
            tmp.unlink(missing_ok=True)

    def change(self, rows, body, data):
        uid = body.get("id")
        old = next((r for r in rows if r["id"] == uid), None)
        if uid is not None:
            if not old or body.get("revision") != old["revision"]:
                raise Failure("conflict")
            rows.remove(old)
        if data is not None:
            rows.insert(0, dict(data, id=uid or uuid4().hex, revision=uuid4().hex))
        elif old is None:
            raise Failure("missing")
        self.write(rows)


class Accounts(Records):
    def __init__(self, folder):
        super().__init__(folder, "career-accounts")

    async def invoke(self, body):
        rows = self.read()
        op = body.get("op")
        if op == "copy":
            if body.get("confirmed") is not True:
                raise Failure("forbidden")
            entry = next(
                (
                    r
                    for r in rows
                    if r["id"] == body.get("id") and r["revision"] == body.get("revision")
                ),
                None,
            )
            if not entry:
                raise Failure("conflict")
            return {"result": {"identifier": entry["identifier"]}}
        if op == "save":
            site = string(body.get("site"), 40)
            url = portal(body.get("url"))
            if site in PORTALS and url != PORTALS[site]:
                raise Failure("portal")
            alias = string(body.get("alias"), 36)
            if re.search(r"@|\d{7,}", alias + site):
                raise Failure("invalid")
            method = body.get("method")
            if method not in METHODS:
                raise Failure("invalid")
            identifier = body.get("identifier", "")
            if identifier is None and body.get("id"):
                identifier = next((r["identifier"] for r in rows if r["id"] == body["id"]), "")
            if (
                not isinstance(identifier, str)
                or len(identifier) > 120
                or (
                    identifier
                    and not re.fullmatch(
                        r"(?:\+?[0-9]{7,15}|[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,})", identifier
                    )
                )
            ):
                raise Failure("identifier")
            if any(
                r["id"] != body.get("id")
                and r["url"] == url
                and (r["alias"] == alias or (identifier and identifier == r["identifier"]))
                for r in rows
            ):
                raise Failure("duplicate")
            self.change(
                rows,
                body,
                dict(site=site, url=url, alias=alias, identifier=identifier, method=method),
            )
        elif op == "remove":
            if body.get("confirmed") is not True:
                raise Failure("forbidden")
            self.change(rows, body, None)
        elif op != "list":
            raise Failure("invalid")
        for row in rows:
            value = row.pop("identifier")
            row["masked"] = (
                value[:1] + "***@" + value.split("@")[1]
                if "@" in value
                else "•••• " + value[-4:]
                if value
                else ""
            )
        return {"result": dict(rows=rows, portals=PORTALS, methods=METHODS)}


class Board(Records):
    def __init__(self, folder):
        super().__init__(folder, "career-applications")

    async def invoke(self, body):
        rows = self.read()
        op = body.get("op")
        if op == "save":
            role = string(body.get("role"), 100)
            company = string(body.get("company"), 60)
            stage = body.get("stage")
            note = body.get("note", "")
            if stage not in STAGES or not isinstance(note, str) or len(note) > 240:
                raise Failure("invalid")
            if any(
                r["id"] != body.get("id")
                and (r["company"].casefold(), r["role"].casefold())
                == (company.casefold(), role.casefold())
                for r in rows
            ):
                raise Failure("duplicate")
            self.change(rows, body, dict(company=company, role=role, stage=stage, note=note))
        elif op == "remove":
            if body.get("confirmed") is not True:
                raise Failure("forbidden")
            self.change(rows, body, None)
        elif op != "list":
            raise Failure("invalid")
        return {"result": dict(rows=rows, stages=STAGES)}
