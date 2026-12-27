"""Single desktop worker. Persist before work and recover only idempotent plans."""
import asyncio
import time
from contextlib import suppress
from uuid import uuid4
from assistant.application.agent import MainAgent
from assistant.contracts.ports import Failure, integer


class Scheduler:
    def __init__(self, store, workflow):
        self.store, self.workflow = store, workflow
        self.wake = asyncio.Event()
        self.current = self.worker = None

    async def start(self, app):
        try:
            rows = self.store.read()
        except Failure:
            # Inaccessible task data must not prevent access to existing chats.
            rows = []
        for row in rows:
            if row["state"] == "running":
                self.update(rows, row, state="queued", step="重启后重新检查")
        self.worker = asyncio.create_task(self.loop())

    async def stop(self, app):
        if self.worker:
            self.worker.cancel()
            with suppress(asyncio.CancelledError):
                await self.worker

    def update(self, rows, row, **values):
        row.update(**values, revision=uuid4().hex, updated=int(time.time()))
        self.store.write(rows)

    async def invoke(self, b):
        rows = self.store.read()
        op = b.get("op")
        if op == "list":
            return dict(result=rows)
        if b.get("confirmed") is not True:
            raise Failure("forbidden")
        now = int(time.time())
        if op == "create":
            plan = MainAgent.workflow(b.get("name"), b.get("term"))
            due = integer(b.get("due", now), now - 60, now + 366 * 86400)
            repeat = integer(b.get("repeat", 0), 0, 86400)
            if repeat not in (0, 86400) or len(rows) >= 100:
                raise Failure("invalid")
            if any(
                r["state"] in ("queued", "running", "paused")
                and r["name"] == plan["name"]
                and r["term"] == plan["term"]
                and abs(r["due"] - due) < 60
                for r in rows
            ):
                raise Failure("duplicate")
            row = dict(
                id=uuid4().hex,
                name=plan["name"],
                title=plan["title"],
                term=plan["term"],
                due=due,
                repeat=repeat,
                attempt=0,
                state="queued",
                step="等待执行",
            )
            rows.insert(0, row)
            self.update(rows, row)
        else:
            row = next((r for r in rows if r["id"] == b.get("id")), None)
            if not row or b.get("revision") != row["revision"]:
                raise Failure("conflict")
            state = row["state"]
            if op == "remove" and state in ("cancelled", "failed", "done"):
                rows.remove(row)
                self.store.write(rows)
            elif op in ("cancel", "pause") and state in ("queued", "running", "paused"):
                self.update(rows, row, state="paused" if op == "pause" else "cancelled", step="")
                if state == "running" and self.current:
                    self.current.cancel()
            elif (op == "retry" and state == "failed") or (op == "resume" and state == "paused"):
                self.update(
                    rows, row, state="queued", step="等待执行", due=now if op == "retry" else row["due"]
                )
            else:
                raise Failure("conflict")
        self.wake.set()
        return dict(result=rows)

    async def loop(self):
        while True:
            self.wake.clear()
            try:
                rows = self.store.read()
                row = min(
                    (r for r in rows if r["state"] == "queued"),
                    key=lambda r: r["due"],
                    default=None,
                )
                if row and row["due"] <= time.time():
                    self.update(rows, row, state="running", attempt=row["attempt"] + 1, step="启动中")
                    self.current = asyncio.create_task(self.execute(row))
                    try:
                        await asyncio.shield(self.current)
                    except asyncio.CancelledError:
                        if asyncio.current_task().cancelling():
                            self.current.cancel()
                            with suppress(asyncio.CancelledError):
                                await self.current
                            raise
                    finally:
                        self.current = None
                    continue
                delay = min(30, max(0.1, row["due"] - time.time())) if row else 60
                await asyncio.wait_for(self.wake.wait(), delay)
            except TimeoutError:
                pass
            except Failure:
                await asyncio.sleep(10)

    async def execute(self, row):
        def progress(step, **kwargs):
            rows = self.store.read()
            active = next(
                (r for r in rows if r["id"] == row["id"] and r["state"] == "running"), None
            )
            if not active:
                raise asyncio.CancelledError
            self.update(rows, active, step=step, **kwargs)

        try:
            result = await asyncio.wait_for(
                self.workflow.run(row["name"], row["term"], progress), 240
            )
        except Exception as exc:
            if isinstance(exc, Failure) and exc.code == "busy":
                progress("等待投递窗口关闭", state="queued", due=int(time.time()) + 60)
            else:
                progress("本次未完成，请检查网络或资料后重试", state="failed")
        else:
            due = row["due"]
            if row["repeat"]:
                while due <= time.time():
                    due += row["repeat"]
            progress(
                "上次完成" if row["repeat"] else "",
                state="queued" if row["repeat"] else "done",
                result=result,
                due=due,
            )
