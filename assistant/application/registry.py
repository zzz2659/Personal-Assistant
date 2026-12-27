"""Explicit routing. A client cannot set its own permissions or load a Python module."""
from dataclasses import dataclass
from collections.abc import Callable, Awaitable
from assistant.contracts.ports import Failure


@dataclass(frozen=True)
class Action:
    name: str
    permission: str
    handler: Callable[[dict], Awaitable[dict]]
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    version: int = 1


class Registry:
    def __init__(self):
        self._actions: dict[str, Action] = {}

    def add(self, action: Action):
        if action.name in self._actions:
            raise ValueError(f"duplicate capability {action.name}")
        self._actions[action.name] = action

    def describe(self, grants: frozenset[str]):
        return [
            dict(
                name=a.name,
                version=a.version,
                permission=a.permission,
                inputs=a.inputs,
                outputs=a.outputs,
            )
            for a in self._actions.values()
            if a.permission in grants
        ]

    async def invoke(self, name: str, body: dict, grants: frozenset[str]):
        action = self._actions.get(name)
        if not action:
            raise Failure("missing")
        if action.permission not in grants:
            raise Failure("forbidden")
        if not isinstance(body, dict) or not body.keys() <= set(action.inputs):
            raise Failure("invalid")
        result = await action.handler(body)
        if set(result) != set(action.outputs):
            raise Failure("contract")
        return result


class Tools:
    """A principal receives a fixed set of capabilities, never client-provided grants."""

    def __init__(self, registry, permissions, policy=None):
        self.policy = policy
        self.registry = registry
        self.permissions = frozenset(permissions)

    async def invoke(self, name, **inputs):
        if self.policy and name in self.policy.disabled():
            raise Failure("forbidden")
        return await self.registry.invoke(name, inputs, self.permissions)

    def describe(self):
        return self.registry.describe(self.permissions)


class ToolPolicy:
    """Optional internal tools may be revoked, never elevated to desktop privileges."""

    def __init__(self, store):
        self.store = store
        self.tools = {}

    def disabled(self):
        return set(self.store.read())

    async def invoke(self, b):
        disabled = self.disabled()
        if b.get("op") == "set":
            name = b.get("name")
            if (
                not isinstance(name, str)
                or name not in self.tools
                or b.get("confirmed") is not True
                or type(b.get("enabled")) is not bool
            ):
                raise Failure("forbidden")
            if b["enabled"]:
                disabled.discard(name)
            else:
                disabled.add(name)
            self.store.write(sorted(disabled))
        elif b.get("op") != "list":
            raise Failure("invalid")
        return dict(
            result=[dict(name=k, title=v, enabled=k not in disabled) for k, v in self.tools.items()]
        )

    def register(self, registry, action, title):
        if not action.permission.startswith("internal."):
            raise ValueError("Internal tool permission required")
        registry.add(action)
        self.tools[action.name] = title
