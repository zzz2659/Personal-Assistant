"""Per-job local drafts and one-use approval for each external operation."""
import asyncio
import base64
import re
import time
from uuid import uuid4
from assistant.adapters.application_window import Window
from assistant.adapters.documents.career import extract
from assistant.adapters.internships import discover
from assistant.adapters.storage.career_tools import Records, Accounts, Board
from assistant.domains.career.applications import (
    FIELDS,
    TOPICS,
    SITES,
    job_site,
    match_job,
    parse_resume,
)
from assistant.contracts.ports import Failure, string
from assistant.domains.career.portals import VERIFIED


class Applications:
    def __init__(self, folder):
        self.folder = folder
        self.resume = Records(folder, "career-apply-resume")
        self.jobs = Records(folder, "career-openings")
        self.history = Records(folder, "career-sent")
        self.accounts = Accounts(folder)
        self.board = Board(folder)
        self.window = Window()
        self.active = None
        self.ticket = None
        self.lock = asyncio.Lock()
        self.search_lock = asyncio.Lock()

    def profile(self):
        return next(iter(self.resume.read()), {})

    async def upload(self, data):
        if (
            not isinstance(data, dict)
            or set(data) != {"filename", "data", "confirmed"}
            or data["confirmed"] is not True
        ):
            raise Failure("forbidden")
        if self.active or self.lock.locked():
            raise Failure("busy")
        filename = string(data["filename"], 110)
        if not re.fullmatch(r"[\w ()（）.-]+\.pdf", filename, re.I):
            raise Failure("document")
        async with self.lock:
            pdf = dict(format="pdf", data=data["data"])
            result = await asyncio.to_thread(extract, pdf, private=True)
            fields, skills = parse_resume(result["text"])
            self.resume.write(
                [
                    dict(
                        filename=filename,
                        data=data["data"],
                        revision=uuid4().hex,
                        fields=fields,
                        skills=skills,
                    )
                ]
            )
        return {"ok": True}

    def display(self):
        profile = self.profile()
        rows = []
        history = {r["url"]: r["state"] for r in self.history.read()}
        for job in self.jobs.read():
            row = match_job(job, profile)
            row["state"] = history.get(job["url"], "")
            rows.append(row)
        rows.sort(key=lambda r: (bool(r["state"]), bool(r["issues"]), -r["score"]))
        accounts = [
            dict(id=a["id"], alias=a["alias"], site=a["site"])
            for a in self.accounts.read()
            if a["site"] in SITES
        ]
        return dict(
            profile={k: v for k, v in profile.items() if k != "data"},
            rows=rows,
            accounts=accounts,
            topics=TOPICS,
            active=self.active and self.active["url"],
        )

    async def close(self):
        self.ticket = None
        self.active = None
        await self.window.close()

    async def invoke(self, body):
        op = body.get("op")
        try:
            if op == "search":
                if self.search_lock.locked() or self.lock.locked() or self.active:
                    raise Failure("busy")
                async with self.search_lock:
                    rows, warnings = await discover(body.get("term", "综合推荐"), body.get("url", ""))
                    if self.active:
                        raise Failure("busy")
                    old = self.jobs.read()
                    new = {r["url"]: r for r in rows}
                    saved = list(new.values())
                    for r in old:
                        if r["url"] not in new:
                            if body.get("term", "综合推荐") == "综合推荐" and not body.get("url"):
                                r["active"] = False
                            saved.append(r)
                    self.jobs.write(saved[:100])
                    return dict(result=dict(self.display(), found=len(new), warnings=warnings))
            if self.lock.locked():
                raise Failure("busy")
            async with self.lock:
                return dict(result=await self.handle(body, op))
        except Failure:
            raise
        except Exception:
            raise Failure("applyerror") from None

    async def handle(self, b, op):
        if op == "list":
            return self.display()
        if op == "close":
            await self.close()
            return self.display()
        profile = self.profile()
        if not profile or profile["revision"] != b.get("revision"):
            raise Failure("conflict")
        if op == "save":
            fields = b.get("fields")
            if self.active or not isinstance(fields, dict) or set(fields) != set(FIELDS):
                raise Failure("invalid")
            if any(
                not isinstance(v, str) or len(v) > 80 or re.search(r"[\r\n\x00]", v)
                for v in fields.values()
            ):
                raise Failure("invalid")
            for key, pattern in (
                ("每周出勤天数", "[1-7]"),
                ("实习月数", r"[1-9]\d?"),
                ("毕业时间", r"20\d\d-(?:0[1-9]|1[0-2])"),
            ):
                if fields[key] and not re.fullmatch(pattern, fields[key]):
                    raise Failure("invalid")
            profile.update(fields=fields, revision=uuid4().hex)
            self.resume.write([profile])
            return self.display()
        url = b.get("url")
        site = job_site(url)
        job = next((r for r in self.jobs.read() if r["url"] == url), None)
        if not job or job["company"] != site or match_job(job, profile)["issues"]:
            raise Failure("jobpage")
        if any(r["url"] == url for r in self.history.read()):
            raise Failure("sent")
        if op == "start":
            if self.active or self.search_lock.locked():
                raise Failure("busy")
            if not all(profile["fields"][k] for k in ("姓名", "手机", "邮箱", "毕业时间")):
                raise Failure("incomplete")
            accounts = self.accounts.read()
            candidates = [r for r in accounts if r["site"] == site]
            selected = next((a for a in candidates if a["id"] == b.get("account")), None)
            if candidates and not selected:
                raise Failure("conflict")
            if not selected:
                selected = dict(
                    site=site,
                    url=VERIFIED[site],
                    alias="网申",
                    identifier="",
                    method="官网验证",
                    id=uuid4().hex,
                    revision=uuid4().hex,
                )
                self.accounts.write([selected, *accounts])
            await self.window.start(self.folder, selected["id"], job)
            self.active = dict(
                url=url,
                account=selected["id"],
                alias=selected["alias"],
                revision=profile["revision"],
            )
            return self.display()
        if (
            not self.active
            or self.active["url"] != url
            or self.active["revision"] != profile["revision"]
        ):
            raise Failure("conflict")
        if not any(
            a["id"] == self.active["account"] and a["alias"] == self.active["alias"]
            for a in self.accounts.read()
        ):
            raise Failure("conflict")
        if op == "preview":
            self.ticket = None
            snap = await self.window.inspect(job, profile)
            mode = "fill" if snap["plan"] else "submit" if snap["ready"] else "manual"
            token = uuid4().hex
            self.ticket = (token, time.monotonic() + 180, mode, snap)
            return dict(
                mode=mode,
                ticket=token,
                alias=self.active["alias"],
                **{k: v for k, v in snap.items() if k != "binding"}
            )
        if op not in ("fill", "submit") or b.get("confirmed") is not True:
            raise Failure("forbidden")
        ticket, self.ticket = self.ticket, None
        if (
            not ticket
            or ticket[0] != b.get("ticket")
            or ticket[1] < time.monotonic()
            or ticket[2] != op
        ):
            raise Failure("expired")
        snap = await self.window.inspect(job, profile)
        if snap != ticket[3]:
            raise Failure("changedform")
        if op == "fill":
            await self.window.fill(
                job, profile, snap, base64.b64decode(profile["data"], validate=True)
            )
            return dict(state="已执行填写，请在官网核对")
        if not snap["ready"]:
            raise Failure("form")
        # Persist the uncertain state BEFORE the click. A timeout or process exit must not trigger a retry.
        history = self.history.read()
        record = dict(url=url, state="待核实", company=site, title=job["title"])
        self.history.write([record, *history])
        try:
            if await self.window.submit(job, snap):
                record["state"] = "已投递"
                self.history.write([record, *history])
                try:
                    await self.board.invoke(
                        dict(
                            op="save", company=site, role=job["title"][:100], stage="已投递", note=url
                        )
                    )
                except Failure:
                    pass
        except Exception:
            pass
        return dict(state=record["state"])
