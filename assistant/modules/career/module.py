"""Single registration point for the career module and its narrow background tools."""
import re
from assistant.application.registry import Action, Tools
from assistant.domains.career.evidence import SKILLS
from assistant.contracts.ports import string
from assistant.adapters.storage.career_tools import Accounts, Board
from assistant.adapters.storage.career_profile import ProfileLibrary
from assistant.adapters.career_search import PublicSearch
from assistant.modules.career.career_skills import CareerSkills
from assistant.adapters.storage.career import CareerStore
from assistant.modules.career.career import Career
from assistant.modules.career.apply import Applications
from assistant.adapters.application_services import DesktopApplications
from assistant.modules.career.workflows import CareerWorkflow
from assistant.domains.career.matching import compare
from assistant.modules.career.boss import Boss


async def evidence(body):
    text = string(body.get("text"), 10000)
    terms = [
        k
        for k in SKILLS
        if re.search(r"(?<![a-zA-Z])" + re.escape(k) + r"(?![a-zA-Z])", text, re.I)
    ]
    return dict(summary="材料提到的技能词（不能据此推定熟练程度）：" + ("、".join(terms) or "未发现匹配词"))


def install(actions, folder, root, chat, redact, write, policy):
    actions.add(
        Action(
            "career.compare",
            "career.compare",
            compare,
            ("resume", "job"),
            ("resume_version", "job_version", "items"),
        )
    )
    applications = Applications(DesktopApplications(folder))
    boss = Boss(folder)
    actions.add(Action(
        "career.boss", "career.boss", boss.invoke,
        ("op", "revision", "confirmed", "settings", "kind", "items", "ticket", "id", "success"),
        ("result",),
    ))
    career = Career(
        CareerStore(folder),
        chat,
        redact,
        write,
        opening=applications.opening,
    )
    version = ("id", "rev")
    material = ("resume", "job", "label", "title")
    coach = (*version, "model", "index", "task")
    for name, inputs, outputs in (
        ("library", (), ("materials", "sessions", "models", "default")),
        ("session", ("id",), ("session",)),
        ("sanitize", material, material),
        (
            "match",
            ("resume", "job", "confirmed", "mode", "round", "minutes", "job_id"),
            ("session",),
        ),
        ("step", (*version, "op", "answer", "index", "spoken"), ("session",)),
        ("preview", coach, ("model", "text", "ticket")),
        ("coach", (*coach, "ticket", "consent"), ("session",)),
        ("export", version, ("path",)),
    ):
        actions.add(
            Action("career." + name, "career.local", getattr(career, name), inputs, outputs)
        )
    actions.add(
        Action(
            "career.apply",
            "career.apply",
            applications.invoke,
            ("op", "url", "term", "fields", "revision", "ticket", "confirmed", "account", "job_id"),
            ("result",),
        )
    )
    tools = CareerSkills(chat, redact)
    library = ProfileLibrary(folder, applications.raw_profile)
    library.busy = lambda: applications.active is not None
    applications.library = boss.library = library
    ai = ("skill", "text", "model")
    entry = ("op", "id", "revision", "confirmed")
    for name, permission, handler, inputs, outputs in (
        (
            "profile",
            "career.local",
            library.invoke,
            (*entry, "baseline", "group", "title", "text", "source", "fields"),
            ("result",),
        ),
        (
            "accounts",
            "career.accounts",
            Accounts(folder).invoke,
            (*entry, "url", "site", "alias", "identifier", "method", "companies"),
            ("result",),
        ),
        (
            "board",
            "career.local",
            Board(folder).invoke,
            (*entry, "company", "role", "stage", "note"),
            ("result",),
        ),
        (
            "search",
            "career.search",
            PublicSearch(root).invoke,
            ("kind", "company", "site", "term", "consent"),
            ("rows", "partial", "date"),
        ),
        ("screen", "career.local", tools.screen, ("job", "facts"), ("items",)),
        ("skillPreview", "career.local", tools.preview, ai, ("text", "model", "ticket")),
        ("skillRun", "career.local", tools.invoke, (*ai, "ticket", "consent"), ("text",)),
    ):
        actions.add(Action("career." + name, permission, handler, inputs, outputs))

    async def search(body):
        return await applications.invoke(dict(op="search", term=body["term"]))

    async def positions(body):
        return await applications.invoke(dict(op="list"))

    async def references(body):
        return await library.invoke(dict(op="list"))

    for name, title, handler, inputs, out in (
        ("jobs.search", "工作流 · 匿名检索官网", search, ("term",), "result"),
        ("jobs.list", "工作流 · 读取本机岗位", positions, ("term",), "result"),
        ("jobs.profile", "工作流 · 匹配项目资料", references, (), "result"),
        ("jobs.screen", "工作流 · 提取面试重点", tools.screen, ("job", "facts"), "items"),
    ):
        policy.register(actions, Action(name, "internal.workflow", handler, inputs, (out,)), title)
    return applications, career, CareerWorkflow(Tools(actions, {"internal.workflow"}, policy)), boss
