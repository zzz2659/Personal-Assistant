"""Per-account BOSS shortlists. A clock can read vacancies, never authorize a message."""
import asyncio
from contextlib import suppress
from datetime import datetime
from time import monotonic
from uuid import uuid4

from assistant.adapters.boss import BossEdge, CHAT
from assistant.adapters.storage.career_tools import Accounts, Board, Records
from assistant.contracts.ports import Failure, string
from assistant.domains.career.boss import DEFAULT, shortlist, preferences
from assistant.domains.career.portals import PORTALS, same_portal

SITE = "BOSS 直聘"
URL = PORTALS[SITE]


class Boss:
    def __init__(self, folder):
        self.library = None
        self.accounts, self.board = Accounts(folder), Board(folder)
        self.store = Records(folder, "career-boss")
        self.edge = BossEdge(folder)
        self.lock = asyncio.Lock()
        self.ticket = self.worker = None
        self.cancel = False
        self.progress = {}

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
        return dict(
            **{k: state[k] for k in ("revision", "settings", "user", "issue", "last")},
            facts=self.facts(state),
            alias=a["alias"] if a else "",
            bound=bool(a),
            busy=self.lock.locked(),
            verified=state.get("verified", ""),
            added=state.get("added", 0) if date == state["day"] else 0,
            shown=state["shown"] if date == state["day"] else 0,
            seen=state["seen"] if date == state["day"] else 0,
            rows=[
                r
                for r in state["rows"]
                if r["status"] != "ignored" and (r["day"] == date or r["status"] != "new")
            ]
        )

    async def login(self, a, state):
        self.report("login")
        try:
            user = await self.edge.login(a, state["user"], self.report)
            if self.account() != a:
                raise Failure("conflict")
            state.update(user=user, verified=self.clock(), issue="")
            self.save(state)
        except Exception as exc:
            code = exc.code if isinstance(exc, Failure) else "boss_page"
            state.update(verified="", issue=code)
            self.save(state)
            raise Failure(code) from None
        finally:
            self.progress = {}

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
            ranked = shortlist(
                cards,
                dict(state["settings"], facts=self.facts(state)),
                state["rows"],
                self.board.read(),
            )
            room = max(0, state["settings"]["limit"] - state["shown"])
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
            self.save(state)
        except Exception as exc:
            state["issue"] = exc.code if isinstance(exc, Failure) else "boss_page"
            if state["issue"] in ("boss_login", "boss_account", "boss_cancelled"):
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
            day, now = self.clock().split()
            prefs = state["settings"]
            if (
                prefs["enabled"]
                and state["user"]
                and state["last"]
                and state["attempt"] != day
                and now >= prefs["at"]
            ):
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

    @staticmethod
    def find(state, uid):
        for row in state["rows"]:
            if row["id"] == uid and row["status"] != "ignored":
                return row
        raise Failure("conflict")

    def preview(self, body, state, a):
        items = body.get("items")
        kind = body.get("kind")
        if not isinstance(items, list) or not 1 <= len(items) <= (50 if kind == "hello" else 1):
            raise Failure("invalid")
        selected, ids, people = [], set(), set()
        for item in items:
            if not isinstance(item, dict):
                raise Failure("invalid")
            r = self.find(state, item.get("id"))
            person = (r["company"], r["recruiter"])
            if (
                not r["recruiter"]
                or person in people
                or (
                    kind == "hello"
                    and any(
                        (x["company"], x["recruiter"]) == person
                        and x["status"] in ("sent", "reply", "unknown")
                        for x in state["rows"]
                    )
                )
            ):
                raise Failure("boss_target")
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
            people.add(person)
            text = string(item.get("text"), 350 if kind == "hello" else 450)
            selected.append(
                dict(
                    id=r["id"],
                    title=r["title"],
                    company=r["company"],
                    recruiter=r["recruiter"],
                    text=text,
                )
            )
        token = uuid4().hex
        self.ticket = (token, monotonic() + 300, a, state["revision"], kind, selected)
        return dict(result=dict(ticket=token, items=selected, user=state["user"], kind=kind))

    async def send(self, body, state, a):
        ticket, self.ticket = self.ticket, None
        if (
            not ticket
            or ticket[0] != body.get("ticket")
            or ticket[1] < monotonic()
            or ticket[2] != a
            or ticket[3] != state["revision"]
        ):
            raise Failure("expired")
        kind, items = ticket[4:]
        self.cancel = False
        try:
            page = await self.edge.open(a, CHAT)
            for item in items:
                if self.cancel:
                    break
                if self.account() != a or (kind == "hello" and state["day"] != self.clock()[:10]):
                    raise Failure("conflict")
                row = self.find(state, item["id"])
                # Reserve on disk before any contact. A crash must not cause a replay.
                row.update(
                    previous=row["status"], status="unknown", pending=kind, message=item["text"]
                )
                self.save(state)
                await self.edge.deliver(page, row, state["user"], kind, item["text"])
                self.finish(row, True)
                self.save(state)
        finally:
            await self.edge.close()

    @staticmethod
    def finish(row, success):
        kind = row.pop("pending")
        row["status"] = row.pop("previous")
        if success:
            if kind == "resume":
                row["resume"] = True
            else:
                row.update(status="sent", incoming="")
        row.pop("message", None)

    async def refresh(self, a, state):
        try:
            page = await self.edge.open(a, CHAT)
            for row in state["rows"]:
                if row["status"] not in ("sent", "reply"):
                    continue
                if self.account() != a:
                    raise Failure("conflict")
                chat = await self.edge.conversation(page, row, state["user"], False)
                text = await self.edge.latest(chat)
                if text != row["incoming"]:
                    row.update(incoming=text, status="reply" if text else "sent")
                    self.save(state)
                if chat != page:
                    await chat.close()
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
            if op == "preview":
                return self.preview(body, state, a)
            if body.get("confirmed") is not True:
                raise Failure("forbidden")
            try:
                if op == "settings":
                    state["settings"] = preferences(body.get("settings"))
                    self.save(state)
                elif op == "login":
                    await self.login(a, state)
                elif op == "scan":
                    await self.scan(a, state, interactive=True)
                elif op == "inspect":
                    row = self.find(state, body.get("id"))
                    if row["status"] != "new":
                        raise Failure("conflict")
                    try:
                        name, description = await self.edge.inspect(a, row, state["user"])
                    finally:
                        await self.edge.close()
                    if self.account() != a:
                        raise Failure("conflict")
                    row.update(recruiter=name, detail=description)
                    self.save(state)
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
            except Failure:
                raise
            except Exception:
                raise Failure("boss_page") from None
        return dict(result=self.view(a, state))
