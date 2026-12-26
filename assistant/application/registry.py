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
