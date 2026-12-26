"""Hermes-compatible named providers, encrypted per Windows user."""
from dataclasses import dataclass, asdict
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
from uuid import uuid4

import win32crypt

from assistant.contracts.ports import Failure
from . import endpoint

PRESETS = {
    "通义千问 · 北京": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "Kimi · 国内": "https://api.moonshot.cn/v1",
    "智谱 GLM": "https://open.bigmodel.cn/api/paas/v4",
    "硅基流动": "https://api.siliconflow.cn/v1",
    "OpenRouter": "https://openrouter.ai/api/v1",
    "Ollama · 本机": "http://127.0.0.1:11434/v1",
    "LM Studio · 本机": "http://127.0.0.1:1234/v1",
}


def valid_model(value):
    return (
        isinstance(value, str)
        and 0 < len(value) <= 220
        and re.fullmatch(r"[\w./:@+~-]+", value)
        and not re.search(r"sk-[\w-]{16,}", value)
    )


def route_id(uid, model):
    return f"custom:{uid}:{model}"


@dataclass(frozen=True)
class Provider:
    id: str
    name: str
    base_url: str
    models: tuple[str, ...]
    key: str

    def public(self):
        return dict(
            id=self.id,
            name=self.name,
            base_url=self.base_url,
            models=list(self.models),
            has_key=bool(self.key),
        )


def normalize(uid, name, url, models):
    # Load only this entry via the pinned Hermes checkout. No global config or credentials.
    from hermes_cli.config_providers import providers_dict_to_custom_providers

    entries = providers_dict_to_custom_providers(
        {
            uid: {
                "name": name,
                "api": url,
                "transport": "chat_completions",
                "models": {m: {} for m in models},
            }
        }
    )
    if not entries or entries[0].get("api_mode") != "chat_completions":
        raise Failure("provider_config")
    entry = entries[0]
    if entry["base_url"] != url or set(entry.get("models", {})) != set(models):
        raise Failure("provider_config")
    return entry["base_url"], tuple(entry["models"])


class Providers:
    presets = PRESETS

    def __init__(self, folder: Path, transport=endpoint.request):
        self.path = folder / "providers.dpapi"
        self.transport = transport
        self._records = {}
        self._routes = {}
        self.locked = False
        if self.path.exists():
            try:
                raw = win32crypt.CryptUnprotectData(self.path.read_bytes(), None, None, None, 1)[1]
                records = [
                    Provider(**{**row, "models": tuple(row["models"])}) for row in json.loads(raw)
                ]
                self._activate({p.id: p for p in records})
            except Exception:
                # Never replace a file this account cannot read. Leave built-in providers usable.
                self.locked = True

    def _activate(self, records):
        self._records = records
        self._routes = {route_id(p.id, m): (p, m) for p in records.values() for m in p.models}

    def _write(self, records):
        if self.locked:
            raise Failure("provider_storage")
        tmp = self.path.with_suffix(f".{uuid4().hex}.tmp")
        try:
            raw = json.dumps([asdict(p) for p in records.values()]).encode()
            tmp.write_bytes(
                win32crypt.CryptProtectData(
                    raw, "Personal Assistant providers", None, None, None, 1
                )
            )
            os.replace(tmp, self.path)
        except Exception:
            raise Failure("provider_storage") from None
        finally:
            tmp.unlink(missing_ok=True)
        self._activate(records)

    def catalog(self):
        return [item.public() for item in self._records.values()]

    def available(self):
        return tuple(self._routes)

    def _connection(self, data):
        uid = data.get("id")
        old = None
        if uid is not None:
            if not isinstance(uid, str) or uid not in self._records:
                raise Failure("missing")
            old = self._records[uid]
        base = endpoint.base_url(data.get("base_url", old.base_url if old else ""))
        # Never forward a saved credential to a different URL, including a different path.
        if old and base != old.base_url:
            raise Failure("provider_changed")
        key = data.get("key", "")
        if not isinstance(key, str) or not re.fullmatch(r"[\x21-\x7e]{0,1024}", key):
            raise Failure("provider_key")
        key = key or (old.key if old else "")
        if not key and urlsplit(base).hostname not in endpoint.LOCAL:
            raise Failure("provider_key")
        return base, key

    async def discover(self, data):
        if not data.keys() <= {"id", "base_url", "key"}:
            raise Failure("invalid")
        base, key = self._connection(data)
        response = await self.transport(base, key)
        rows = response.get("data")
        if not isinstance(rows, list):
            raise Failure("provider_list")
        names = sorted(
            {
                row.get("id")
                for row in rows
                if isinstance(row, dict)
                and valid_model(row.get("id"))
                and (not key or key not in row["id"])
            }
        )
        if not names:
            raise Failure("provider_list")
        return {"models": names}

    def save(self, data):
        if not data.keys() <= {"id", "name", "base_url", "key", "models"}:
            raise Failure("invalid")
        base, key = self._connection(data)
        uid = data.get("id") or uuid4().hex
        name = data.get("name")
        if (
            not isinstance(name, str)
            or not re.fullmatch(r"[\w .·()（）-]{1,40}", name)
            or not name.strip()
            or re.search(r"sk-[\w-]{16,}", name)
        ):
            raise Failure("provider_name")
        name = name.strip()
        if name.casefold() in {"gpt", "deepseek", "openai · codex"} or any(
            p.id != uid and p.name.casefold() == name.casefold() for p in self._records.values()
        ):
            raise Failure("provider_duplicate")
        models = data.get("models")
        if (
            not isinstance(models, list)
            or not 1 <= len(models) <= 64
            or not all(map(valid_model, models))
        ):
            raise Failure("provider_model")
        if key and (key in name or key in base or any(key in m for m in models)):
            raise Failure("provider_key")
        url, models = normalize(uid, name, base, tuple(dict.fromkeys(models)))
        entry = Provider(uid, name, url, models, key)
        self._write({**self._records, uid: entry})
        return entry.public()

    def remove(self, data):
        if (
            set(data) != {"id"}
            or not isinstance(data["id"], str)
            or data["id"] not in self._records
        ):
            raise Failure("missing")
        self._write({k: v for k, v in self._records.items() if k != data["id"]})
        return {"removed": True}

    async def complete(self, text, history, model, instruction):
        if model not in self._routes:
            raise Failure("unsupported")
        entry, remote = self._routes[model]
        result = await self.transport(
            entry.base_url,
            entry.key,
            {
                "model": remote,
                "stream": False,
                "messages": [
                    {"role": "system", "content": instruction},
                    *history,
                    {"role": "user", "content": text},
                ],
            },
        )
        try:
            choice = result["choices"][0]
            if choice.get("finish_reason") == "length":
                raise Failure("provider_length")
            content = choice["message"]["content"]
            if isinstance(content, str) and content.strip():
                if entry.key and entry.key in content:
                    raise Failure("provider_response")
                return content.strip()
        except (KeyError, TypeError, IndexError, AttributeError):
            pass
        raise Failure("provider_response")
