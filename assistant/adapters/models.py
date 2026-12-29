"""Select exactly one backend. A failed request never changes provider."""
from assistant.contracts.ports import Failure


class ModelRouter:
    def __init__(self, gpt, deepseek, providers=None, *, realtime=None):
        self.realtime = realtime
        self.providers = providers
        self.gpt = gpt
        self.deepseek = deepseek
        self.default = gpt.default

    def available(self):
        extra = self.providers.available() if self.providers is not None else ()
        return (*self.gpt.available(), *self.deepseek.available(), *extra)

    async def complete(self, text, history, model, instruction):
        if model.startswith("custom:") and self.providers is not None:
            return await self.providers.complete(text, history, model, instruction)
        if model in self.deepseek.available():
            return await self.deepseek.complete(text, history, model, instruction)
        if model in self.gpt.available():
            return await self.gpt.complete(text, history, model, instruction)
        raise Failure("unsupported")

    async def respond(self, text, history, model, instruction, role, local):
        if model in self.gpt.available() and hasattr(self.gpt, "respond"):
            return await self.gpt.respond(text, history, model, instruction, role, local)
        return await self.complete(text, history, model, instruction)

    def close(self):
        self.gpt.close()
