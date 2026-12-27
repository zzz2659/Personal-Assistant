"""Per-user local records. Browser authentication stays entirely on the website."""
import json
import os
import re
from uuid import uuid4
from urllib.parse import urlsplit
import win32crypt
from assistant.contracts.ports import Failure, string

from assistant.domains.career.portals import (
    PORTALS,
    VERIFIED,
    canonical,
    evidence,
    DIRECTIONS,
    LEADS,
)
from assistant.adapters.career_edge import open_window

METHODS = ("官网扫码", "手机号", "邮箱", "第三方登录", "其他", "官网验证")
STAGES = ("待筛选", "准备联系", "已沟通", "已投递", "笔试", "面试", "已录用", "已结束")


def portal(value):
    value = string(value, 260)
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?:/[\w./~-]*)?(?:#/[\w./~-]*)?", value):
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
        or ".." in parts.fragment
        or "//" in parts.fragment
        or re.search(r"[\w-]{38,}", parts.fragment)
        or ".." in parts.path
        or "//" in parts.path
        or re.search(r"[\w-]{38,}", parts.path)
    ):
        raise Failure("portal")
    return (
        "https://" + host + (parts.path or "/") + ("#" + parts.fragment if parts.fragment else "")
    )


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


def site_name(value):
    name = string(value, 40)
    if name in ("其他公司", "__proto__", "constructor", "prototype") or re.search(
        r"@|\d{7,}|[\x00-\x1f]|[\\/:]|sk-", name, re.I
    ):
        raise Failure("invalid")
    return name


def check_destination(site, url, portals):
    expected = VERIFIED.get(canonical(site), portals.get(site))
    if expected and url != expected:
        raise Failure("portal")


class Sites(Records):
    def __init__(self, folder):
        super().__init__(folder, "career-sites")

    def update(self, body, sites, accounts):
        op = body["op"]
        if body.get("confirmed") is not True:
            raise Failure("forbidden")
        urls = {**PORTALS, **{r["site"]: r["url"] for r in sites}}
        if op == "collect":
            names = body.get("companies")
            if not isinstance(names, list) or not 1 <= len(names) <= 100:
                raise Failure("invalid")
            added, existing, pending = [], [], []
            for name in dict.fromkeys(canonical(site_name(n)) for n in names):
                url = VERIFIED.get(name)
                if name in urls and (not url or url == urls[name]):
                    existing.append(name)
                elif (
                    not url
                    or name in urls
                    or any(a["site"] == name and a["url"] != url for a in accounts)
                ):
                    pending.append(name)
                elif url in urls.values():
                    existing.append(name)
                else:
                    sites.append(
                        dict(site=name, url=portal(url), id=uuid4().hex, revision=uuid4().hex)
                    )
                    urls[name] = url
                    added.append(name)
            if added:
                self.write(sites)
            return dict(added=added, existing=existing, pending=pending)
        uid = body.get("id")
        old = next((r for r in sites if r["id"] == uid), None)
        if old and any(a["url"] == old["url"] or a["site"] == old["site"] for a in accounts):
            raise Failure("linked")
        if op == "dropSite":
            self.change(sites, body, None)
        else:
            site = site_name(body.get("site"))
            url = portal(body.get("url"))
            check_destination(site, url, PORTALS)
            if (
                site in PORTALS
                or url in PORTALS.values()
                or any(
                    r["id"] != uid and (r["site"].casefold() == site.casefold() or r["url"] == url)
                    for r in sites
                )
            ):
                raise Failure("duplicate")
            if any(a["site"] == site and a["url"] != url for a in accounts):
                raise Failure("linked")
            self.change(sites, body, dict(site=site, url=url))
        return {}


class Accounts(Records):
    def __init__(self, folder):
        super().__init__(folder, "career-accounts")
        self.sites = Sites(folder)

    def launch(self, body, rows, portals):
        if body.get("confirmed") is not True:
            raise Failure("forbidden")
        if "id" in body:
            account = next(
                (
                    r
                    for r in rows
                    if r["id"] == body["id"] and r["revision"] == body.get("revision")
                ),
                None,
            )
            if not account:
                raise Failure("conflict")
            open_window(self.path.parent, account["id"], portal(account["url"]))
            return
        site = site_name(body.get("site"))
        url = portals.get(site)
        if (
            not url
            or body.get("url") != url
            or any(r["url"] == url or r["site"] == site for r in rows)
        ):
            raise Failure("conflict")
        check_destination(site, url, portals)
        account = dict(
            site=site,
            url=portal(url),
            alias="个人求职",
            method="官网验证",
            identifier="",
            id=uuid4().hex,
            revision=uuid4().hex,
        )
        open_window(self.path.parent, account["id"], account["url"])
        rows.insert(0, account)
        self.write(rows)

    async def invoke(self, body):
        rows = self.read()
        sites = self.sites.read()
        portals = {**PORTALS, **{r["site"]: r["url"] for r in sites}}
        report = {}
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
        if op in ("saveSite", "dropSite", "collect"):
            report = self.sites.update(body, sites, rows)
            portals = {**PORTALS, **{r["site"]: r["url"] for r in sites}}
        elif op == "launch":
            self.launch(body, rows, portals)
        elif op == "save":
            site = site_name(body.get("site"))
            url = portal(body.get("url"))
            old = next((r for r in rows if r["id"] == body.get("id")), None)
            if old and (old["site"], old["url"]) != (site, url):
                raise Failure("linked")
            if not old:
                check_destination(site, url, portals)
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
        return {
            "result": dict(
                rows=rows,
                portals=portals,
                methods=METHODS,
                sites=[dict(r, **evidence(r["site"], r["url"])) for r in sites],
                report=report,
                directions=DIRECTIONS,
                leads={n: lead.directions for n, lead in LEADS.items()},
            )
        }


class Board(Records):
    def __init__(self, folder):
        super().__init__(folder, "career-applications")

    async def invoke(self, body):
        from assistant.domains.career.applications import job_id, job_site

        rows = self.read()
        for r in rows:
            if "job_id" not in r:
                try:
                    if job_site(r["note"]) == r["company"]:
                        r["job_id"] = job_id(r["note"])
                except Failure:
                    pass
        op = body.get("op")
        if op == "save":
            role = string(body.get("role"), 100)
            company = string(body.get("company"), 60)
            stage = body.get("stage")
            note = body.get("note", "")
            if stage not in STAGES or not isinstance(note, str) or len(note) > 240:
                raise Failure("invalid")
            previous = next((r for r in rows if r["id"] == body.get("id")), {})
            key = previous.get("job_id")
            if body.get("job_id"):
                if job_site(note) != company or job_id(note) != body["job_id"]:
                    raise Failure("invalid")
                key = body["job_id"]
            if key and previous and (company != previous["company"] or role != previous["role"]):
                raise Failure("linked")
            if any(
                r["id"] != body.get("id")
                and (not key or not r.get("job_id") or key == r["job_id"])
                and (r["company"].casefold(), r["role"].casefold())
                == (company.casefold(), role.casefold())
                for r in rows
            ):
                raise Failure("duplicate")
            self.change(
                rows, body, dict(company=company, role=role, stage=stage, note=note, job_id=key)
            )
        elif op == "remove":
            if body.get("confirmed") is not True:
                raise Failure("forbidden")
            self.change(rows, body, None)
        elif op != "list":
            raise Failure("invalid")
        return {"result": dict(rows=rows, stages=STAGES)}
