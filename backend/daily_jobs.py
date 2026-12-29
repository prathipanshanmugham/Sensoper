"""What has to happen every day without anyone opening a page: soon after midnight the reminders of the day and the like, and later
what has an hour of its own (WhatsApp reminders, the evening summary). Each runs once a day, whichever server process gets there first."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Awaitable, Callable, List, Optional, Sequence, Tuple

from pymongo.errors import DuplicateKeyError

from dates import IST, now_iso, today_ist

logger = logging.getLogger("daily_jobs")
Job = Tuple[str, Callable[[], Awaitable]]
Timed = Tuple[str, Callable[[], Awaitable[Optional[str]]], Callable[[], Awaitable]]          # name, its hour today ("20:30", None = not today), the job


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


async def run_timed(db, timed: Sequence[Timed]) -> List[str]:
    """Runs what has its own hour, once that hour has come. A server that was off then does it as soon as it is back, the same day."""
    now, ran = datetime.now(IST), []
    for name, when, job in timed:
        try:
            at = await when()
            if not at or now.strftime("%H:%M") < at:
                continue
            try:
                await db.daily_jobs.insert_one({"_id": f"{now.date().isoformat()} {name}", "started_at": now_iso()})
            except DuplicateKeyError:
                continue
            await job()
            ran.append(name)
        except Exception as e:  # noqa: BLE001
            logger.warning("%s: %s", name, e)
    return ran


def start(db, jobs: List[Job], timed: Sequence[Timed] = ()):
    async def loop():
        while True:
            try:
                await run_today(db, jobs)
                await run_timed(db, timed)
            except Exception as e:  # noqa: BLE001
                logger.warning("Daily jobs: %s", e)
            await asyncio.sleep(300)          # looks again every five minutes, so a new day starts soon after midnight
    return asyncio.get_running_loop().create_task(loop())
