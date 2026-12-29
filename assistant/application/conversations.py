"""Conversation use case and per-thread admission. No HTTP or provider imports."""
import asyncio
import re
from assistant.contracts.ports import ConversationStore, Model, Documents, Failure, integer, string


class Conversations:
    def __init__(
        self, store: ConversationStore, model: Model, documents: Documents, parallelism: int
    ):
        self.store = store
        self.model = model
        self.documents = documents
        self.parallelism = parallelism
        self.active = 0
        self.running: dict[asyncio.Task, tuple[int, str | None]] = {}
        self.stopping = False

    def state(self):
        return dict(
            threads=self.store.threads(),
            rev=self.store.revision(),
            active=self.active,
            model=self.model.default,
            models=list(self.model.available()),
            busy=bool(self.running),
            capacity=self.parallelism,
            busyThreads=[thread for thread, _ in self.running.values()],
        )

    async def send(self, body):
        text = string(body.get("text"))
        thread = integer(body.get("id", 0), 0)
        model = body.get("model", self.model.default)
        key = body.get("client_request_id")
        if key is not None:
            if not isinstance(key, str) or not re.fullmatch("[a-zA-Z0-9_-]{8,96}", key):
                raise Failure("invalid")
            previous = self.store.replay(key, thread, text, model)
            if previous:
                return {"id": previous}
        if not isinstance(model, str) or model not in self.model.available():
            raise Failure("unsupported")
        if thread and not self.store.exists(thread):
            raise Failure("missing")
        if self.stopping or len(self.running) >= self.parallelism:
            raise Failure("busy")
        for busy_thread, busy_key in self.running.values():
            if (thread and thread == busy_thread) or (key and key == busy_key):
                raise Failure("busy")
        # Stay admitted during a dropped HTTP connection until the turn settles.
        task = asyncio.create_task(self._turn(thread, text, model, key))
        self.track(task, thread, key)
        return await asyncio.shield(task)

    def track(self, task, thread=0, key=None):
        self.running[task] = (thread, key)
        task.add_done_callback(self._finished)

    def _finished(self, task):
        self.running.pop(task, None)
        if not task.cancelled():
            task.exception()

    async def respond(self, text, history, model, instruction, role="chat", local=True):
        if role and hasattr(self.model, "respond"):
            return await self.model.respond(text, history, model, instruction, role, local)
        return await self.model.complete(text, history, model, instruction)

    async def _turn(self, thread, text, model, key):
        history = self.store.messages(thread, limit=24) if thread else []
        try:
            instruction = self.documents.skill("common.chat")
            if re.match(r"^/github\s+咨询(?:\s|$)", text.strip(), re.I):
                instruction += "\n" + self.documents.skill("github")
                instruction += (
                    "\n当前为 GitHub 流程咨询。只能解释上述官方指南，不能运行命令、读取仓库或宣称已操作。"
                    "不要索取凭据。用户可在侧栏的 GitHub 同步面板检查和准备更新，实际上传交给 Codex。"
                )
                reply = await self.model.complete(text, history, model, instruction)
            else:
                reply = await self.respond(text, history, model, instruction)
            if not isinstance(reply, str) or not reply.strip():
                raise Failure("unknown")
        except Failure:
            raise
        except Exception:
            raise Failure("unknown") from None
        self.active = self.store.append_turn(thread, text, reply.strip(), model, key)
        return {"id": self.active}

    async def drain(self):
        self.stopping = True
        await asyncio.gather(*list(self.running), return_exceptions=True)
