"""Attendance — check in / check out with time + GPS (Oct 2026).

One record per person per day (India time). Everyone can check themselves in and out; admins and
managers see the team for a day and the monthly register, and can correct a record (e.g. a missed
check-out). Managers with assigned locations only see people who share one of their locations.

    GET  /api/attendance/me/today
    POST /api/attendance/check-in   {lat, lng, accuracy, note}
    POST /api/attendance/check-out  {lat, lng, accuracy, note}
    GET  /api/attendance/me?month=YYYY-MM
    GET  /api/attendance/team?date=YYYY-MM-DD            (admin, manager)
    GET  /api/attendance/register?month=YYYY-MM          (admin, manager)
    PUT  /api/attendance/{id}  {check_in_at, check_out_at, note}   (admin, manager — corrections)
    POST /api/attendance/manual {user_id, date, check_in_at, check_out_at, note}   (admin, manager — someone who forgot)

Weekly days off, holidays, leave and field work come from workdays.py, the same as payroll's.
"""
from __future__ import annotations

import calendar
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

import workdays
from dates import to_day

IST = timezone(timedelta(hours=5, minutes=30))
HALF_DAY_MINUTES = 4 * 60        # under this → half day in the register
MAX_SHIFT_HOURS = 16             # a check-out after midnight belongs to yesterday's open check-in up to this long


class Punch(BaseModel):
    lat: float
    lng: float
    accuracy: Optional[float] = None
    note: Optional[str] = ""


class Missed(BaseModel):
    user_id: str
    date: str
    check_in_at: str
    check_out_at: Optional[str] = None
    note: str


class Correction(BaseModel):
    check_in_at: Optional[str] = None     # ISO or "HH:MM" (on the record's own date, IST)
    check_out_at: Optional[str] = None
    note: Optional[str] = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def today_ist(now: Optional[datetime] = None) -> str:
    return (now or _now()).astimezone(IST).date().isoformat()


def _month_ok(m: Optional[str]) -> str:
    m = m or _now().astimezone(IST).strftime("%Y-%m")
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", m):   # 2026-13 used to pass and crash the register
        raise HTTPException(status_code=400, detail="Month must look like 2026-10")
    return m


def _date_ok(d: Optional[str]) -> str:
    d = d or today_ist()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) or not to_day(d):
        raise HTTPException(status_code=400, detail="Date must look like 2026-10-10")
    return d


def _out_time(value: str, day: str, came: Optional[str]) -> str:
    """The time someone left. "02:00" after coming in at 18:00 is the next morning (a night shift could never be corrected)."""
    out = _parse_time(value, day)
    if came and re.fullmatch(r"\d{1,2}:\d{2}", value.strip()) and datetime.fromisoformat(out) < datetime.fromisoformat(came):
        out = (datetime.fromisoformat(out) + timedelta(days=1)).isoformat()
    if came:
        worked = datetime.fromisoformat(out) - datetime.fromisoformat(came)
        if worked < timedelta(0):
            raise HTTPException(status_code=400, detail="Check-out can't be before check-in.")
        if worked > timedelta(hours=MAX_SHIFT_HOURS):
            raise HTTPException(status_code=400, detail=f"That is more than {MAX_SHIFT_HOURS} hours. Check the two times.")
    if datetime.fromisoformat(out) > _now():
        raise HTTPException(status_code=400, detail="That time hasn't come yet")
    return out


def _check_coords(p: Punch):
    if not (-90 <= p.lat <= 90 and -180 <= p.lng <= 180) or (p.lat == 0 and p.lng == 0):
        raise HTTPException(status_code=400, detail="Location is needed to check in or out. Allow location and try again.")


def _minutes(rec: Dict[str, Any]) -> Optional[int]:
    ci, co = (rec.get("check_in") or {}).get("at"), (rec.get("check_out") or {}).get("at")
    if not ci or not co:
        return None
    try:
        return max(0, int((datetime.fromisoformat(co) - datetime.fromisoformat(ci)).total_seconds() // 60))
    except ValueError:
        return None


def _public(rec: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not rec:
        return None
    out = {k: v for k, v in rec.items() if k != "_id"}
    out["id"] = str(rec["_id"])
    out["worked_minutes"] = _minutes(rec)
    out["state"] = "checked_out" if rec.get("check_out") else "checked_in"
    return out


def _ist_day(iso: Optional[str]) -> str:
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone(IST).date().isoformat()
    except (TypeError, ValueError):
        return ""


def _parse_time(value: str, day: str) -> str:
    """'09:30' (IST, on `day`) or a full ISO timestamp → ISO UTC."""
    v = (value or "").strip()
    if re.fullmatch(r"\d{1,2}:\d{2}", v):
        h, m = map(int, v.split(":"))
        if not (0 <= h < 24 and 0 <= m < 60):
            raise HTTPException(status_code=400, detail="Time must look like 09:30")
        y, mo, d = map(int, day.split("-"))
        return datetime(y, mo, d, h, m, tzinfo=IST).astimezone(timezone.utc).isoformat()
    try:
        dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=400, detail="Time must look like 09:30")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    return dt.astimezone(timezone.utc).isoformat()


def create_router(db, get_current_user, require_role, create_audit_log):
    router = APIRouter()

    async def _people_for(viewer: Dict[str, Any], seen: Any = ()) -> List[Dict[str, Any]]:
        """Users the viewer may see: everyone for admins; for managers with locations, people sharing one. `seen` are the people who
        checked in during the time asked about: someone who has left, and an admin (nobody expects the owner to check in), are
        only on the list when they did. They used to be absent every day."""
        users = [u async for u in db.users.find({}, {"password_hash": 0})]
        scope = set(viewer.get("location_ids") or []) if viewer.get("role") != "admin" else set()
        out = []
        for u in users:
            if (u.get("active") is False or u.get("role") == "admin" or u.get("disabled") or u.get("is_active") is False) and str(u["_id"]) not in seen:
                continue
            locs = set(u.get("location_ids") or [])
            if scope and locs and not (scope & locs) and str(u["_id"]) != viewer["id"]:
                continue
            out.append({"id": str(u["_id"]), "name": u.get("name", ""), "role": u.get("role", ""), "phone": u.get("phone"),
                        "location_ids": u.get("location_ids") or [], "joined": _ist_day(u.get("created_at"))})
        return sorted(out, key=lambda x: ({"admin": 0, "manager": 1}.get(x["role"], 2), x["name"].lower()))

    async def _open_overnight(user_id: str) -> Optional[Dict[str, Any]]:
        """Yesterday's record still open (a shift that crossed midnight IST), if it began under MAX_SHIFT_HOURS ago."""
        yesterday = (_now().astimezone(IST).date() - timedelta(days=1)).isoformat()
        rec = await db.attendance.find_one({"user_id": user_id, "date": yesterday, "check_out": None})
        try:
            started = datetime.fromisoformat(str((rec or {}).get("check_in", {}).get("at")))
        except (TypeError, ValueError):
            return None
        return rec if _now() - started <= timedelta(hours=MAX_SHIFT_HOURS) else None

    @router.get("/attendance/me/today")
    async def my_today(request: Request):
        user = await get_current_user(request)
        rec = await db.attendance.find_one({"user_id": user["id"], "date": today_ist()}) or await _open_overnight(user["id"])
        return {"date": today_ist(), "server_time": _now().isoformat(), "record": _public(rec)}

    @router.post("/attendance/check-in")
    async def check_in(body: Punch, request: Request):
        user = await get_current_user(request)
        _check_coords(body)
        day = today_ist()
        existing = await db.attendance.find_one({"user_id": user["id"], "date": day})
        if existing:
            raise HTTPException(status_code=400, detail="You've already checked in today" + (" and out." if existing.get("check_out") else "."))
        if await _open_overnight(user["id"]):
            raise HTTPException(status_code=400, detail="You're still checked in from yesterday's shift. Check out first.")
        now = _now().isoformat()
        doc = {
            "user_id": user["id"], "user_name": user.get("name", ""), "role": user.get("role", ""),
            "location_ids": user.get("location_ids") or [], "date": day,
            "check_in": {"at": now, "lat": round(body.lat, 6), "lng": round(body.lng, 6), "accuracy": body.accuracy, "note": (body.note or "")[:300]},
            "check_out": None, "corrections": [], "created_at": now, "updated_at": now,
        }
        try:
            res = await db.attendance.insert_one(doc)
        except Exception:   # unique (user_id, date) — a double tap on two devices
            raise HTTPException(status_code=400, detail="You've already checked in today.")
        doc["_id"] = res.inserted_id
        return _public(doc)

    @router.post("/attendance/check-out")
    async def check_out(body: Punch, request: Request):
        user = await get_current_user(request)
        _check_coords(body)
        # a shift that crossed midnight IST checks out on the record it checked in on (up to MAX_SHIFT_HOURS later);
        # looking only at today's date said "Check in first." to anyone leaving after midnight
        rec = await db.attendance.find_one({"user_id": user["id"], "date": today_ist()}) or await _open_overnight(user["id"])
        if not rec:
            raise HTTPException(status_code=400, detail="Check in first.")
        if rec.get("check_out"):
            raise HTTPException(status_code=400, detail="You've already checked out today.")
        now = _now().isoformat()
        co = {"at": now, "lat": round(body.lat, 6), "lng": round(body.lng, 6), "accuracy": body.accuracy, "note": (body.note or "")[:300]}
        await db.attendance.update_one({"_id": rec["_id"]}, {"$set": {"check_out": co, "updated_at": now}})
        rec["check_out"] = co
        return _public(rec)

    @router.get("/attendance/me")
    async def my_month(request: Request, month: Optional[str] = None):
        user = await get_current_user(request)
        m = _month_ok(month)
        recs = [_public(r) async for r in db.attendance.find({"user_id": user["id"], "date": {"$regex": f"^{m}-"}}).sort("date", -1)]
        mins = sum(r["worked_minutes"] or 0 for r in recs)
        return {"month": m, "records": recs, "days_present": len(recs), "worked_minutes": mins}

    @router.get("/attendance/team")
    async def team_day(request: Request, date: Optional[str] = None):
        viewer = await require_role("admin", "manager")(request)
        day = _date_ok(date)
        recs = {r["user_id"]: r async for r in db.attendance.find({"date": day})}
        people, d = await _people_for(viewer, recs), to_day(day)
        work, rows = await workdays.load(db, d, d), []
        for p in people:
            r, free = _public(recs.get(p["id"])), work.off(p["id"], d)
            rows.append({**p, "record": r, "status": r["state"] if r else work.away(p["id"], day) or ("off" if free else "absent")})
        n = lambda *k: sum(1 for x in rows if x["status"] in k)  # noqa: E731
        return {"date": day, "rows": rows, "holiday": work.holiday.get(day), "day_off": bool(d.weekday() in work.weekly),
                "summary": {"people": len(rows), "present": sum(1 for x in rows if x["record"]), "checked_out": n("checked_out"), "still_in": n("checked_in"), "absent": n("absent"), "away": n("leave", "duty"), "off": n("off")}}

    @router.get("/attendance/register")
    async def register(request: Request, month: Optional[str] = None):
        viewer = await require_role("admin", "manager")(request)
        m = _month_ok(month)
        y, mo = map(int, m.split("-"))
        ndays = calendar.monthrange(y, mo)[1]
        today = today_ist()
        days = [f"{m}-{d:02d}" for d in range(1, ndays + 1)]
        by = {(r["user_id"], r["date"]): r async for r in db.attendance.find({"date": {"$regex": f"^{m}-"}})}
        people, work = await _people_for(viewer, {u for u, _ in by}), await workdays.load(db, to_day(days[0]), to_day(days[-1]))
        # Days before attendance was first used, or before someone joined, are left blank — not "absent"
        first = await db.attendance.find_one({}, sort=[("date", 1)])
        started = first["date"] if first else "9999-12-31"
        rows = []
        for p in people:
            cells, present, half, minutes, absent = [], 0, 0, 0, 0
            begin = max(started, p.get("joined") or "")
            for d in days:
                r = by.get((p["id"], d))
                if not r:
                    if d > today or d < begin:
                        cells.append("")
                        continue
                    c = {"holiday": "HO", "weekly": "W"}.get(work.off(p["id"], to_day(d))) or {"duty": "D", "leave": "L"}.get(work.away(p["id"], d)) or ("" if d == today else "A")
                    cells.append(c)
                    absent += c == "A"
                    present += c == "D"          # training and field work are work
                    continue
                mins = _minutes(r)
                minutes += mins or 0
                if mins is None:
                    cells.append("P*")          # checked in, no check-out
                    present += 1
                elif mins < HALF_DAY_MINUTES:
                    cells.append("H")
                    half += 1
                else:
                    cells.append("P")
                    present += 1
            rows.append({**p, "cells": cells, "present": present, "half_days": half, "absent": absent, "worked_minutes": minutes})
        return {"month": m, "days": days, "rows": rows,
                "legend": {"P": "Present", "P*": "Present, no check-out", "H": "Half day (under 4 h)", "D": "Training or field work", "L": "Leave", "A": "Absent", "W": "Weekly day off", "HO": "Holiday"}}

    @router.post("/attendance/manual")
    async def add_missed(body: Missed, request: Request):
        """A day someone worked but forgot to check in. (Only a day with a check-in could be corrected, so this stayed "absent".)"""
        viewer, day, note = await require_role("admin", "manager")(request), _date_ok(body.date), body.note.strip()[:300]
        person = next((p for p in await _people_for(viewer, {body.user_id}) if p["id"] == body.user_id), None)
        if not person:
            raise HTTPException(status_code=404, detail="Person not found")
        if day > today_ist():
            raise HTTPException(status_code=400, detail="That day hasn't come yet")
        if not note:
            raise HTTPException(status_code=400, detail="Say why, for example: forgot to check in")
        came = _parse_time(body.check_in_at, day)
        if datetime.fromisoformat(came) > _now():
            raise HTTPException(status_code=400, detail="That time hasn't come yet")
        left, now = _out_time(body.check_out_at, day, came) if body.check_out_at else None, _now().isoformat()
        doc = {"user_id": person["id"], "user_name": person["name"], "role": person["role"], "location_ids": person["location_ids"], "date": day, "check_in": {"at": came, "corrected": True}, "check_out": {"at": left, "corrected": True} if left else None,
               "corrections": [{"by": viewer.get("name", ""), "at": now, "note": note, "check_in_at": body.check_in_at, "check_out_at": body.check_out_at, "added": True}], "created_at": now, "updated_at": now}
        if await db.attendance.find_one({"user_id": person["id"], "date": day}, {"_id": 1}):
            raise HTTPException(status_code=400, detail=f"{person['name']} has checked in that day. Correct it instead.")
        doc["_id"] = (await db.attendance.insert_one(doc)).inserted_id
        await create_audit_log(viewer["id"], viewer.get("name", ""), "create", "attendance", str(doc["_id"]), details=f"{person['name']} {day}: added by hand, {note}")
        return _public(doc)

    @router.put("/attendance/{record_id}")
    async def correct(record_id: str, body: Correction, request: Request):
        viewer = await require_role("admin", "manager")(request)
        try:
            rec = await db.attendance.find_one({"_id": ObjectId(record_id)})
        except Exception:
            rec = None
        # a manager corrects only the people they can see (their branch) — not another branch's register
        if not rec or (viewer.get("role") != "admin" and rec.get("user_id") not in {p["id"] for p in await _people_for(viewer, {rec.get("user_id")})}):
            raise HTTPException(status_code=404, detail="Record not found")
        upd: Dict[str, Any] = {"updated_at": _now().isoformat()}
        if body.check_in_at:
            upd["check_in"] = {**(rec.get("check_in") or {}), "at": _parse_time(body.check_in_at, rec["date"]), "corrected": True}
        ci = (upd.get("check_in") or rec.get("check_in") or {}).get("at")
        if ci and datetime.fromisoformat(ci) > _now():
            raise HTTPException(status_code=400, detail="That time hasn't come yet")
        if body.check_out_at:
            upd["check_out"] = {**(rec.get("check_out") or {}), "at": _out_time(body.check_out_at, rec["date"], ci), "corrected": True}
        co = (upd.get("check_out") or rec.get("check_out") or {}).get("at")
        if ci and co and datetime.fromisoformat(co) < datetime.fromisoformat(ci):
            raise HTTPException(status_code=400, detail="Check-out can't be before check-in.")
        note = {"by": viewer.get("name", ""), "at": _now().isoformat(), "note": (body.note or "")[:300],
                "check_in_at": body.check_in_at, "check_out_at": body.check_out_at}
        await db.attendance.update_one({"_id": rec["_id"]}, {"$set": upd, "$push": {"corrections": note}})
        await create_audit_log(viewer["id"], viewer.get("name", ""), "update", "attendance", record_id,
                               details=f"{rec.get('user_name')} {rec['date']}: in {body.check_in_at or '-'} out {body.check_out_at or '-'}")
        return _public(await db.attendance.find_one({"_id": rec["_id"]}))

    return router
