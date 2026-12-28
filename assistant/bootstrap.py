"""Composition root. All concrete platform choices are made here."""
import os
from pathlib import Path
from assistant.adapters.codex import reader
from assistant.adapters.documents.career import redact, write_report
from assistant.application.specialists import Team
from assistant.adapters.documents.catalog import Catalog
from assistant.adapters.voice import Voice
from assistant.adapters.realtime import Realtime
from assistant.modules.career.realtime import InterviewCalls
from assistant.adapters.streaming import StreamingSpeech
from assistant.adapters.semantic import LocalVectors
from assistant.adapters.storage.career_tools import Records
from assistant.application.agent import MainAgent
from assistant.application.memory import Memory
from assistant.application.tasks import Scheduler
from assistant.adapters.github import GitHubSync
from assistant.adapters.hermes.runtime import HermesModel
from assistant.adapters.deepseek.provider import DeepSeek
from assistant.adapters.models import ModelRouter
from assistant.adapters.compatible.registry import Providers
from assistant.adapters.storage.sqlite import SQLiteStore
from assistant.adapters.documents.local import LocalDocuments
from assistant.application.conversations import Conversations
from assistant.application.transfer import Transfer
from assistant.application.registry import Action, Registry, Tools, ToolPolicy
from assistant.modules.career.module import install as install_career, evidence as career_evidence
from assistant.modules.research.tools import evidence as research_evidence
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
    catalog = Catalog(ROOT / "skills")
    docs = documents or LocalDocuments(
        folder,
        {
            "common.chat": ROOT / "skills/common/chat/SKILL.md",
            "github": ROOT / "hermes-agent/skills/software-development/github/SKILL.md",
        },
        catalog=catalog,
    )
    deepseek = DeepSeek(folder) if model is None else None
    if model is None:
        providers = providers or Providers(folder)
        model = ModelRouter(
            HermesModel(ROOT, folder, parallelism), deepseek, providers, realtime=Realtime(folder)
        )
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
    policy = ToolPolicy(Records(folder, "disabled-tools"))
    applications, career, workflow, boss = install_career(
        actions,
        folder,
        ROOT,
        chat,
        redact,
        lambda sid, text: write_report(folder / "career-reports", sid, text),
        policy,
    )
    scopes = {}
    for role, handler, label in (
        ("research", research_evidence, "科研助手 · 识别实验指标"),
        ("career", career_evidence, "求职助手 · 提取技能词"),
    ):
        permission = "internal." + role
        policy.register(
            actions, Action(role + ".evidence", permission, handler, ("text",), ("summary",)), label
        )
        scopes[role] = Tools(actions, {permission}, policy)
    entry = ("op", "id", "revision", "confirmed")
    memory = Memory(Records(folder, "personal-memory"), LocalVectors(ROOT))
    team = Team(chat, catalog, redact, scopes)
    agent = MainAgent(memory, team)
    scheduler = Scheduler(Records(folder, "assistant-tasks"), workflow, parallelism)
    for name, handler, inputs in (
        ("plan", agent.plan, ("text", "smart")),
        ("classify", agent.classify, ("text", "model", "consent")),
        (
            "delegate",
            team.delegate,
            ("op", "domain", "model", "skill", "text", "ticket", "consent", "local"),
        ),
        ("catalog", catalog.invoke, ()),
        ("tools", policy.invoke, ("op", "name", "enabled", "confirmed")),
        ("memory", memory.invoke, (*entry, "kind", "text", "category", "query")),
        ("tasks", scheduler.invoke, (*entry, "name", "term", "due", "repeat", "depends", "order")),
    ):
        actions.add(Action("agent." + name, "agent.local", handler, inputs, ("result",)))
    return create_app(
        ROOT / "web",
        host,
        chat,
        bridge,
        actions,
        applications=applications,
        scheduler=scheduler,
        boss=boss,
        voice=Voice(ROOT, career),
        calls=InterviewCalls(career),
        streaming=StreamingSpeech(ROOT, career),
        deepseek=deepseek,
        providers=providers,
    )
