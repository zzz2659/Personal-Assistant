"""No live inference. Validate routing and failure isolation with HTTP fixtures."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock
import json
import httpx

from assistant.adapters.deepseek.provider import DeepSeek
from assistant.adapters.models import ModelRouter
from assistant.contracts.ports import Failure
from assistant.adapters.codex.reader import visible


class TestRouting(IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.calls = []
        self.status = 200
        self.provider = DeepSeek(Path(self.temp.name), httpx.MockTransport(self.respond))
        self.gpt = Mock(
            default="gpt-test",
            available=lambda: ["gpt-test"],
            complete=AsyncMock(return_value="ok"),
        )
        self.model = ModelRouter(self.gpt, self.provider)
        self.key = "sk-" + "X" * 32

    def respond(self, request):
        self.assertEqual(str(request.url.host), "api.deepseek.com")
        self.assertEqual(request.headers["Authorization"], "Bearer " + self.key)
        self.calls.append(request.url.path)
        if self.status != 200:
            return httpx.Response(
                self.status, text=self.key, headers={"Location": "https://other.invalid"}
            )
        if request.url.path == "/models":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "deepseek-v4-pro"},
                        {"id": "unknown"},
                        {"id": "deepseek-flash"},
                        {"id": "deepseek-v4-flash"},
                    ]
                },
            )
        data = json.loads(request.read())
        self.assertEqual(data["model"], "deepseek-flash")
        self.assertEqual(
            [m["role"] for m in data["messages"]], ["system", "user", "assistant", "user"]
        )
        self.assertNotIn(self.key, str(data))
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "完成", "reasoning_content": "不要返回"}}]}
        )

    async def test_catalog_dpapi_and_routing(self):
        self.assertEqual(self.model.available(), ("gpt-test",))
        await self.provider.configure(self.key)
        self.assertNotIn(self.key.encode(), self.provider.vault.path.read_bytes())
        self.assertEqual(self.model.available(), ("gpt-test", "deepseek-flash", "deepseek-v4-pro"))
        self.assertEqual(
            DeepSeek(self.provider.vault.path.parent).available(), self.provider.available()
        )
        history = [dict(role="user", content="1"), dict(role="assistant", content="2")]
        result = await self.model.complete("3", history, "deepseek-flash", "系统")
        self.assertEqual(result, "完成")
        self.gpt.complete.assert_not_called()
        await self.model.complete("4", [], "gpt-test", "系统")
        self.gpt.complete.assert_awaited_once()
        self.assertEqual(self.calls, ["/models", "/chat/completions"])

    async def test_no_fallback_redirect_or_raw_error(self):
        await self.provider.configure(self.key)
        for status, code in [
            (401, "ds_key"),
            (402, "ds_balance"),
            (429, "ds_rate"),
            (307, "ds_response"),
        ]:
            self.status = status
            with self.assertRaisesRegex(Failure, "^" + code + "$"):
                await self.model.complete("3", [], "deepseek-flash", "系统")
        self.gpt.complete.assert_not_called()
        self.assertEqual(len(self.calls), 5)
        self.status = 401
        saved = self.provider.vault.path.read_bytes()
        with self.assertRaises(Failure):
            await self.provider.configure(self.key)
        self.assertEqual(self.provider.vault.path.read_bytes(), saved)

    async def test_import_redaction(self):
        self.assertNotIn(
            self.key,
            visible({"type": "userMessage", "content": [{"type": "text", "text": self.key}]})[1],
        )
