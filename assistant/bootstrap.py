"""Composition root. All concrete platform choices are made here."""
import os
from pathlib import Path
from assistant.adapters.codex import reader
from assistant.adapters.documents.career import redact, write_report
from assistant.adapters.storage.career_tools import Accounts, Board
from assistant.adapters.storage.career_profile import ProfileLibrary
from assistant.adapters.career_search import PublicSearch
from assistant.application.career_skills import CareerSkills, SKILLS
from assistant.adapters.storage.career import CareerStore
from assistant.application.career import Career
from assistant.application.apply import Applications
from assistant.adapters.github import GitHubSync
from assistant.adapters.hermes.runtime import HermesModel
from assistant.adapters.deepseek.provider import DeepSeek
from assistant.adapters.models import ModelRouter
from assistant.adapters.compatible.registry import Providers
from assistant.adapters.storage.sqlite import SQLiteStore
from assistant.adapters.documents.local import LocalDocuments
from assistant.application.conversations import Conversations
from assistant.application.transfer import Transfer
from assistant.application.registry import Action, Registry
from assistant.domains.career.matching import compare
from assistant.api.desktop import create_app

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = "127.0.0.1:9144"


def private_dir():
    return Path(os.environ["LOCALAPPDATA"]) / "Personal-Assistant"


def build(
    folder: Path,
    *,
    model=None,
    providers=None,
    source=None,
    store=None,
    documents=None,
    host=DESKTOP,
    parallelism=2
):
    if not 1 <= parallelism <= 4:
        raise ValueError("invalid parallelism")
    folder.mkdir(parents=True, exist_ok=True)
    docs = documents or LocalDocuments(
        folder,
        {
            **{
                name: ROOT / "skills/career" / name / "SKILL.md"
                for name in (*SKILLS.values(), "career-accounts")
            },
            "career.interview": ROOT / "skills/career/interview/SKILL.md",
            "common.chat": ROOT / "skills/common/chat/SKILL.md",
            "github": ROOT / "hermes-agent/skills/software-development/github/SKILL.md",
        },
    )
    deepseek = DeepSeek(folder) if model is None else None
    if model is None:
        providers = providers or Providers(folder)
        model = ModelRouter(HermesModel(ROOT, folder, parallelism), deepseek, providers)
    chat = Conversations(
        store or SQLiteStore(folder),
        model,
        docs,
        parallelism,
    )
    bridge = Transfer(chat, source or reader, docs)
    actions = Registry()
    actions.add(
        Action(
            "github.sync",
            "github.plan",
            GitHubSync(ROOT).invoke,
            ("operation", "ticket"),
            ("result",),
        )
    )
    actions.add(
        Action(
            "chat.send", "chat", chat.send, ("text", "id", "model", "client_request_id"), ("id",)
        )
    )
    actions.add(
        Action("codex.list", "codex.read", bridge.listing, ("cursor", "search"), ("rows", "next"))
    )
    actions.add(Action("codex.preview", "codex.read", bridge.preview, ("id",), ("ticket", "rows")))
    actions.add(Action("codex.share", "codex.copy", bridge.share, ("ticket",), ("id",)))
    actions.add(Action("codex.export", "documents.write", bridge.export, ("id",), ("path",)))
    actions.add(
        Action(
            "career.compare",
            "career.compare",
            compare,
            ("resume", "job"),
            ("resume_version", "job_version", "items"),
        )
    )
    career = Career(
        CareerStore(folder),
        chat,
        redact,
        lambda sid, text: write_report(folder / "career-reports", sid, text),
    )
    version = ("id", "rev")
    material = ("resume", "job", "label", "title")
    coach = (*version, "model", "index", "task")
    for name, inputs, outputs in (
        ("library", (), ("materials", "sessions", "models", "default")),
        ("session", ("id",), ("session",)),
        ("sanitize", material, material),
        ("match", ("resume", "job", "confirmed", "mode", "round", "minutes"), ("session",)),
        ("step", (*version, "op", "answer", "index"), ("session",)),
        ("preview", coach, ("model", "text", "ticket")),
        ("coach", (*coach, "ticket", "consent"), ("session",)),
        ("export", version, ("path",)),
    ):
        actions.add(
            Action("career." + name, "career.local", getattr(career, name), inputs, outputs)
        )
    applications = Applications(folder)
    actions.add(
        Action(
            "career.apply",
            "career.apply",
            applications.invoke,
            ("op", "url", "term", "fields", "revision", "ticket", "confirmed", "account"),
            ("result",),
        )
    )
    tools = CareerSkills(chat, redact)
    ai = ("skill", "text", "model")
    entry = ("op", "id", "revision", "confirmed")
    for name, permission, handler, inputs, outputs in (
        (
            "profile",
            "career.local",
            ProfileLibrary(folder, applications.profile).invoke,
            (*entry, "baseline", "group", "title", "text", "source"),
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
            PublicSearch(ROOT).invoke,
            ("kind", "company", "site", "term", "consent"),
            ("rows", "partial", "date"),
        ),
        ("screen", "career.local", tools.screen, ("job", "facts"), ("items",)),
        ("skillPreview", "career.local", tools.preview, ai, ("text", "model", "ticket")),
        ("skillRun", "career.local", tools.invoke, (*ai, "ticket", "consent"), ("text",)),
    ):
        actions.add(Action("career." + name, permission, handler, inputs, outputs))
    return create_app(
        ROOT / "web",
        host,
        chat,
        bridge,
        actions,
        applications=applications,
        deepseek=deepseek,
        providers=providers,
    )
