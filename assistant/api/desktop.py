"""Loopback-only HTTP boundary. Static routes map to the same use cases as v1."""
import asyncio
from assistant.adapters.documents.career import extract
from aiohttp import web
from markdown_it import MarkdownIt
from assistant.contracts.ports import Failure, integer, string

GRANTS = frozenset(
    {
        "chat",
        "github.plan",
        "codex.read",
        "codex.copy",
        "documents.write",
        "career.compare",
        "career.local",
        "agent.local",
        "career.accounts",
        "career.search",
        "career.apply",
        "career.boss",
    }
)
MARKDOWN = (
    MarkdownIt("commonmark", {"html": False, "breaks": True}).enable("table").disable("image")
)
ALIASES = {
    "/send": "chat.send",
    "/codex/list": "codex.list",
    "/codex/preview": "codex.preview",
    "/codex/share": "codex.share",
    "/codex/export": "codex.export",
}
STATUS = {
    **{
        f"provider_{code}": 400
        for code in ("url", "key", "name", "model", "duplicate", "changed", "config")
    },
    "provider_storage": 500,
    **{k: 400 for k in ("portal", "identifier", "duplicate", "query")},
    "edge": 503,
    "joburl": 400,
    "jobpage": 409,
    "applyedge": 409,
    "boss_login": 409,
    "boss_verification": 409,
    "boss_cancelled": 409,
    "boss_account": 409,
    "boss_target": 409,
    "boss_page": 409,
    "form": 409,
    "changedform": 409,
    "sent": 409,
    "incomplete": 400,
    "applyerror": 502,
    "linked": 409,
    "document": 422,
    "invalid": 400,
    "unsupported": 400,
    "forbidden": 403,
    "missing": 404,
    "busy": 409,
    "conflict": 409,
    "expired": 410,
    "large": 413,
    "empty": 422,
    "contract": 500,
}
HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; object-src 'none'",
}


def _number(request, key, default=None, maximum=2**63 - 1):
    raw = request.query.get(key)
    if raw is None and default is not None:
        return default
    if not raw or len(raw) > 19 or not raw.isascii() or not raw.isdigit():
        raise Failure("invalid")
    return integer(int(raw), 1, maximum)


def create_app(
    assets,
    host,
    chat,
    bridge,
    actions,
    *,
    applications=None,
    scheduler=None,
    boss=None,
    voice=None,
    calls=None,
    streaming=None,
    deepseek=None,
    providers=None,
):
    @web.middleware
    async def guard(r, handler):
        origin = r.headers.get("Origin")
        if (
            r.remote != "127.0.0.1"
            or r.secure
            or r.host != host
            or (origin is not None and origin != "http://" + host)
            or r.headers.get("Sec-Fetch-Site") == "cross-site"
        ):
            raise web.HTTPForbidden()
        if r.method == "POST" and (not origin or r.content_type != "application/json"):
            raise web.HTTPForbidden()
        try:
            response = await handler(r)
        except Failure as exc:
            response = web.json_response({"error": exc.code}, status=STATUS.get(exc.code, 502))
        if not response.prepared:
            response.headers.update(HEADERS)
            if r.path == "/career":
                response.headers["Content-Security-Policy"] += "; connect-src 'self' ws://" + host
        return response

    async def asset(r):
        return web.FileResponse(
            assets
            / {
                "/": "index.html",
                "/app.js": "app.js",
                "/providers.js": "providers.js",
                "/career": "career.html",
                "/career-profile.js": "career-profile.js",
                "/agent.js": "agent.js",
                "/agent.css": "agent.css",
                "/voice.js": "voice.js",
                "/interview-call.js": "interview-call.js",
                "/interview-call.css": "interview-call.css",
                "/mic.js": "mic.js",
                "/voice.css": "voice.css",
                "/career-apply.js": "career-apply.js",
                "/career-tools.js": "career-tools.js",
                "/career-boss.js": "career-boss.js",
                "/career-boss.css": "career-boss.css",
                "/career.js": "career.js",
                "/career.css": "career.css",
                "/github.js": "github.js",
                "/style.css": "style.css",
                "/shell.css": "shell.css",
            }[r.path]
        )

    async def health(r):
        return web.json_response({"service": "personal-assistant-p0", "desktop": True})

    async def state(r):
        return web.json_response(
            dict(
                **chat.state(),
                providers=providers.catalog() if providers else [],
                desktop=True,
                url="",
                paired=False,
                fingerprint="",
            )
        )

    async def history(r):
        thread = _number(r, "id")
        if r.path == "/history":
            return web.json_response(chat.store.messages(thread))
        limit = _number(r, "limit", 50, 100)
        before = _number(r, "before") if "before" in r.query else None
        page = chat.store.page(thread, limit, before)
        if r.query.get("format") == "markdown":
            for item in page["messages"]:
                if item["role"] == "assistant" and len(item["content"]) <= 60000:
                    item["html"] = MARKDOWN.render(item["content"])
        return web.json_response(page)

    async def capabilities(r):
        return web.json_response({"api": 1, "mode": "desktop", "actions": actions.describe(GRANTS)})

    async def provider_list(r):
        return web.json_response(
            dict(presets=providers.presets, providers=providers.catalog(), locked=providers.locked)
        )

    async def change_provider(r):
        try:
            body = await r.json()
        except (ValueError, TypeError, LookupError):
            raise Failure("invalid") from None
        if not isinstance(body, dict):
            raise Failure("invalid")
        op = r.match_info["op"]
        if op == "discover":
            result = await providers.discover(body)
        elif op == "save":
            result = providers.save(body)
        else:
            result = providers.remove(body)
        return web.json_response(result)

    async def configure_deepseek(r):
        try:
            data = await r.json()
        except (ValueError, TypeError, LookupError):
            raise Failure("invalid") from None
        if not isinstance(data, dict) or set(data) - {"key"}:
            raise Failure("invalid")
        return web.json_response({"models": await deepseek.configure(data.get("key"))})

    async def import_material(r):
        if "career.local" not in GRANTS:
            raise Failure("forbidden")
        if r.content_length is None or r.content_length > 7 * 1024 * 1024:
            raise Failure("large")
        try:
            body = await r.clone(client_max_size=7 * 1024 * 1024).json()
        except (ValueError, TypeError, LookupError):
            raise Failure("invalid") from None
        if not isinstance(body, dict):
            raise Failure("invalid")
        return web.json_response(await asyncio.to_thread(extract, body))

    async def stream_voice(r):
        if (
            not streaming
            or "career.local" not in GRANTS
            or r.headers.get("Origin") != "http://" + host
        ):
            raise Failure("forbidden")
        ws = web.WebSocketResponse(max_msg_size=8192, compress=False)
        await ws.prepare(r)

        async def read():
            message = await ws.receive()
            if message.type == web.WSMsgType.BINARY:
                return message.data
            return None

        try:
            key = await asyncio.wait_for(ws.receive_json(), 4)
            await streaming.run(key, read, ws.send_json)
        except (Failure, ValueError, TypeError, TimeoutError, OSError, RuntimeError):
            await ws.close(code=1008)
        finally:
            await ws.close()
        return ws

    async def realtime_interview(r):
        if not calls or "career.local" not in GRANTS:
            raise Failure("forbidden")
        limit = 1024 * 1024
        if r.content_length is None or r.content_length > limit:
            raise Failure("large")
        try:
            body = await r.clone(client_max_size=limit).json()
        except (ValueError, TypeError, LookupError):
            raise Failure("invalid") from None
        if not isinstance(body, dict):
            raise Failure("invalid")
        return web.json_response(await calls.invoke(body))

    async def interview_voice(r):
        if not voice or "career.local" not in GRANTS:
            raise Failure("forbidden")
        limit = 6 * 1024 * 1024
        if r.content_length is None or r.content_length > limit:
            raise Failure("large")
        try:
            body = await r.clone(client_max_size=limit).json()
        except (ValueError, TypeError, LookupError):
            raise Failure("invalid") from None
        if (
            streaming
            and isinstance(body, dict)
            and body.get("op") == "speak"
            and set(body) == {"op", "id", "rev", "index"}
        ):
            await streaming.warm({k: body[k] for k in ("id", "rev", "index")})
        return web.json_response(await voice.invoke(body))

    async def application_resume(r):
        if "career.apply" not in GRANTS or not applications:
            raise Failure("forbidden")
        if r.content_length is None or r.content_length > 7 * 1024 * 1024:
            raise Failure("large")
        try:
            body = await r.clone(client_max_size=7 * 1024 * 1024).json()
        except (ValueError, TypeError):
            raise Failure("invalid")
        return web.json_response(await applications.upload(body))

    async def invoke(r):
        try:
            body = await r.json()
        except (ValueError, TypeError, LookupError):
            raise Failure("invalid") from None
        if not isinstance(body, dict):
            raise Failure("invalid")
        if r.path in ALIASES:
            name = ALIASES[r.path]
        else:
            if set(body) != {"action", "input"}:
                raise Failure("invalid")
            name = string(body["action"], 80)
            body = body["input"]
        return web.json_response(await actions.invoke(name, body, GRANTS))

    async def shutdown(app):
        await chat.drain()

    async def cleanup(app):
        if applications:
            await applications.close()
        bridge.clear()
        chat.model.close()
        chat.store.close()

    app = web.Application(middlewares=[guard], client_max_size=65536)
    if boss:
        app.on_startup.append(boss.start)
        app.on_shutdown.append(boss.stop)
        app.on_cleanup.append(boss.cleanup)
    if scheduler:
        app.on_startup.append(scheduler.start)
        app.on_shutdown.append(scheduler.stop)
    app.on_shutdown.append(shutdown)
    if streaming:
        app.on_cleanup.append(streaming.close)
    app.on_cleanup.append(cleanup)
    if providers is not None:
        app.router.add_get("/v1/providers", provider_list)
        app.router.add_post("/v1/providers/{op:discover|save|remove}", change_provider)
    if deepseek is not None:
        app.router.add_post("/v1/deepseek", configure_deepseek)
    app.router.add_get("/v1/career/stream", stream_voice)
    app.router.add_post("/v1/career/voice", interview_voice)
    app.router.add_post("/v1/career/realtime", realtime_interview)
    app.router.add_post("/v1/career/resume", application_resume)
    app.router.add_post("/v1/career/import", import_material)
    for path in (
        "/career",
        "/career-profile.js",
        "/agent.js",
        "/agent.css",
        "/voice.js",
        "/interview-call.js",
        "/interview-call.css",
        "/mic.js",
        "/voice.css",
        "/career-apply.js",
        "/career-tools.js",
        "/career-boss.js",
        "/career-boss.css",
        "/career.js",
        "/career.css",
        "/",
        "/app.js",
        "/providers.js",
        "/github.js",
        "/style.css",
        "/shell.css",
    ):
        app.router.add_get(path, asset)
    for path, handler in {
        "/health": health,
        "/state": state,
        "/history": history,
        "/v1/history": history,
        "/v1/capabilities": capabilities,
    }.items():
        app.router.add_get(path, handler)
    for path in (*ALIASES, "/v1/invoke"):
        app.router.add_post(path, invoke)
    return app
