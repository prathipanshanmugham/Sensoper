"""Which days a person was meant to work: the weekly day off, company holidays, their own roster, and the days they were on leave or
out on company work. The attendance register and payroll ask here, so they can't disagree. (The register only knew Sundays: a
holiday, a day of leave and a day of field work all showed as absent.)"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

import notify

ON_DUTY = ("training", "field_work")          # away from the desk, but working
AGREED = {"$nin": ["cancelled", "asked", "refused"]}          # leave that was only asked for isn't leave yet


async def holidays(db, first: date, last: date) -> Dict[str, str]:
    """{day: name} of the company holidays on the calendar, repeating ones too."""
    from calendar_events import occurrences
    out: Dict[str, str] = {}
    async for ev in db.calendar_events.find({"type": "holiday", "audience": {"$ne": "people"}}):          # one for chosen people is their own affair
        fd = notify.to_date(ev.get("date"))
        if not fd:
            continue
        span = ((notify.to_date(ev.get("end_date")) or fd) - fd).days
        for start in occurrences(ev, first, last):
            for i in range(span + 1):
                d = start + timedelta(days=i)
                if first <= d <= last:
                    out[d.isoformat()] = ev.get("title") or "Holiday"
    return out


class Days:
    def __init__(self, weekly: Set[int], holiday: Dict[str, str], roster: Dict[Tuple[str, str], Optional[str]], covers: List[Dict[str, Any]]):
        self.weekly, self.holiday, self.roster, self.covers = weekly, holiday, roster, covers

    def off(self, uid: str, d: date) -> Optional[str]:
        """"holiday", "weekly" or None. A shift given on the roster makes the day a working day; "off" makes it a free one."""
        iso, given = d.isoformat(), self.roster.get((uid, d.isoformat()))
        if iso in self.holiday:
            return "holiday"
        if given == "off" or (d.weekday() in self.weekly and not given):
            return "weekly"
        return None

    def away(self, uid: str, iso: str) -> Optional[str]:
        """"duty" for training or field work, "leave" for the rest, None when nothing is noted."""
        for c in self.covers:
            if c.get("absent_user_id") == uid and str(c.get("start_date")) <= iso <= str(c.get("end_date")):
                return "duty" if c.get("reason") in ON_DUTY else "leave"
        return None


async def load(db, first: date, last: date, ids: Optional[Iterable[str]] = None) -> Days:
    from payroll import DEFAULT_SETTINGS
    a, b = first.isoformat(), last.isoformat()
    who = {"$in": list(ids)} if ids is not None else {"$nin": [None]}
    kept = await db.payroll_settings.find_one({"key": "defaults"}, {"weekly_off": 1}) or {}
    weekly = kept.get("weekly_off")
    return Days({int(x) for x in (DEFAULT_SETTINGS["weekly_off"] if weekly is None else weekly)}, await holidays(db, first, last),
                {(r["user_id"], r["date"]): r.get("shift_id") async for r in db.hr_roster.find({"date": {"$gte": a, "$lte": b}, "user_id": who})},
                [c async for c in db.hr_covers.find({"status": AGREED, "start_date": {"$lte": b}, "end_date": {"$gte": a}, "absent_user_id": who})])
