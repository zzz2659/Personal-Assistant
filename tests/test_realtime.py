"""Realtime boundary checks with a fake transport and temporary storage."""
import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from assistant.adapters.realtime import Realtime, URL, MODEL
from assistant.contracts.ports import Failure
from tests import test_career as career

PATH = "/v1/career/realtime"
SDP = (
    "v=0\r\nm=audio 9 UDP/TLS/RTP/SAVPF 111\r\nm=application 9 UDP/DTLS/SCTP webrtc-datachannel\r\n"
)


class RealtimeTest(IsolatedAsyncioTestCase):
    asyncTearDown = career.Workflow.asyncTearDown
    start = career.Workflow.start
    call = career.Workflow.call
    invoke = career.Workflow.invoke
    new = career.Workflow.new

    async def asyncSetUp(self):
        await career.Workflow.asyncSetUp(self)
        self.route = self.model.realtime = Realtime(self.folder)
        item = await self.new()
        self.base = dict(id=item["id"], rev=item["rev"], mode="phone")

    async def test_consent_scope_and_replay(self):
        p = await self.call(PATH, dict(self.base, op="preview"))
        self.assertIn("书店", p["instructions"])
        self.route.connect = AsyncMock(return_value=SDP)
        call = dict(self.base, op="connect", ticket=p["ticket"], sdp=SDP)
        await self.call(PATH, call, 403)
        call["consent"] = True
        await self.call(PATH, dict(call, mode="video"), 403)
        await self.call(PATH, dict(call, rev=42), 409)
        await self.call(PATH, dict(call, sdp=SDP + "m=video 9\r\n"), 400)
        self.route.connect.assert_not_awaited()
        self.assertEqual((await self.call(PATH, call))["sdp"], SDP)
        await self.call(PATH, call, 403)
        self.route.connect.assert_awaited_once_with(SDP, p["instructions"])
        self.assertFalse(self.model.calls)

    async def test_expiry(self):
        with patch("assistant.modules.career.realtime.monotonic", return_value=10):
            p = await self.call(PATH, dict(self.base, op="preview"))
        self.route.connect = AsyncMock()
        with patch("assistant.modules.career.realtime.monotonic", return_value=311):
            await self.call(
                PATH, dict(self.base, op="connect", ticket=p["ticket"], sdp=SDP, consent=True), 403
            )
        self.route.connect.assert_not_awaited()

    async def test_credentials_stay_local(self):
        key = "synthetic-" + "x" * 32
        data = dict(op="configure", key=key)
        await self.call(PATH, data, 403)
        status = await self.call(PATH, dict(data, confirmed=True))
        self.assertTrue(status["saved"])
        self.assertNotIn(key, str(status))
        self.assertNotIn(key.encode(), self.route.keys.path.read_bytes())
        self.assertEqual(Realtime(self.folder).key(), key)
        with patch.dict("os.environ", {"OPENAI_API_KEY": ""}):
            status = await self.call(PATH, dict(data, key="", confirmed=True))
            self.assertFalse(status["configured"])
            with self.assertRaisesRegex(Failure, "realtime_key"):
                await self.route.connect(SDP, "example")

    async def test_gateway(self):
        self.route.configure("example-" + "y" * 24)
        with patch("assistant.adapters.realtime.aiohttp.ClientSession") as mock:
            client = MagicMock()
            mock.return_value.__aenter__.return_value = client
            response = client.post.return_value.__aenter__.return_value
            response.status = 201
            response.text.return_value = SDP
            self.assertEqual(await self.route.connect(SDP, "sample"), SDP)
            args, kwargs = client.post.call_args
            self.assertEqual(args, (URL,))
            self.assertFalse(kwargs["allow_redirects"])
            config = json.loads(kwargs["data"]._fields[1][2])
            self.assertEqual(config["model"], MODEL)
            vad = config["audio"]["input"]["turn_detection"]
            self.assertEqual(vad["type"], "semantic_vad")
            self.assertTrue(vad["interrupt_response"] and vad["create_response"])
            response.status = 429
            with self.assertRaisesRegex(Failure, "realtime_limit"):
                await self.route.connect(SDP, "sample")

    async def test_review_dynamic_turns(self):
        lines = []
        for i in range(6):
            lines.extend(
                [dict(role="assistant", text=f"问题 {i}"), dict(role="user", text=f"回答 {i}")]
            )
        lines.extend([dict(role="user", text="补充"), dict(role="assistant", text="再见")])
        body = dict(self.base, op="finish", mode="video", seconds=78, lines=lines)
        await self.call(PATH, dict(body, lines=[dict(role="system", text="bad")]), 400)
        item = (await self.call(PATH, body))["session"]
        self.assertEqual(item["data"]["phase"], "done")
        self.assertEqual(len(item["data"]["turns"]), 6)
        self.assertIn("补充", item["data"]["turns"][-1]["answer"])
        self.assertEqual(item["data"]["closing"], "再见")
        await self.call(PATH, body, 409)
        result = await self.invoke("export", dict(id=item["id"], rev=item["rev"]))
        from pathlib import Path

        report = Path(result["path"]).read_text(encoding="utf8")
        for part in ("视频面试", "问题 5", "补充", "再见"):
            self.assertIn(part, report)
