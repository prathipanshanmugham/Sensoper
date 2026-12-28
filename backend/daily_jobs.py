"""What has to happen every day without anyone opening a page: the next reminders of events that repeat, logins of people whose last
day has passed, passwords due for a change. Each day runs once, whichever server process gets there first."""
from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable, List, Tuple

from pymongo.errors import DuplicateKeyError

from dates import now_iso, today_ist

logger = logging.getLogger("daily_jobs")
Job = Tuple[str, Callable[[], Awaitable]]


async def run_today(db, jobs: List[Job]) -> bool:
    """Runs the day's jobs if nobody has yet. One that fails doesn't stop the others."""
    day = today_ist().isoformat()
    try:
        await db.daily_jobs.insert_one({"_id": day, "started_at": now_iso()})
    except DuplicateKeyError:
        return False
    done = {}
    for name, job in jobs:
        try:
            await job()
            done[name] = "done"
        except Exception as e:  # noqa: BLE001
            logger.warning("Daily job %s: %s", name, e)
            done[name] = f"failed: {e}"[:200]
    await db.daily_jobs.update_one({"_id": day}, {"$set": {"jobs": done, "finished_at": now_iso()}})
    return True


def start(db, jobs: List[Job]):
    async def loop():
        while True:
            try:
                await run_today(db, jobs)
            except Exception as e:  # noqa: BLE001
                logger.warning("Daily jobs: %s", e)
            await asyncio.sleep(1800)          # looks again every half hour, so a new day starts soon after midnight
    return asyncio.get_running_loop().create_task(loop())
