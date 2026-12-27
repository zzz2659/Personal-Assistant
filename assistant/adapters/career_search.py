"""Public keyword searches only. No browser identity or automatic visits to result links."""
import asyncio
import json
import os
import re
import subprocess
import sys
from datetime import date
from urllib.parse import urlsplit, parse_qsl, urlencode, urlunsplit
import httpx
from defusedxml import ElementTree
from assistant.contracts.ports import Failure, string
from assistant.adapters.storage.career_tools import portal


def public_terms(value, limit=56):
    text = string(value, limit)
    if not re.fullmatch(r"[\w .+#\-（）()]+", text) or re.search(r"\d{7}|sk-|密码|验证码|手机号", text, re.I):
        raise Failure("query")
    return text


def clean_link(link):
    if not isinstance(link, str) or len(link) > 1000 or re.search(r"[\s\\\x00-\x1f]", link):
        return None
    try:
        u = urlsplit(link)
        portal(u.scheme + "://" + u.netloc)
        if u.hostname == "zhipin.com" or u.hostname.endswith(".zhipin.com"):
            return None
        keep = [
            (k, v)
            for k, v in parse_qsl(u.query)
            if not k.lower().startswith("utm_")
            and k.lower() not in ("from", "ref", "spm", "source", "tracking")
        ]
        if any(
            re.search("token|password|redirect|session|auth|cookie|email|phone", k, re.I)
            for k, v in keep
        ):
            return None
        return urlunsplit(
            ("https", u.hostname, u.path.rstrip("/") or "/", urlencode(sorted(keep)), "")
        )
    except (Failure, ValueError):
        return None


def filtered(hits, kind, host, company):
    seen = set()
    output = []
    for item in hits:
        url = clean_link(item.get("url"))
        if not url:
            continue
        hostname = urlsplit(url).hostname
        official = bool(host and hostname == host)
        title = str(item.get("title") or "").strip()[:130]
        snippet = str(item.get("description") or "").strip()[:340]
        text = title + " " + snippet
        if not title:
            continue
        if kind == "internships":
            if not official or not re.search(r"实习|intern\b|internship|校招|校园招聘", text, re.I):
                continue
            label = "官网实习线索" if re.search(r"实习|intern\b|internship", title, re.I) else "招聘入口"
        else:
            if not re.search(r"面试|面经|一面|二面|笔试|interview|招聘流程", text, re.I):
                continue
            if not official and company.casefold() not in text.casefold():
                continue
            label = "官网线索" if official else "公开资料 · 待核实"
        ids = [
            (k.lower(), v)
            for k, v in parse_qsl(urlsplit(url).query)
            if k.lower() in ("jobid", "job_id", "positionid", "position_id")
        ]
        key = (hostname, tuple(ids)) if ids else url
        if key in seen:
            continue
        seen.add(key)
        output.append(dict(title=title, url=url, summary=snippet, label=label))
    return output[:14]


async def rss(query):
    async with httpx.AsyncClient(timeout=7, trust_env=False, follow_redirects=False) as client:
        async with client.stream(
            "GET", "https://cn.bing.com/search", params={"q": query, "format": "rss"}
        ) as r:
            r.raise_for_status()
            data = bytearray()
            async for part in r.aiter_bytes():
                data.extend(part)
                if len(data) > 800000:
                    raise ValueError()
    return [
        dict(
            title=i.findtext("title"), url=i.findtext("link"), description=i.findtext("description")
        )
        for i in ElementTree.fromstring(data).findall("./channel/item")[:15]
    ]


async def hermes(root, query):
    """Hermes' optional DDGS worker in its own process, with a bounded lifetime."""
    repo = root / "hermes-agent"
    env = {
        k: os.environ[k]
        for k in ("PATH", "TEMP", "TMP", "SYSTEMROOT", "WINDIR", "LOCALAPPDATA")
        if k in os.environ
    }
    env.update(PYTHONPATH=str(repo), PYTHONUTF8="1", PYTHONNOUSERSITE="1")
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-B",
        str(repo / "plugins/web/ddgs/_search_worker.py"),
        env=env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        data, _ = await asyncio.wait_for(
            proc.communicate(json.dumps(dict(query=query, safe_limit=10)).encode()), 11
        )
        payload = json.loads(data)
        if not payload.get("ok"):
            raise ValueError()
        return payload["results"]
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


class PublicSearch:
    def __init__(self, root):
        self.root = root
        self.lock = asyncio.Lock()

    async def invoke(self, body):
        kind = body.get("kind")
        if kind not in ("internships", "research") or body.get("consent") is not True:
            raise Failure("forbidden")
        company = public_terms(body.get("company"), 32)
        term = public_terms(body.get("term"))
        host = urlsplit(portal(body["site"])).hostname if body.get("site") else ""
        if kind == "internships" and not host:
            raise Failure("portal")
        if host == "zhipin.com" or host.endswith(".zhipin.com"):
            raise Failure("portal")
        if self.lock.locked():
            raise Failure("busy")
        terms = (
            [f"site:{host} {term} 实习生", company + "实习生招聘"]
            if kind == "internships"
            else [company + term + "面经", company + "面试流程", f"{company} {term} 面试题"]
        )
        async with self.lock:
            try:
                async with asyncio.timeout(14):
                    sources = await asyncio.gather(
                        *(rss(q) for q in terms),
                        hermes(self.root, terms[0]),
                        return_exceptions=True,
                    )
            except TimeoutError:
                raise Failure("search") from None
        good = [s for s in sources if isinstance(s, list)]
        if not good:
            raise Failure("search")
        rows = filtered(
            [row for batch in good for row in batch if isinstance(row, dict)], kind, host, company
        )
        return dict(rows=rows, partial=len(good) < len(sources), date=date.today().isoformat())
