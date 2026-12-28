"""Per-job local drafts and one-use approval for each external operation."""
import asyncio
import base64
import re
import time
from uuid import uuid4
from assistant.domains.career.applications import (
    FIELDS,
    TOPICS,
    SITES,
    job_site,
    job_id,
    match_job,
    parse_resume,
)
from assistant.domains.career.dossier import candidates
from assistant.contracts.ports import Failure, string
from assistant.domains.career.portals import VERIFIED, same_portal


class Applications:
    def __init__(self, services):
        self.services = services
        self.resume, self.jobs, self.history = services.resume, services.jobs, services.history
        self.accounts, self.board, self.window = services.accounts, services.board, services.window
        self.active = None
        self.ticket = None
        self.lock = asyncio.Lock()
        self.search_lock = asyncio.Lock()

        self.library = None
        self.pending_import = None

    def profile(self):
        return self.library.application() if self.library else self.raw_profile()

    def raw_profile(self):
        return next(iter(self.resume.read()), {})

    async def review_import(self, data):
        if not self.library or self.active or self.lock.locked():
            raise Failure("busy")
        async with self.lock:
            if set(data) == {"preview", "filename", "data"} and data["preview"] is True:
                self.pending_import = None
                name = string(data["filename"], 110)
                if not re.fullmatch(r"[\w ()（）.-]+\.(pdf|txt|md|docx)", name, re.I):
                    raise Failure("document")
                fmt = name.rsplit(".", 1)[1].lower()
                result = await asyncio.to_thread(
                    self.services.parse, dict(format=fmt, data=data["data"])
                )
                state = self.library.load()
                options = candidates(result["text"], state["rows"])
                ticket = uuid4().hex
                pdf = (
                    dict(filename=name, data=data["data"], revision=uuid4().hex)
                    if fmt == "pdf"
                    else None
                )
                self.pending_import = (ticket, self.library.baseline(state), options, pdf)
                asyncio.get_running_loop().call_later(600, self.expire_import, ticket)
                return dict(ticket=ticket, options=options, pdf=bool(pdf))
            pending = self.pending_import
            if not pending or data.get("ticket") != pending[0]:
                raise Failure("expired")
            if set(data) == {"ticket", "cancel"} and data["cancel"] is True:
                self.pending_import = None
                return dict(ok=True)
            if (
                set(data) != {"ticket", "confirmed", "selected", "attach"}
                or data["confirmed"] is not True
            ):
                raise Failure("forbidden")
            _, baseline, options, pdf = pending
            state = self.library.load()
            if baseline != self.library.baseline(state):
                raise Failure("conflict")
            picks = data["selected"]
            if (
                type(data["attach"]) is not bool
                or (data["attach"] and not pdf)
                or not isinstance(picks, list)
                or not (picks or data["attach"])
                or any(type(i) is not int or not 0 <= i < len(options) for i in picks)
                or len(picks) != len(set(picks))
            ):
                raise Failure("invalid")
            chosen = [options[i] for i in picks]
            ids = [i["id"] for i in chosen if i["id"]]
            if len(ids) != len(set(ids)):
                raise Failure("duplicate")
            self.library.import_rows(state, chosen, pdf if data["attach"] else None)
            self.pending_import = None
            return dict(ok=True)

    def expire_import(self, ticket):
        if self.pending_import and self.pending_import[0] == ticket:
            self.pending_import = None

    async def upload(self, data):
        if isinstance(data, dict) and ("preview" in data or "ticket" in data):
            return await self.review_import(data)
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
            result = await asyncio.to_thread(self.services.parse, pdf)
            fields, skills = parse_resume(result["text"])
            if self.library:
                state = self.library.load()
                options = candidates(result["text"], state["rows"]) if not state["rows"] else []
                self.library.import_rows(
                    state, options, dict(filename=filename, data=data["data"], revision=uuid4().hex)
                )
                return {"ok": True}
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

    def opening(self, uid):
        for job in self.jobs.read():
            if job_id(job["url"]) == uid:
                return dict(
                    job_id=uid,
                    title=job["title"][:80],
                    text=job["description"],
                    company=job["company"],
                )
        raise Failure("missing")

    def display(self):
        profile = self.profile()
        rows = []
        history = {job_id(r["url"]): r["state"] for r in self.history.read()}
        for job in self.jobs.read():
            row = match_job(job, profile)
            row["job_id"] = job_id(job["url"])
            row["state"] = history.get(row["job_id"], "")
            rows.append(row)
        rows.sort(key=lambda r: (bool(r["state"]), bool(r["issues"]), -r["score"]))
        accounts = [
            dict(id=a["id"], alias=a["alias"], site=a["site"])
            for a in self.accounts.read()
            if a["site"] in SITES
        ]
        return dict(
            profile={
                k: profile[k] for k in ("filename", "fields", "skills", "revision") if k in profile
            },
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
                    rows, warnings = await self.services.search(
                        body.get("term", "综合推荐"), body.get("url", "")
                    )
                    if self.active:
                        raise Failure("busy")
                    old = self.jobs.read()
                    new = {job_id(r["url"]): r for r in rows}
                    saved = {job_id(r["url"]): r for r in old}
                    # A missing search result does not establish that a position closed.
                    merged = {**new, **{k: v for k, v in saved.items() if k not in new}}
                    if new:
                        self.jobs.write([dict(v, job_id=k) for k, v in merged.items()])
                    return dict(
                        result=dict(
                            self.display(), found=len(new), verified=list(new), warnings=warnings
                        )
                    )
            if self.lock.locked():
                raise Failure("busy")
            async with self.lock:
                return dict(result=await self.handle(body, op))
        except Failure:
            raise
        except Exception:
            raise Failure("applyerror") from None

    async def handle(self, b, op):
        if op == "practice":
            return self.opening(b.get("job_id"))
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
            if self.library:
                self.library.update_form(fields)
            else:
                profile.update(fields=fields, revision=uuid4().hex)
                self.resume.write([profile])
            return self.display()
        url = b.get("url")
        site = job_site(url)
        job = next((r for r in self.jobs.read() if r["url"] == url), None)
        if not job or job["company"] != site or match_job(job, profile)["issues"]:
            raise Failure("jobpage")
        if any(job_id(r["url"]) == job_id(url) for r in self.history.read()):
            raise Failure("sent")
        if op == "start":
            if self.active or self.search_lock.locked():
                raise Failure("busy")
            if not profile.get("data") or not profile.get("filename"):
                raise Failure("incomplete")
            if not all(profile["fields"][k] for k in ("姓名", "手机", "邮箱", "毕业时间")):
                raise Failure("incomplete")
            accounts = self.accounts.read()
            candidates = [r for r in accounts if same_portal(r, site, VERIFIED[site])]
            selected = next((a for a in candidates if a["id"] == b.get("account")), None)
            if len(candidates) > 1 or bool(candidates or b.get("account")) != bool(selected):
                raise Failure("conflict")
            if selected and (selected["site"] != site or selected["url"] != VERIFIED[site]):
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
            await self.services.launch(selected["id"], job)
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
        record = dict(
            url=url,
            job_id=job_id(url),
            resume_revision=profile["revision"],
            state="待核实",
            company=site,
            title=job["title"],
        )
        self.history.write([record, *history])
        try:
            if await self.window.submit(job, snap):
                record["state"] = "已投递"
                self.history.write([record, *history])
                try:
                    await self.board.invoke(
                        dict(
                            op="save",
                            job_id=job_id(url),
                            company=site,
                            role=job["title"][:100],
                            stage="已投递",
                            note=url,
                        )
                    )
                except Failure:
                    pass
        except Exception:
            pass
        return dict(state=record["state"])
