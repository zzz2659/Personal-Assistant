"""Offline contract with the pinned Hermes checkout. Never use a real account."""
import asyncio
import json
import os
import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

from assistant.adapters.hermes import runtime
from assistant.adapters.storage.career_tools import Records
from assistant.contracts.ports import Failure

ROOT = Path(__file__).resolve().parents[1]


def _offline_turn(folder):
    # Run inside the actual spawned HermesModel worker, with no external connections.
    os.environ["CODEX_HOME"] = str(folder)
    connect = socket.socket.connect

    def local_only(sock, address):
        if address[0] not in ("127.0.0.1", "::1"):
            raise AssertionError("External request")
        return connect(sock, address)

    seen = []

    def provider(agent, kw, **options):
        child = bool(getattr(agent, "_delegate_depth", 0))
        seen.append((child, agent.valid_tool_names, str(kw["input"]), agent.model, agent.provider))
        if len(seen) < 3:
            name = "research_evidence" if child else "personal_delegate"
            args = dict(text="AUC") if child else dict(domain="research")
            item = NS(
                id="fc_demo",
                type="function_call",
                call_id="call_demo",
                status="completed",
                name=name,
                arguments=json.dumps(args),
            )
        else:
            item = NS(
                id="msg_demo",
                type="message",
                role="assistant",
                status="completed",
                content=[NS(type="output_text", text="复核完成" if child else "模拟完成")],
            )
        return NS(output=[item], status="completed", id="resp_demo", usage=None)

    with patch.object(socket.socket, "connect", local_only):
        from run_agent import AIAgent
        from tools.registry import registry

        with patch.object(runtime, "login", return_value="synthetic"), patch.object(
            AIAgent, "_interruptible_api_call", provider
        ), patch.object(AIAgent, "_interruptible_streaming_api_call", provider):
            history = [dict(role="user", content="历史标记"), dict(role="assistant", content="收到")]
            reply = runtime.answer("测试 AUC", history, runtime.MODEL, "模拟指令", "chat")
            direct = runtime.answer("Java", [], runtime.MODEL, "独立指令", "career", False)
            enabled = registry.dispatch("career_evidence", dict(text="Java"))
            runtime._policy.store.write(["career.evidence"])
            blocked = registry.dispatch("career_evidence", dict(text="Java"))
            runtime.answer("你好", [], runtime.MODEL, "模拟指令", "chat")
            runtime.answer("分类", [], runtime.MODEL, "模拟指令")
    return seen, reply, direct, enabled, blocked


class Native(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        runtime.configure(ROOT, self.folder)

    async def test_hermes_turn_and_child(self):
        model = runtime.HermesModel(ROOT, self.folder, 1)
        try:
            # The upstream checkout also has a tests package. Pin this callable's owner for spawn.
            with patch.object(sys, "path", [str(ROOT), *sys.path]):
                result = await asyncio.get_running_loop().run_in_executor(
                    model.pool, _offline_turn, self.folder
                )
        finally:
            await asyncio.to_thread(model.close)
        seen, reply, direct, enabled, blocked = result
        self.assertEqual([s[0] for s in seen], [False, True, True, False, True, False, False])
        self.assertEqual(seen[0][1], {"career_evidence", "research_evidence", "personal_delegate"})
        self.assertEqual(seen[1][1], {"research_evidence"})
        self.assertIn("历史标记", seen[0][2])
        self.assertNotIn("历史标记", seen[1][2])
        self.assertIn("实验线索", seen[2][2])
        self.assertIn("复核完成", seen[3][2])
        self.assertFalse(seen[4][1])
        self.assertIn("独立指令", seen[4][2])
        self.assertEqual(seen[5][1], {"research_evidence", "personal_delegate"})
        self.assertFalse(seen[6][1])
        self.assertEqual({s[3:] for s in seen}, {(runtime.MODEL, "openai-codex")})
        self.assertEqual((reply, direct), ("模拟完成", "复核完成"))
        self.assertIn("Java", json.loads(enabled)["summary"])
        self.assertIn("error", json.loads(blocked))

    async def test_encrypted_native_edits(self):
        from assistant.adapters.hermes.memory import PrivateMemory
        from assistant.application.memory import Memory

        old = Records(self.folder, "personal-memory")
        old.write([dict(id="old", revision="first", kind="笔记", text="模拟旧记录")])
        memory = Memory(PrivateMemory(self.folder, "personal-memory"))
        draft = dict(op="save", kind="笔记", text="模拟新记录", confirmed=True)
        await memory.invoke(draft)
        with self.assertRaisesRegex(Failure, "duplicate"):
            await memory.invoke(draft)
        await memory.invoke(dict(draft, id="old", revision="first", text="改写后的记录"))
        changed, new = old.read()
        self.assertEqual(changed["id"], "old")
        self.assertEqual(changed["text"], "改写后的记录")
        with self.assertRaisesRegex(Failure, "conflict"):
            await memory.invoke(dict(draft, id="old", revision="first"))
        await memory.invoke(
            dict(op="remove", id="old", revision=changed["revision"], confirmed=True)
        )
        self.assertEqual(old.read(), [new])
        self.assertNotIn(new["text"].encode(), old.path.read_bytes())
        for path in self.folder.rglob("*.md"):
            self.assertNotIn(path.name, {"MEMORY.md", "USER.md"})
            self.assertNotIn(new["text"].encode(), path.read_bytes())

    async def test_hermes_timer_projection(self):
        from assistant.adapters.hermes.timers import Timers

        timers = Timers(self.folder)
        now = int(time.time())
        past = dict(id="one", due=now - 3 * 86400 - 20, repeat=86400, term="私有测试词")
        future = dict(id="two", due=now + 600, repeat=0)
        self.assertEqual(timers.scan([past, future])[0], {"one"})
        self.assertEqual(timers.next_run(past), now + 86400 - 20)
        self.assertEqual(timers.scan([future])[0], set())
        self.assertEqual(Timers(self.folder).scan([past])[0], {"one"})
        for path in timers.home.rglob("*.json"):
            payload = path.read_text(encoding="utf-8")
            self.assertNotIn("私有测试词", str(json.loads(payload)))
