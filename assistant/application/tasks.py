"""Bounded task scheduler. Persist before work and recover only idempotent plans."""
import asyncio
import time
from contextlib import suppress
from uuid import uuid4
from assistant.application.agent import MainAgent
from assistant.contracts.ports import Failure, integer


class Scheduler:
    def __init__(self, store, workflow, timers, parallelism=2):
        self.timers = timers
        self.limit = integer(parallelism, 1, 4)
        self.store, self.workflow = store, workflow
        self.wake = asyncio.Event()
        self.current = {}
        self.worker = None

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

        workers = list(self.current.values())
        for task in workers:
            task.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
        self.current.clear()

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
            plan = MainAgent.workflow(b.get("name"), b.get("term"), b.get("order"))
            deps = b.get("depends", [])
            if (
                not isinstance(deps, list)
                or len(deps) > 10
                or not all(isinstance(x, str) for x in deps)
                or len(deps) != len(set(deps))
            ):
                raise Failure("invalid")
            allowed = {
                r["id"]
                for r in rows
                if not r["repeat"] and r["state"] not in ("cancelled", "failed")
            }
            if not set(deps) <= allowed:
                raise Failure("invalid")
            due = integer(b.get("due", now), now - 60, now + 366 * 86400)
            repeat = integer(b.get("repeat", 0), 0, 86400)
            if (deps and repeat) or repeat not in (0, 86400) or len(rows) >= 100:
                raise Failure("invalid")
            if any(
                r["state"] in ("queued", "running", "paused")
                and r["name"] == plan["name"]
                and r["term"] == plan["term"]
                and r.get("depends", []) == deps
                and r.get("order", MainAgent.workflow(r["name"], r["term"])["order"])
                == plan["order"]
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
                depends=deps,
                order=plan["order"],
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
                if any(
                    row["id"] in r.get("depends", []) and r["state"] not in ("done", "cancelled")
                    for r in rows
                ):
                    raise Failure("linked")
                rows.remove(row)
                self.store.write(rows)
            elif op in ("cancel", "pause") and state in ("queued", "running", "paused"):
                self.update(rows, row, state="paused" if op == "pause" else "cancelled", step="")
                if state == "running" and row["id"] in self.current:
                    self.current[row["id"]].cancel()
            elif (op == "retry" and state == "failed") or (op == "resume" and state == "paused"):
                self.update(
                    rows, row, state="queued", step="等待执行", due=now if op == "retry" else row["due"]
                )
            else:
                raise Failure("conflict")
        self.wake.set()
        return dict(result=rows)

    def finished(self, uid, task):
        self.current.pop(uid, None)
        if not task.cancelled():
            task.exception()
        self.wake.set()

    async def loop(self):
        while True:
            self.wake.clear()
            try:
                rows = self.store.read()
                states = {r["id"]: r["state"] for r in rows}
                refreshing = any(r["id"] in self.current and r["name"] == "refresh" for r in rows)
                eligible = []
                for row in sorted(rows, key=lambda x: x["due"]):
                    if len(self.current) >= self.limit:
                        break
                    uid = row["id"]
                    if uid in self.current or row["state"] != "queued":
                        continue
                    deps = [states.get(x) for x in row.get("depends", [])]
                    if any(state in ("failed", "cancelled", None) for state in deps):
                        self.update(rows, row, state="failed", step="前置任务未完成，请先处理依赖")
                        self.wake.set()
                        continue
                    if any(state != "done" for state in deps) or (
                        refreshing and row["name"] == "refresh"
                    ):
                        continue
                    eligible.append(row)
                due, delay = await self.timers.ready(eligible)
                # A pause/cancel or another task's progress may have committed during I/O.
                if self.wake.is_set():
                    continue
                rows = self.store.read()
                fresh = {r["id"]: r for r in rows}
                for candidate in eligible:
                    row = fresh.get(candidate["id"])
                    if not row or row.get("revision") != candidate.get("revision"):
                        continue
                    if len(self.current) >= self.limit:
                        break
                    uid = row["id"]
                    if uid not in due or (refreshing and row["name"] == "refresh"):
                        continue
                    self.update(rows, row, state="running", attempt=row["attempt"] + 1, step="启动中")
                    refreshing = refreshing or row["name"] == "refresh"
                    task = self.current[uid] = asyncio.create_task(self.execute(row))
                    task.add_done_callback(lambda t, k=uid: self.finished(k, t))
                await asyncio.wait_for(self.wake.wait(), max(0.05, delay))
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
                self.workflow.run(row["name"], row["term"], progress, row.get("order")), 240
            )
            due = self.timers.next_run(row)
        except Exception as exc:
            if isinstance(exc, Failure) and exc.code == "busy":
                progress("等待投递窗口关闭", state="queued", due=int(time.time()) + 60)
            elif isinstance(exc, Failure) and exc.code == "forbidden":
                progress("所需工具已停用，请检查工具权限", state="failed")
            else:
                progress("本次未完成，请检查网络或资料后重试", state="failed")
        else:
            progress(
                "上次完成" if row["repeat"] else "",
                state="queued" if row["repeat"] else "done",
                result=result,
                due=due,
            )
