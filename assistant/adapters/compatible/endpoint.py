"""Transport for named, user-configured endpoints. No environment keys, proxies or redirects."""
import asyncio
import ipaddress
import json
import re
import socket
from urllib.parse import urlsplit

import aiohttp

from assistant.contracts.ports import Failure

LOCAL = {"localhost", "127.0.0.1", "::1"}


def public(address):
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def base_url(raw):
    if not isinstance(raw, str) or len(raw) > 512:
        raise Failure("provider_url")
    raw = raw.strip().rstrip("/")
    if not re.fullmatch(r"[A-Za-z0-9_./:\[\]-]+", raw) or re.search(r"sk-[\w-]{16,}", raw):
        raise Failure("provider_url")
    try:
        parts = urlsplit(raw)
        host = parts.hostname
        port = parts.port
        if (
            not host
            or parts.netloc.endswith(":")
            or port in (0, 9144)
            or parts.scheme not in ("http", "https")
            or ".." in parts.path.split("/")
            or "." in parts.path.split("/")
            or "//" in parts.path
        ):
            raise ValueError()
        if host not in LOCAL:
            if parts.scheme != "https":
                raise ValueError()
            try:
                ip = ipaddress.ip_address(host)
            except ValueError:
                if (
                    "." not in host
                    or not re.fullmatch(r"[a-z0-9.-]+", host)
                    or host.endswith(".local")
                ):
                    raise ValueError() from None
                # Reject alternative numeric spellings which a resolver could interpret as IPs.
                if re.fullmatch(r"[0-9.]+", host):
                    raise ValueError()
            else:
                if not public(ip):
                    raise ValueError()
    except ValueError:
        raise Failure("provider_url") from None
    path = parts.path.removesuffix("/chat/completions").removesuffix("/models")
    return f"{parts.scheme}://{parts.netloc.lower()}{path or '/v1'}"


class PublicResolver(aiohttp.resolver.ThreadedResolver):
    """Check the numeric addresses the connector actually uses, not a separate preflight."""

    async def resolve(self, host, port=0, family=socket.AF_INET):
        results = await super().resolve(host, port, family)
        if not results or any(not public(r["host"]) for r in results):
            raise Failure("provider_url")
        return results


async def request(base, key, payload=None):
    parsed = urlsplit(base)
    # A literal loopback address avoids resolving 'localhost' through DNS.
    if parsed.hostname == "localhost":
        base = base.replace("://localhost", "://127.0.0.1", 1)
    headers = {"Accept": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    listing = payload is None
    status = {
        400: "request",
        401: "key",
        402: "balance",
        403: "access",
        404: "path",
        405: "path",
        413: "size",
        422: "request",
        429: "rate",
    }
    try:
        connector = aiohttp.TCPConnector(resolver=PublicResolver())
        timeout = aiohttp.ClientTimeout(total=20 if listing else 135, connect=10)
        async with aiohttp.ClientSession(
            connector=connector,
            timeout=timeout,
            trust_env=False,
            cookie_jar=aiohttp.DummyCookieJar(),
        ) as client:
            async with client.request(
                "GET" if listing else "POST",
                base + ("/models" if listing else "/chat/completions"),
                json=payload,
                headers=headers,
                allow_redirects=False,
            ) as response:
                if response.status != 200:
                    code = (
                        "redirect"
                        if 300 <= response.status < 400
                        else status.get(response.status, "server")
                    )
                    raise Failure("provider_" + code)
                content = bytearray()
                async for chunk in response.content.iter_chunked(65536):
                    content.extend(chunk)
                    if len(content) > 8 * 1024 * 1024:
                        raise Failure("provider_size")
                obj = json.loads(content)
                if not isinstance(obj, dict):
                    raise Failure("provider_response")
                return obj
    except (ValueError, TypeError, RecursionError):
        raise Failure("provider_response") from None
    except asyncio.TimeoutError:
        raise Failure("provider_timeout") from None
    except (aiohttp.ClientError, OSError):
        raise Failure("provider_network") from None
