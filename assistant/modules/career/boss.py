"""Per-account BOSS shortlists. A clock can read vacancies, never authorize a message."""
import asyncio
from contextlib import suppress
from datetime import datetime
from time import monotonic
from uuid import uuid4

from assistant.adapters.boss import BossEdge
from assistant.adapters.hermes.timers import Timers
from assistant.adapters.storage.career_tools import Accounts, Board, Records
from assistant.contracts.ports import Failure, string
from assistant.domains.career.boss import (
    DEFAULT,
    shortlist,
    preferences,
    recent,
    observed,
    visible_rows,
)
from assistant.domains.career.portals import PORTALS, same_portal

SITE = "BOSS 直聘"
URL = PORTALS[SITE]
SKIP_REASONS = {
    "boss_target": "未能确认接收人",
    "boss_page": "无法读取岗位详情",
    "boss_contacted": "官网显示已沟通",
    "boss_check_job": "官网岗位名称与推荐记录不一致或未显示",
    "boss_check_company": "未找到匹配的官网公司信息",
    "boss_check_entry": "未找到唯一可用的沟通入口",
    "boss_check_scroll": "招聘者区域未显示，请保持专用 Edge 窗口可见",
    "boss_check_recipient": "无法从岗位正文确认唯一招聘者",
}


class Boss:
    def __init__(self, folder):
        self.timers = Timers(folder, "boss-timers")
        self.library = None
        self.accounts, self.board = Accounts(folder), Board(folder)
        self.store = Records(folder, "career-boss")
        self.greetings = Records(folder, "career-boss-greeting")
        self.edge = BossEdge(folder)
        self.lock = asyncio.Lock()
        self.ticket = self.worker = None
        self.cancel = False
        self.progress = {}
        self.verified_uid = None

    def report(self, stage, index=0, total=0, count=0):
        self.progress = dict(stage=stage, index=index, total=total, count=count)

    def account(self):
        matches = [a for a in self.accounts.read() if same_portal(a, SITE, URL)]
        if len(matches) > 1 or any(a["url"] != URL or a["site"] != SITE for a in matches):
            raise Failure("conflict")
        return matches[0] if matches else None

    def load(self, account):
        uid = account["id"] if account else ""
        return next(
            (r for r in self.store.read() if r["account"] == uid),
            dict(
                account=uid,
                user="",
                settings=dict(DEFAULT),
                day="",
                last="",
                attempt="",
                issue="",
                seen=0,
                rows=[],
                revision="",
                shown=0,
            ),
        )

    def save(self, state):
        state["revision"] = uuid4().hex
        old = [r for r in self.store.read() if r["account"] != state["account"]]
        self.store.write([state, *old])

    @staticmethod
    def clock():
        return datetime.now().strftime("%Y-%m-%d %H:%M")

    def facts(self, state):
        custom = state["settings"]["facts"]
        return custom or (self.library.summary()[:12000] if self.library else "")

    def view(self, a, state):
        date = self.clock()[:10]
        greeting = next(
            (r["text"] for r in self.greetings.read() if r["account"] == state["account"]), ""
        )
        return dict(
            **{k: state[k] for k in ("revision", "settings", "user", "issue", "last")},
            facts=self.facts(state),
            alias=a["alias"] if a else "",
            bound=bool(a),
            busy=self.lock.locked(),
            verified=state.get("verified", "") if a and self.verified_uid == a["id"] else "",
            added=state.get("added", 0) if date == state["day"] else 0,
            shown=state["shown"] if date == state["day"] else 0,
            seen=state["seen"] if date == state["day"] else 0,
            rows=[
                dict(r, draft=greeting) if greeting and r["status"] == "new" else r
                for r in visible_rows(state, date)
                if r["status"] != "ignored"
            ]
        )

    async def login(self, a, state):
        self.report("login")
        try:
            user = await self.edge.login(a, state["user"], self.report)
            if self.account() != a:
                raise Failure("conflict")
            state.update(user=user, verified=self.clock(), issue="")
            self.verified_uid = a["id"]
            self.save(state)
        except Exception as exc:
            code = exc.code if isinstance(exc, Failure) else "boss_page"
            state.update(verified="", issue=code)
            self.save(state)
            raise Failure(code) from None
        finally:
            self.progress = {}
            await self.edge.close()

    async def scan(self, a, state, *, interactive=False):
        stamp = self.clock()
        day = stamp[:10]
        state.update(attempt=day, issue="interrupted", added=0)
        self.save(state)
        self.report("scan")
        try:
            user, cards, partial = await self.edge.read(
                a, state["settings"], state["user"], interactive=interactive, progress=self.report
            )
            if self.account() != a:
                raise Failure("conflict")
            if state["user"] and user != state["user"]:
                raise Failure("boss_account")
            self.report("matching", count=len(cards))
            if state["day"] != day:
                state["rows"] = [r for r in state["rows"] if r["status"] != "new"]
                state["shown"] = 0
            state["observed"] = observed(cards, state.get("observed", []), day)
            state["rows"] = visible_rows(state, day)
            ranked = shortlist(
                cards,
                dict(state["settings"], facts=self.facts(state)),
                [*state["rows"], *state["observed"]],
                self.board.read(),
                today=day,
            )
            room = max(0, state["settings"]["limit"] - state["shown"])
            # Keep old records without routing a new action to an expired row with the same ID.
            renewed = {r["id"] for r in ranked[:room]}
            if renewed:
                archived = [r for r in state["rows"] if r["id"] in renewed]
                state.setdefault("archive", []).extend(archived)
                state["rows"] = [r for r in state["rows"] if r["id"] not in renewed]
            for row in ranked[:room]:
                state["rows"].append(dict(row, status="new", day=day, incoming="", resume=False))
                state["shown"] += 1
            state.update(
                day=day,
                user=user,
                last=self.clock(),
                verified=self.clock(),
                seen=len(cards),
                added=min(room, len(ranked)),
                issue="boss_partial" if partial else "",
            )
            self.verified_uid = a["id"]
            self.save(state)
        except Exception as exc:
            state["issue"] = exc.code if isinstance(exc, Failure) else "boss_page"
            if state["issue"] in (
                "boss_login",
                "boss_account",
                "boss_cancelled",
                "boss_verification",
            ):
                state["verified"] = ""
            self.save(state)
            raise Failure(state["issue"]) from None
        finally:
            self.progress = {}
            await self.edge.close()

    async def tick(self):
        if self.lock.locked() or not self.store.path.exists():
            return
        async with self.lock:
            a = self.account()
            if not a:
                return
            state = self.load(a)
            day = self.clock()[:10]
            prefs = state["settings"]
            if prefs["enabled"] and state["user"] and state["last"] and state["attempt"] != day:
                when = datetime.fromisoformat(day + " " + prefs["at"]).timestamp()
                due, _ = await self.timers.ready([dict(id="daily", due=when)])
                if "daily" in due and self.clock()[:10] == day:
                    await self.scan(a, state)

    async def loop(self):
        while True:
            with suppress(Exception):
                await self.tick()
            await asyncio.sleep(30)

    async def start(self, app):
        self.worker = asyncio.create_task(self.loop())

    async def stop(self, app):
        self.cancel = True
        self.worker.cancel()
        with suppress(asyncio.CancelledError):
            await self.worker

    async def cleanup(self, app):
        async with self.lock:
            await self.edge.shutdown()

    def find(self, state, uid):
        for row in visible_rows(state, self.clock()[:10]):
            if row["id"] == uid and row["status"] != "ignored":
                return row
        raise Failure("conflict")

    async def preview(self, body, state, a):
        if "ticket" in body:
            return self.revise_greetings(body, state, a)
        self.ticket = None
        self.cancel = False
        try:
            return await self.prepare(body, state, a)
        finally:
            self.progress = {}
            await self.edge.close()

    async def prepare(self, body, state, a):
        items = body.get("items")
        kind = body.get("kind")
        if not isinstance(items, list) or not 1 <= len(items) <= (50 if kind == "hello" else 1):
            raise Failure("invalid")
        selected, ids, people, skipped, ready, known = [], set(), set(), [], [], []
        for item in items:
            if not isinstance(item, dict):
                raise Failure("invalid")
            r = self.find(state, item.get("id"))
            if r["id"] in ids or not state["user"]:
                raise Failure("conflict")
            valid = (
                kind == "hello"
                and r["status"] == "new"
                and r["day"] == self.clock()[:10]
                or kind == "reply"
                and r["status"] == "reply"
                and r["incoming"]
                or kind == "resume"
                and r["status"] in ("sent", "reply")
                and not r["resume"]
            )
            if not valid:
                raise Failure("conflict")
            ids.add(r["id"])
            text = string(item.get("text"), 350 if kind == "hello" else 450)
            ready.append((r, text))
        if kind == "hello":
            people.update(
                (x["company"], x["recruiter"])
                for x in state["rows"]
                if x["status"] in ("sent", "reply", "unknown") and recent(x, self.clock()[:10])
            )
        for index, (r, text) in enumerate(ready, 1):
            if self.cancel or self.account() != a:
                raise Failure("conflict")
            name = r["recruiter"]
            if kind == "hello":
                self.report("review", index, len(ready))
                try:
                    name, _ = await self.edge.inspect(a, r, state["user"])
                except Failure as exc:
                    if exc.code not in SKIP_REASONS:
                        raise
                    if exc.code == "boss_contacted":
                        known.append(dict(r, detail="继续沟通"))
                    skipped.append(
                        dict(
                            id=r["id"],
                            title=r["title"],
                            company=r["company"],
                            reason=SKIP_REASONS[exc.code],
                        )
                    )
                    continue
                if not name or (r["company"], name) in people:
                    skipped.append(
                        dict(
                            id=r["id"],
                            title=r["title"],
                            company=r["company"],
                            reason="重复或已联系" if name else "未能确认接收人",
                        )
                    )
                    continue
            elif not name:
                raise Failure("boss_target")
            people.add((r["company"], name))
            selected.append(
                dict(
                    id=r["id"],
                    title=r["title"],
                    company=r["company"],
                    recruiter=name,
                    text=text,
                )
            )
        if self.cancel or self.account() != a:
            raise Failure("conflict")
        if known:
            state["observed"] = observed(known, state.get("observed", []), self.clock()[:10])
            state["rows"] = visible_rows(state, self.clock()[:10])
        verified = kind == "hello" and (selected or known) and self.verified_uid != a["id"]
        if verified:
            self.verified_uid = a["id"]
            state["verified"] = self.clock()
            if state["issue"] in ("boss_login", "boss_account", "boss_verification", "boss_page"):
                state["issue"] = ""
        if known or verified:
            self.save(state)
        token = uuid4().hex if selected else ""
        if selected:
            self.ticket = (token, monotonic() + 300, a, state["revision"], kind, selected)
        return dict(
            result=dict(
                ticket=token,
                items=selected,
                skipped=skipped,
                user=state["user"],
                kind=kind,
                revision=state["revision"],
            )
        )

    def consume_ticket(self, body, state, a):
        ticket, self.ticket = self.ticket, None
        if (
            not ticket
            or ticket[0] != body.get("ticket")
            or ticket[1] < monotonic()
            or ticket[2] != a
            or ticket[3] != state["revision"]
        ):
            raise Failure("expired")
        return ticket

    def revise_greetings(self, body, state, a):
        # Allow edits and removals only. Never accept client-supplied recipients or
        # extend the original review deadline when binding the final message text.
        _, deadline, _, revision, kind, reviewed = self.consume_ticket(body, state, a)
        edits = body.get("items")
        if kind != "hello" or body.get("kind") != kind or not isinstance(edits, list):
            raise Failure("invalid")
        if not 1 <= len(edits) <= len(reviewed):
            raise Failure("invalid")
        remaining = {item["id"]: item for item in reviewed}
        items = []
        for edit in edits:
            if not isinstance(edit, dict) or set(edit) != {"id", "text"}:
                raise Failure("invalid")
            original = remaining.pop(string(edit["id"], 100), None)
            if not original:
                raise Failure("conflict")
            items.append(dict(original, text=string(edit["text"], 350)))
        token = uuid4().hex
        self.ticket = (token, deadline, a, revision, kind, items)
        return dict(result=dict(ticket=token, items=items, revision=revision))

    async def send(self, body, state, a):
        kind, items = self.consume_ticket(body, state, a)[4:]
        self.cancel = False
        try:
            for index, item in enumerate(items, 1):
                if self.cancel:
                    break
                if self.account() != a or (kind == "hello" and state["day"] != self.clock()[:10]):
                    raise Failure("conflict")
                row = self.find(state, item["id"])
                self.report("sending", index, len(items), index - 1)
                if kind == "hello":
                    row["recruiter"] = item["recruiter"]
                    row["attempted_on"] = self.clock()[:10]
                # Reserve on disk before any contact. A crash must not cause a replay.
                row.update(
                    previous=row["status"], status="unknown", pending=kind, message=item["text"]
                )
                self.save(state)
                await self.edge.deliver(a, row, state["user"], kind, item["text"])
                self.finish(row, True)
                self.save(state)
                self.report("sending", index, len(items), index)
        finally:
            self.progress = {}
            await self.edge.close()

    def finish(self, row, success):
        kind = row.pop("pending")
        row["status"] = row.pop("previous")
        if kind == "hello":
            when = row.pop("attempted_on", self.clock()[:10])
            if success:
                row["contacted_on"] = when
        if success:
            if kind == "resume":
                row["resume"] = True
            else:
                row.update(status="sent", incoming="")
        row.pop("message", None)

    async def refresh(self, a, state):
        try:
            for row in state["rows"]:
                if row["status"] not in ("sent", "reply"):
                    continue
                if self.account() != a:
                    raise Failure("conflict")
                text = await self.edge.latest(a, row, state["user"])
                if text != row["incoming"]:
                    row.update(incoming=text, status="reply" if text else "sent")
                    self.save(state)
        finally:
            await self.edge.close()

    async def invoke(self, body):
        op = body.get("op")
        if op == "progress":
            return dict(result=self.progress)
        if op == "stop":
            self.cancel = True
            return dict(result={})
        if op == "list":
            a = self.account()
            return dict(result=self.view(a, self.load(a)))
        if self.lock.locked():
            raise Failure("busy")
        async with self.lock:
            a = self.account()
            if not a:
                raise Failure("boss_login")
            state = self.load(a)
            if body.get("revision") != state["revision"]:
                raise Failure("conflict")
            if op != "preview" and body.get("confirmed") is not True:
                raise Failure("forbidden")
            try:
                if op == "preview":
                    return await self.preview(body, state, a)
                if op == "settings":
                    state["settings"] = preferences(body.get("settings"))
                    self.save(state)
                elif op == "login":
                    await self.login(a, state)
                elif op == "scan":
                    await self.scan(a, state, interactive=True)
                elif op in ("detail", "home"):
                    row = self.find(state, body.get("id")) if op == "detail" else None
                    await self.edge.show(a, row)
                elif op == "send":
                    await self.send(body, state, a)
                elif op == "refresh":
                    await self.refresh(a, state)
                elif op == "resolve":
                    row = self.find(state, body.get("id"))
                    if row["status"] != "unknown" or type(body.get("success")) is not bool:
                        raise Failure("conflict")
                    self.finish(row, body["success"])
                    self.save(state)
                elif op == "ignore":
                    row = self.find(state, body.get("id"))
                    if row["status"] != "new":
                        raise Failure("conflict")
                    row.update(status="ignored")
                    self.save(state)
                else:
                    raise Failure("invalid")
            except Failure as exc:
                if op in ("preview", "send", "refresh") and exc.code in (
                    "boss_login",
                    "boss_verification",
                    "boss_account",
                ):
                    state.update(verified="", issue=exc.code)
                    self.save(state)
                raise
            except Exception:
                raise Failure("boss_page") from None
        return dict(result=self.view(a, state))
