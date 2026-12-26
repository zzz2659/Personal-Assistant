"""Run the installed Codex reader against synthetic history in an isolated home."""
import asyncio
import json
import os
from unittest.mock import patch
import unittest
from pathlib import Path
import tempfile
import uuid
from assistant.adapters.codex import reader as codex_bridge


async def run(base):
    home = base / "mock-home"
    os.environ["CODEX_HOME"] = str(home)
    tid = str(uuid.uuid4())
    stamp = "2026-11-01T11:00:00.000Z"
    directory = home / "sessions" / "2026" / "11" / "01"
    directory.mkdir(parents=True)
    log = directory / f"rollout-2026-11-01T11-00-00-{tid}.jsonl"
    records = []

    def add(kind, **data):
        records.append(json.dumps(dict(timestamp=stamp, type=kind, payload=data)))

    add(
        "session_meta",
        id=tid,
        timestamp=stamp,
        cwd=str(base),
        originator="codex_cli_rs",
        cli_version="0.100.0",
        source="cli",
        model_provider="openai",
    )
    for i in range(36):
        add("event_msg", type="task_started", turn_id=str(i), model_context_window=100000)
        add(
            "response_item",
            type="message",
            role="user",
            content=[{"type": "input_text", "text": f"你好{i}"}],
        )
        add(
            "event_msg",
            type="user_message",
            message=f"你好{i}",
            images=[],
            local_images=[],
            text_elements=[],
        )
        add(
            "response_item",
            type="message",
            role="assistant",
            phase="final_answer",
            content=[{"type": "output_text", "text": f"回复{i}"}],
        )
        add("event_msg", type="agent_message", message=f"回复{i}", phase="final_answer")
        add("event_msg", type="task_complete", turn_id=str(i), last_agent_message=f"回复{i}")
    log.write_text("\n".join(records) + "\n", encoding="utf8")
    result = await codex_bridge.preview(tid)

    assert result == [
        row for i in range(36) for row in [("user", f"你好{i}"), ("assistant", f"回复{i}")]
    ]
    print("PASS Codex app-server read and pagination, isolated test data")


class TestReader(unittest.TestCase):
    def test_pagination(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as base, patch.dict(
            os.environ, {}
        ):
            asyncio.run(run(Path(base)))
