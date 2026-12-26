"""Interfaces shared by the application and its adapters."""
from typing import Protocol, TypedDict
from collections.abc import Sequence


class Message(TypedDict):
    role: str
    content: str


class Thread(TypedDict):
    id: int
    title: str


class Model(Protocol):
    default: str

    def available(self) -> Sequence[str]:
        ...

    async def complete(
        self, text: str, history: list[Message], model: str, instruction: str
    ) -> str:
        ...

    def close(self) -> None:
        ...


class ConversationStore(Protocol):
    def threads(self) -> list[Thread]:
        ...

    def exists(self, thread: int) -> bool:
        ...

    def messages(
        self, thread: int, limit: int | None = None, before: int | None = None
    ) -> list[Message]:
        ...

    def page(self, thread: int, limit: int, before: int | None) -> dict:
        ...

    def append_turn(
        self, thread: int, text: str, reply: str, model: str, request_id: str | None
    ) -> int:
        ...

    def replay(self, request_id: str, thread: int, text: str, model: str) -> int | None:
        ...

    def import_thread(self, title: str, rows: list[tuple[str, str]]) -> int:
        ...

    def revision(self) -> int:
        ...

    def close(self) -> None:
        ...


class TranscriptSource(Protocol):
    async def listing(self, cursor: str | None = None, search: str = "") -> dict:
        ...

    async def preview(self, thread: str) -> list[tuple[str, str]]:
        ...


class Documents(Protocol):
    def export(self, thread: int, rows: list[Message]) -> str:
        ...

    def skill(self, name: str) -> str:
        ...


class Failure(Exception):
    """Only public error codes cross the API boundary."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def integer(value, minimum=1, maximum=2**63 - 1):
    if type(value) is not int or not minimum <= value <= maximum:
        raise Failure("invalid")
    return value


def string(value, maximum=8000):
    if not isinstance(value, str) or not 0 < len(value.strip()) <= maximum:
        raise Failure("invalid")
    return value.strip()
