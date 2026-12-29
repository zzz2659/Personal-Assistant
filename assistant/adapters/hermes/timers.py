"""Hermes owns due scans and recurrence. The encrypted queue owns the payload."""
import asyncio
from datetime import datetime, timezone
import time

from assistant.contracts.ports import Failure


def _iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


class Timers:
    def __init__(self, folder, namespace="assistant-timers"):
        self.home = folder / namespace
        self.snapshot = None

    async def ready(self, rows):
        scan = asyncio.create_task(asyncio.to_thread(self.scan, rows))
        try:
            return await asyncio.shield(scan)
        except asyncio.CancelledError:
            # A cancelled asyncio waiter cannot release the native file lock.
            await asyncio.gather(scan, return_exceptions=True)
            raise

    def scan(self, rows):
        # Each tick projects runnable occurrences only. A crash between Hermes'
        # claim and the encrypted running transition is retried on startup.
        snapshot = tuple((row["id"], row["due"]) for row in rows)
        if not snapshot and (self.snapshot == () or not self.home.exists()):
            return set(), 30
        try:
            from cron import jobs

            with jobs.use_cron_store(self.home):
                if snapshot != self.snapshot:
                    jobs.save_jobs(
                        [
                            dict(
                                id=uid,
                                enabled=True,
                                catch_up=True,
                                schedule=dict(kind="once", run_at=_iso(due)),
                                next_run_at=_iso(due),
                            )
                            for uid, due in snapshot
                        ],
                        replace=True,
                    )
                    self.snapshot = snapshot
                expected = {(uid, _iso(due)) for uid, due in snapshot}
                due_ids = {
                    j["id"] for j in jobs.get_due_jobs() if (j["id"], j["next_run_at"]) in expected
                }
                if due_ids:
                    self.snapshot = None
        except Exception:
            self.snapshot = None
            raise Failure("vault") from None
        now = time.time()
        delay = min([30] + [at - now for uid, at in snapshot if uid not in due_ids])
        return due_ids, delay

    def next_run(self, row):
        if not row["repeat"]:
            return row["due"]
        from cron import jobs

        schedule = jobs.parse_schedule("every 24h")
        # Skip missed periods after one catch-up. Preserve the original phase.
        base = row["due"]
        base += max(0, int(time.time() - base) // row["repeat"]) * row["repeat"]
        instant = jobs.compute_next_run(schedule, _iso(base))
        return int(datetime.fromisoformat(instant).timestamp())
