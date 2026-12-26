"""Fixed origin, current Windows account only. Never return provider error bodies."""
import asyncio
import json
import os
from pathlib import Path
import re
from uuid import uuid4

import httpx
import win32crypt

from assistant.contracts.ports import Failure

BASE = "https://api.deepseek.com"
SUPPORTED = (
    "deepseek-flash",
    "deepseek-v4-pro",
    "deepseek-v4-flash",
    "deepseek-chat",
    "deepseek-reasoner",
)


class Vault:
    def __init__(self, folder: Path):
        self.path = folder / "deepseek.dpapi"

    def read(self):
        try:
            raw = win32crypt.CryptUnprotectData(self.path.read_bytes(), None, None, None, 1)[1]
            data = json.loads(raw)
            return data["key"], tuple(x for x in data["models"] if x in SUPPORTED)
        except Exception:
            raise Failure("ds_key") from None

    def save(self, key, models):
        tmp = self.path.with_suffix("." + uuid4().hex + ".tmp")
        try:
            raw = json.dumps({"key": key, "models": models}).encode()
            encrypted = win32crypt.CryptProtectData(raw, "Personal Assistant", None, None, None, 1)
            tmp.write_bytes(encrypted)
            os.replace(tmp, self.path)
        except Exception:
            raise Failure("ds_storage") from None
        finally:
            tmp.unlink(missing_ok=True)


class DeepSeek:
    def __init__(self, folder, transport=None):
        self.vault = Vault(folder)
        self.transport = transport
        self.lock = asyncio.Lock()
        self.stamp = None
        self.catalog = ()

    def available(self):
        try:
            stamp = self.vault.path.stat().st_mtime_ns
            if stamp != self.stamp:
                self.catalog = self.vault.read()[1]
                self.stamp = stamp
            return self.catalog
        except (OSError, Failure):
            return ()

    async def request(self, key, body=None):
        try:
            async with asyncio.timeout(135), httpx.AsyncClient(
                timeout=httpx.Timeout(125, connect=12),
                trust_env=False,
                follow_redirects=False,
                headers={"Authorization": "Bearer " + key},
                transport=self.transport,
            ) as client:
                r = (
                    await client.get(BASE + "/models")
                    if body is None
                    else await client.post(BASE + "/chat/completions", json=body)
                )
                if r.status_code != 200:
                    code = {
                        400: "request",
                        401: "key",
                        402: "balance",
                        403: "access",
                        404: "model",
                        422: "request",
                        429: "rate",
                        500: "server",
                        503: "server",
                    }.get(r.status_code, "response")
                    raise Failure("ds_" + code)
                data = r.json()
                if not isinstance(data, dict):
                    raise Failure("ds_response")
                return data
        except (TimeoutError, httpx.TimeoutException):
            raise Failure("ds_timeout") from None
        except httpx.HTTPError:
            raise Failure("ds_network") from None
        except (ValueError, TypeError):
            raise Failure("ds_response") from None

    async def configure(self, key=None):
        if self.lock.locked():
            raise Failure("busy")
        async with self.lock:
            if key is None:
                key = self.vault.read()[0]
            if not isinstance(key, str) or not re.fullmatch(r"sk-[A-Za-z0-9_-]{16,200}", key):
                raise Failure("ds_key")
            response = await self.request(key)
            items = response.get("data")
            if not isinstance(items, list):
                raise Failure("ds_response")
            names = [row.get("id") for row in items if isinstance(row, dict)]
            selected = [m for m in SUPPORTED if m in names]
            if "deepseek-flash" in selected and "deepseek-v4-flash" in selected:
                selected.remove("deepseek-v4-flash")
            if not selected:
                raise Failure("ds_model")
            self.vault.save(key, selected)
            self.stamp = None
            return self.available()

    async def complete(self, text, history, model, instruction, *, max_tokens=None):
        key, models = self.vault.read()
        if model not in models:
            raise Failure("ds_model")
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": instruction},
                *history,
                {"role": "user", "content": text},
            ],
            "stream": False,
        }
        if model in ("deepseek-flash", "deepseek-v4-flash", "deepseek-v4-pro"):
            payload["thinking"] = {"type": "disabled"}
        if max_tokens:
            payload["max_tokens"] = max_tokens
        data = await self.request(key, payload)
        try:
            first = data["choices"][0]
            content = first["message"]["content"]
            if first.get("finish_reason") == "length":
                raise Failure("ds_length")
            if isinstance(content, str) and content.strip():
                return content.strip()
        except (IndexError, KeyError, TypeError):
            pass
        raise Failure("ds_response")
