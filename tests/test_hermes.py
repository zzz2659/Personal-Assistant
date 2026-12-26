"""Exercise the complete model adapter without credentials or a network client."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from assistant.adapters.hermes import runtime
from assistant.adapters.documents.local import LocalDocuments
from assistant.contracts.ports import Failure


class Hermestest(unittest.TestCase):
    def setUp(self):
        self.called = []
        self.closed = []
        self.tools = []
        self.result = {"final_response": "模拟回复"}
        self.request = {}

        def answer(**kwargs):
            self.request.update(kwargs)
            return self.result

        def create(**kwargs):
            self.called.append(kwargs)
            return SimpleNamespace(
                tools=self.tools, close=lambda: self.closed.append(True), run_conversation=answer
            )

        modules = {
            "run_agent": SimpleNamespace(AIAgent=create),
            "hermes_cli": SimpleNamespace(),
            "hermes_cli.auth_constants": SimpleNamespace(
                DEFAULT_CODEX_BASE_URL="https://chatgpt.com/backend-api/codex"
            ),
        }
        for mock in [
            patch.dict(sys.modules, modules),
            patch.object(runtime, "models", return_value=("a", "b")),
            patch.object(runtime, "login", return_value="synthetic"),
        ]:
            mock.start()
            self.addCleanup(mock.stop)

    def test_request_shape_and_closing(self):
        history = [{"role": "user", "content": "上一条"}]
        self.assertEqual(runtime._complete("第二条", history, "b", "instructions"), "模拟回复")
        self.assertEqual(self.called[0]["enabled_toolsets"], [])
        self.assertEqual(self.called[0]["provider"], "openai-codex")
        self.assertEqual(self.called[0]["model"], "b")
        self.assertEqual(self.called[0]["ephemeral_system_prompt"], "instructions")
        self.assertEqual(self.request, dict(user_message="第二条", conversation_history=history))
        self.assertEqual(self.closed, [True])

    def test_tool_guard_and_errors(self):
        self.tools.append("unexpected")
        with self.assertRaisesRegex(Failure, "unknown"):
            runtime._complete("测试", [], "a", "instructions")
        self.assertFalse(self.request)
        self.tools.clear()
        self.result = {"failed": True, "error": "401 private provider payload"}
        with self.assertRaisesRegex(Failure, "^401$"):
            runtime._complete("测试", [], "a", "instructions")
        self.assertEqual(len(self.closed), 2)

    def test_skill_allowlist(self):
        docs = LocalDocuments(Path.cwd(), {})
        with self.assertRaises(KeyError):
            docs.skill("../private")
