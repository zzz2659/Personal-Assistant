"""BOSS operations share the same ordinary Edge profile and visible controls."""
import re

from assistant.adapters.boss_session import BossSession
from assistant.contracts.ports import Failure
from assistant.adapters import boss_reader

SITE = "https://www.zhipin.com"
JOBS = boss_reader.JOBS
CHAT = SITE + "/web/geek/chat"


def detail(uid):
    if not re.fullmatch("[A-Za-z0-9_-]{5,100}", uid):
        raise Failure("invalid")
    return SITE + "/job_detail/" + uid + ".html"


class BossEdge:
    def __init__(self, folder):
        self.folder = folder
        self.session = BossSession(folder)

    async def show(self, account, job):
        url = detail(job["id"]) if job else boss_reader.HOME
        await self.session.navigate(account, url, manual=True)

    async def close(self):
        await self.session.release()

    async def shutdown(self):
        await self.session.shutdown()

    async def login(self, account, expected, progress):
        return await boss_reader.login(self.session, account, expected, progress)

    async def read(self, account, prefs, expected, *, interactive, progress):
        return await boss_reader.read_jobs(
            self.session, account, prefs, expected, interactive, progress
        )

    async def _visit(self, account, job, user, kind, text=""):
        if not user or not job["title"] or not job["company"]:
            raise Failure("boss_target")
        if kind != "inspect" and not job["recruiter"]:
            raise Failure("boss_target")
        request = dict(
            kind=kind,
            user=user,
            text=text,
            incoming=job.get("incoming", "") if kind == "reply" else "",
            **{k: job[k] for k in ("id", "title", "company", "recruiter")}
        )
        result = await boss_reader.snapshot(
            self.session,
            account,
            detail(job["id"]),
            "inspect" if kind == "inspect" else "contact",
            lambda _: None,
            request,
        )
        boss_reader.check_account(result, user)
        return result

    async def inspect(self, account, job, user):
        result = await self._visit(account, job, user, "inspect")
        if result.get("contacted"):
            raise Failure("boss_contacted")
        name = result.get("recruiter", "")
        if not name or len(name) > 50 or (job["recruiter"] and job["recruiter"] != name):
            raise Failure("boss_target")
        return name, job["detail"]

    async def latest(self, account, job, user):
        result = await self._visit(account, job, user, "refresh")
        if "incoming" not in result:
            raise Failure("boss_target")
        return result["incoming"][:1500]

    async def deliver(self, account, job, user, kind, text):
        if kind not in ("hello", "reply", "resume") or not text.strip():
            raise Failure("invalid")
        result = await self._visit(account, job, user, kind, text)
        if result.get("delivered") is not True:
            raise Failure("boss_target")
