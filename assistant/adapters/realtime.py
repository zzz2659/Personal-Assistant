"""Audio-only WebRTC negotiation. Credentials stay in the local server."""
import json
import os
import re

import aiohttp

from assistant.adapters.storage.career_tools import Records
from assistant.contracts.ports import Failure

MODEL = "gpt-realtime-2.1"
URL = "https://api.openai.com/v1/realtime/calls"


class Realtime:
    def __init__(self, folder):
        self.keys = Records(folder, "interview-realtime")

    def key(self):
        rows = self.keys.read()
        return rows[0]["value"] if rows else os.environ.get("OPENAI_API_KEY", "").strip()

    def configure(self, key):
        if not isinstance(key, str) or (key and not re.fullmatch(r"[\x21-\x7e]{16,512}", key)):
            raise Failure("provider_key")
        self.keys.write([dict(value=key)] if key else [])

    def status(self):
        return dict(configured=bool(self.key()), saved=bool(self.keys.read()), model=MODEL)

    async def connect(self, offer, instructions):
        key = self.key()
        if not key:
            raise Failure("realtime_key")
        session = dict(
            type="realtime",
            model=MODEL,
            instructions=instructions,
            output_modalities=["audio"],
            audio=dict(
                input=dict(
                    transcription=dict(model="gpt-transcribe", languages=["zh"]),
                    turn_detection=dict(
                        type="semantic_vad",
                        eagerness="auto",
                        create_response=True,
                        interrupt_response=True,
                    ),
                ),
                output=dict(voice="marin"),
            ),
        )
        form = aiohttp.FormData()
        form.add_field("sdp", offer, content_type="application/sdp")
        form.add_field("session", json.dumps(session), content_type="application/json")
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as client:
                async with client.post(
                    URL,
                    data=form,
                    allow_redirects=False,
                    headers={"Authorization": "Bearer " + key, "Accept": "application/sdp"},
                ) as response:
                    if response.status in (401, 403):
                        raise Failure("realtime_key")
                    if response.status == 429:
                        raise Failure("realtime_limit")
                    if response.status not in (200, 201):
                        raise Failure("realtime_connect")
                    answer = await response.text()
                    if not answer.startswith("v=0") or "m=audio " not in answer:
                        raise Failure("realtime_connect")
                    return answer
        except (aiohttp.ClientError, TimeoutError, UnicodeError, ValueError):
            raise Failure("realtime_connect") from None
