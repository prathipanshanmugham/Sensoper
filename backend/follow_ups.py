"""Every open lead has a next day, so no customer is forgotten.

A lead that comes in without a day (from the website, from Odoo) gets one by itself; a call can't be logged without saying when the
next one is; what is late is told to its owner every morning, and to the managers when it stays late. Leads → Follow-up rules
switches this off or changes the numbers.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

import notify
from dates import IST, days_between, now_iso, today_ist
from locations import location_scope_filter

DEFAULTS = {"required": True, "per_day": 10, "tell_managers_after": 2}
OPEN = ("new", "contacted", "site_visit", "quoted")          # website.OPEN_STATUSES
LAST_HOUR = 17                                                # a lead that comes in later than this is called the next working day
HEAT = {"hot": 0, "warm": 1, "cold": 3}
NO_DAY = {"$or": [{"follow_up_on": {"$in": [None, ""]}}, {"follow_up_on": {"$exists": False}}]}


async def settings(db) -> Dict[str, Any]:
    kept = await db.crm_settings.find_one({"key": "defaults"}) or {}
    return {k: kept.get(k, v) for k, v in DEFAULTS.items()}


async def working_days(db, first: date, n: int) -> List[date]:
    """The next `n` working days from `first` on: no weekly day off, no company holiday."""
    import workdays
    out: List[date] = []
    d, span = first, max(n * 2 + 21, 30)
    off = await workdays.load(db, first, first + timedelta(days=span), [])
    for i in range(span + 1):
        d = first + timedelta(days=i)
        if not off.off("", d):
            out.append(d)
            if len(out) == n:
                return out
    return out or [first]


async def first_day(db) -> str:
    """When a lead nobody gave a day is called: today, or the next working day when it comes in the evening or on a day off."""
    now = datetime.now(IST)
    start = now.date() if now.hour < LAST_HOUR else now.date() + timedelta(days=1)
    return (await working_days(db, start, 1))[0].isoformat()


async def give_day(db, lead: Dict[str, Any], why: str = "Nobody had set a day", sooner: bool = False) -> Optional[str]:
    """Sets the next follow-up of an open lead that has none. `sooner`: also when its day is later than the next one (they asked
    again, and shouldn't wait two weeks). Does nothing when the rule is off."""
    had = str(lead.get("follow_up_on") or "")[:10]
    if lead.get("status", "new") not in OPEN or (had and not sooner) or not (await settings(db))["required"]:
        return None
    from crm import nice_day, plan_follow_up
    day, now = await first_day(db), now_iso()
    if had and had <= day:
        return None
    r = await db.website_leads.update_one({"_id": lead["_id"], **({"follow_up_on": lead["follow_up_on"]} if had else NO_DAY)}, {
        "$set": {"follow_up_on": day, "follow_up_at": None, "follow_up_note": lead.get("follow_up_note") or ""},
        "$push": {"activity": {"at": now, "by": "Sensoper", "type": "follow_up", "text": f"Follow up on {nice_day(day)}. {why}"}}})
    if not r.modified_count:
        return None
    lead["follow_up_on"] = day
    await plan_follow_up(db, lead)
    return day


async def spread(db, leads: List[Dict[str, Any]], per_day: int, start: date, by: Dict[str, Any], give_to: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Gives each of these leads a day: `per_day` a day for each person, the keenest and newest first. Leads nobody handles go to
    `give_to` (when given)."""
    from crm import nice_day, plan_follow_up
    rows = sorted(leads, key=lambda x: str(x.get("last_submitted_at") or x.get("created_at") or ""), reverse=True)
    rows.sort(key=lambda x: HEAT.get(x.get("heat"), 2))
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for x in rows:
        groups.setdefault(x.get("assigned_to") or (give_to or {}).get("id") or "", []).append(x)
    most = max((len(g) for g in groups.values()), default=0)
    days = await working_days(db, start, max(1, -(-most // per_day)))
    now, last = now_iso(), days[0]
    for g in groups.values():
        for i, x in enumerate(g):
            d = days[min(i // per_day, len(days) - 1)]
            last = max(last, d)
            upd: Dict[str, Any] = {"follow_up_on": d.isoformat(), "follow_up_at": None, "updated_at": now}
            log = [{"at": now, "by": by.get("name"), "by_id": by.get("id"), "type": "follow_up", "text": f"Follow up on {nice_day(d.isoformat())}"}]
            if give_to and not x.get("assigned_to"):
                upd.update({"assigned_to": give_to["id"], "assigned_to_name": give_to["name"]})
                log.insert(0, {"at": now, "by": by.get("name"), "by_id": by.get("id"), "type": "assigned", "text": f"Given to {give_to['name']}"})
            await db.website_leads.update_one({"_id": x["_id"]}, {"$set": upd, "$push": {"activity": {"$each": log}}})
            await plan_follow_up(db, {**x, **upd})
    return {"count": len(rows), "last_day": last.isoformat()}


async def state(db, scope: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """How the open leads stand today: {open, today, late, no_day, nobody, oldest_late, late_by: [{id, name, count}]}."""
    today = today_ist()
    out: Dict[str, Any] = {"open": 0, "today": 0, "late": 0, "no_day": 0, "nobody": 0, "oldest_late": 0}
    by: Dict[str, Dict[str, Any]] = {}
    parts = [x for x in (scope, {"status": {"$in": list(OPEN)}, "merged_into": {"$exists": False}}) if x]
    async for x in db.website_leads.find({"$and": parts}, {"follow_up_on": 1, "assigned_to": 1, "assigned_to_name": 1}):
        out["open"] += 1
        out["nobody"] += not x.get("assigned_to")
        day = str(x.get("follow_up_on") or "")[:10]
        if not day:
            out["no_day"] += 1
        elif day == today.isoformat():
            out["today"] += 1
        elif day < today.isoformat():
            out["late"] += 1
            out["oldest_late"] = max(out["oldest_late"], days_between(day, today))
            who = by.setdefault(x.get("assigned_to") or "", {"id": x.get("assigned_to") or "", "name": x.get("assigned_to_name") or "Nobody", "count": 0})
            who["count"] += 1
    return {**out, "late_by": sorted(by.values(), key=lambda w: -w["count"])}


async def remind(db, get_permissions) -> None:
    """Every working morning: each person's own late follow-ups, and for whoever sees everyone's leads the ones that stay late and
    the open leads without a day."""
    s, today = await settings(db), today_ist()
    if not s["required"] or (await working_days(db, today, 1))[0] != today:
        return
    at, tag = notify.morning_of(today), today.isoformat()
    async for u in db.users.find({"active": {"$ne": False}, "role": {"$in": ["admin", "manager", "staff"]}}, {"name": 1, "role": 1, "location_ids": 1}):
        uid = str(u["_id"])
        await notify.clear(db, "leads_late", "user", uid)
        perms = await get_permissions(u.get("role", "staff"))
        if u["role"] != "admin" and not (perms.get("module_leads") or {}).get("view"):
            continue
        mine = await state(db, {"assigned_to": uid})
        parts = [f"{mine['late']} follow-up{'s are' if mine['late'] != 1 else ' is'} late"] if mine["late"] else []
        message, link = (f"The oldest by {mine['oldest_late']} day{'s' if mine['oldest_late'] != 1 else ''}." if mine["late"] else ""), "/dashboard/leads?view=overdue&owner=me"
        if u["role"] == "admin" or perms.get("can_see_all_leads"):
            every = await state(db, location_scope_filter({**u, "id": uid}))
            others = [w for w in every["late_by"] if w["id"] != uid]
            if others and every["oldest_late"] > s["tell_managers_after"]:
                n = sum(w["count"] for w in others)
                parts.append(f"{n} of the team's {'are' if n != 1 else 'is'} late")
                message, link = ", ".join(f"{w['name']} {w['count']}" for w in others[:6]), "/dashboard/leads?view=overdue"
            if every["no_day"]:
                parts.append(f"{every['no_day']} open lead{'s have' if every['no_day'] != 1 else ' has'} no day")
                link = link if mine["late"] or others else "/dashboard/leads?view=no_follow_up"
        if parts:
            await notify.plan(db, kind="leads_late", source_type="user", source_id=uid, user_ids=[uid], title=f"Leads: {'; '.join(parts)}", message=message or "Give each one a day on the Leads page.", link=link, notify_at=at, tag=tag)
