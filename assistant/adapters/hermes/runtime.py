"""Keep private Hermes APIs and model-global state out of the HTTP layer."""
import asyncio
import contextlib
import logging
import multiprocessing
import os
import re
import sys
import tempfile
from pathlib import Path
from functools import lru_cache
from concurrent.futures import ProcessPoolExecutor
from assistant.contracts.ports import Failure


def configure(root: Path, folder: Path):
    home = folder / "hermes"
    home.mkdir(parents=True, exist_ok=True)
    os.environ.update(
        HERMES_HOME=str(home),
        HERMES_RUNTIME_DIR=str(root / "runtime"),
        HERMES_CODEX_BASE_URL="https://chatgpt.com/backend-api/codex",
        CODEX_HOME=str(Path.home() / ".codex"),
        PYTHONUTF8="1",
    )
    repo = str(root / "hermes-agent")
    if repo not in sys.path:
        sys.path.insert(0, repo)


def _init_worker(root, folder):
    global _profile, _policy
    # One private, disposable profile per spawned worker. No user-configured
    # delegation routes, credential overrides, worktrees or persistent sessions.
    _profile = tempfile.TemporaryDirectory(dir=folder, prefix="agent-worker-")
    configure(root, Path(_profile.name))
    (Path(os.environ["HERMES_HOME"]) / "config.yaml").write_text(
        "tools:\n  tool_search:\n    enabled: 'off'\n"
        "delegation:\n  max_iterations: 4\n  max_spawn_depth: 1\n  orchestrator_enabled: false\n"
        "  child_timeout_seconds: 85\n  inherit_mcp_toolsets: false\n",
        encoding="utf-8",
    )
    os.chdir(folder)
    logging.disable(logging.CRITICAL)
    # Do not forward provider traces or conversational text to service logs.
    sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")
    from assistant.adapters.hermes.native import install

    _policy = install(folder)


MODEL = "gpt-6-sol"


@lru_cache(maxsize=1)
def _catalog(mtime):
    from hermes_cli.codex_models import _read_cache_models, DEFAULT_CODEX_MODELS

    visible = _read_cache_models(Path(os.environ["CODEX_HOME"]))
    return tuple(
        dict.fromkeys(
            [MODEL]
            + [
                slug
                for slug in (visible or DEFAULT_CODEX_MODELS)
                if re.fullmatch(r"gpt-[a-z0-9.-]{1,60}", slug)
            ]
        )
    )


def models():
    try:
        stamp = (Path(os.environ["CODEX_HOME"]) / "models_cache.json").stat().st_mtime_ns
    except OSError:
        stamp = 0
    return _catalog(stamp)


def login():
    from hermes_cli.auth_codex import _import_codex_cli_tokens

    info = _import_codex_cli_tokens()
    return info["access_token"] if info else None


def answer(text, history, model, instruction, role=None, local=True):
    if model not in models():
        raise RuntimeError("unsupported")
    from hermes_cli.auth_constants import DEFAULT_CODEX_BASE_URL
    from run_agent import AIAgent

    key = login()
    if not key:
        raise PermissionError("codex")
    if DEFAULT_CODEX_BASE_URL != "https://chatgpt.com/backend-api/codex":
        raise RuntimeError("Check upstream route")
    turn = None
    if role:
        from assistant.adapters.hermes.native import Turn

        turn = Turn(_policy, text, role, local)
        if role == "chat" and turn.names:
            instruction += "\n可按需调用只读工具。复杂问题可委派求职或科研助手复核本轮材料，简单问题直接回答。"
    with contextlib.closing(
        AIAgent(
            model=model,
            provider="openai-codex",
            api_mode="codex_responses",
            api_key=key,
            base_url=DEFAULT_CODEX_BASE_URL,
            enabled_toolsets=turn.toolsets if turn else [],
            skip_memory=True,
            skip_context_files=True,
            skip_background_review=True,
            quiet_mode=True,
            max_iterations=6 if turn else 2,
            run_budget_seconds=120,
            fallback_model=None,
            ephemeral_system_prompt=instruction,
        )
    ) as agent:
        if turn:
            if {t["function"]["name"] for t in agent.tools} != turn.names:
                raise RuntimeError("Unexpected tools")
            if role != "chat":
                return turn.launch(agent, role, instruction)
            agent.personal_turn = turn
        elif agent.tools:
            raise RuntimeError("Unexpected tools")
        result = agent.run_conversation(user_message=text, conversation_history=history)
        reply = result.get("final_response")
        if result.get("failed") or not reply or result.get("error"):
            # Never return provider payloads, account metadata or headers to the browser.
            why = str(result.get("error") or reply).lower()
            code = next(
                (
                    s
                    for s in ("401", "403", "429", "timeout", "unsupported", "connection")
                    if s in why
                ),
                "provider",
            )
            raise RuntimeError(code)
        return reply.strip()


def _complete(text, history, model, instruction, role=None, local=True):
    try:
        return answer(text, history, model, instruction, role, local)
    except Failure:
        raise
    except PermissionError:
        raise Failure("401") from None
    except Exception as exc:
        safe = {"401", "403", "429", "connection", "timeout", "unsupported"}
        code = str(exc) if isinstance(exc, RuntimeError) and str(exc) in safe else "unknown"
        raise Failure(code) from None


def _probe():
    from run_agent import AIAgent

    return AIAgent.__name__, len(models())


class HermesModel:
    default = MODEL

    def __init__(self, root, folder, parallelism):
        configure(root, folder)
        self.pool = ProcessPoolExecutor(
            max_workers=parallelism,
            mp_context=multiprocessing.get_context("spawn"),
            initializer=_init_worker,
            initargs=(root, folder),
        )

    def available(self):
        return models()

    async def complete(self, text, history, model, instruction):
        return await asyncio.get_running_loop().run_in_executor(
            self.pool, _complete, text, history, model, instruction
        )

    async def respond(self, text, history, model, instruction, role, local):
        return await asyncio.get_running_loop().run_in_executor(
            self.pool, _complete, text, history, model, instruction, role, local
        )

    async def probe(self):
        return await asyncio.get_running_loop().run_in_executor(self.pool, _probe)

    def close(self):
        self.pool.shutdown(wait=True, cancel_futures=True)
