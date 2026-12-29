"""Subsidy and net meter: the steps a project's papers go through, whose turn it is, and how long it has been waiting.

A step is done when its date is on record (`subsidy_tracking`); "Installed" is read from the project itself. Which steps a project has
follows from it: a home with a subsidy (PM Surya Ghar), a plant that only needs its net meter, a pump under a scheme, or none
(off-grid). `track` on the record says otherwise when that guess is wrong.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional

import notify
from dates import days_between, now_iso, to_day, today_ist
from project_numbers import FIELDS, WON, _f, installed_day, project_kw, project_subsidy, project_system_type, subsidy_paid_to_us, won_day

# key: (field with its date, what is done, what is next, whose turn, days it may take)
STEPS = {
    "applied": ("application_date", "Applied on the portal", "Apply on the subsidy portal", "us", 3),
    "feasible": ("feasibility_date", "EB said yes", "The EB checks if it can be connected", "eb", 15),
    "sanctioned": ("approval_date", "Scheme said yes", "The scheme approves it", "gov", 30),
    "installed": (None, "Installed", "Finish the installation", "us", 30),
    "meter_applied": ("meter_application_date", "Net meter applied for", "Apply for the net meter", "us", 5),
    "inspected": ("discom_inspection_date", "Inspected", "The EB inspects the site", "eb", 15),
    "meter_fitted": ("net_meter_installation_date", "Net meter fitted", "The EB fits the net meter", "eb", 15),
    "commissioned": ("commissioned_on", "Commissioning certificate", "Get the commissioning certificate", "us", 5),
    "requested": ("claim_date", "Subsidy asked for", "Send the bank details and ask for the subsidy", "us", 3),
    "approved": ("approval_date", "Subsidy approved", "The subsidy is approved", "gov", 15),
    "received": ("disbursement_date", "Subsidy received", "The subsidy is paid", "gov", 30),
}
TRACKS = {
    "home": ("Subsidy and net meter", ("applied", "feasible", "installed", "meter_applied", "inspected", "meter_fitted", "commissioned", "requested", "approved", "received")),
    "meter": ("Net meter", ("meter_applied", "feasible", "installed", "inspected", "meter_fitted", "commissioned")),
    "pump": ("Scheme subsidy", ("applied", "sanctioned", "installed", "inspected", "requested", "received")),
    "none": ("No papers needed", ()),
}
WHO = {"us": "Our turn", "eb": "EB’s turn", "gov": "Government’s turn"}
PAPERS = {
    "home": ["EB bill", "Aadhaar", "Bank passbook or cancelled cheque", "Photo of the customer", "Property tax receipt", "Roof photos"],
    "meter": ["EB bill", "Aadhaar or company papers", "Property tax receipt", "Single line diagram", "Roof photos"],
    "pump": ["Aadhaar", "Land papers (chitta, adangal)", "Bank passbook", "Farmer’s photo", "Well or borewell details"],
    "none": [],
}
DIARY_STAGE = "Net-meter applied"          # a stage ticked in the site diary
DATES = tuple(dict.fromkeys(f for f, *_ in STEPS.values() if f))


async def settings(db) -> Dict[str, Any]:
    s = await db.paperwork_settings.find_one({"_id": "main"}) or {}
    return {"days": {k: int((s.get("days") or {}).get(k) or d) for k, (_, _, _, _, d) in STEPS.items()}, "owner_id": s.get("owner_id") or None, "owner_name": s.get("owner_name") or None}


def track_of(p: Dict[str, Any], doc: Dict[str, Any]) -> str:
    if doc.get("track") in TRACKS:
        return doc["track"]
    kind, scheme = project_system_type(p), doc.get("scheme")
    if kind == "solar-pump":
        return "pump" if project_subsidy(p) > 0 and scheme != "none" else "none"
    if kind not in ("on-grid", "on_grid", "hybrid"):
        return "none"
    return "home" if project_subsidy(p) > 0 and scheme != "none" else "meter"


def look(p: Dict[str, Any], doc: Optional[Dict[str, Any]], s: Dict[str, Any], today=None) -> Dict[str, Any]:
    """The steps of one project and where it stands. A step counts as done when it or a later one has its date; an installation
    that is finished doesn't say that the papers before it were made."""
    doc, today = doc or {}, today or today_ist()
    track = track_of(p, doc)
    keys = TRACKS[track][1]
    done = {k: (installed_day(p) if k == "installed" else str(doc.get(STEPS[k][0]) or "")[:10]) for k in keys}
    if doc.get("status") == "disbursed" and "received" in keys:          # older records: a stage without its date
        done["received"] = done["received"] or str(doc.get("updated_at") or "")[:10]
    last = max((n for n, k in enumerate(keys) if done[k] and k != "installed"), default=-1)
    now = next((k for n, k in enumerate(keys) if n > last and not done[k]), None)
    rejected = doc.get("status") == "rejected"
    # what it has been waiting since: the latest thing that happened before this step
    before = [done[k] for k in (keys[:keys.index(now)] if now else keys) if done[k]]
    since = max([*before, str(doc.get("rejected_on") or "")[:10] if rejected else ""], default="") or won_day(p)
    waiting, limit = max(days_between(since, today), 0), s["days"].get(now, 0) if now else 0
    look_on = to_day(doc.get("look_on"))
    held = bool(look_on and look_on > today)
    late = bool(now) and not held and (waiting > limit or bool(look_on))
    return {"track": track, "track_label": TRACKS[track][0], "steps": [{"key": k, "label": STEPS[k][1], "next": STEPS[k][2], "who": STEPS[k][3], "done_on": done[k] or None, "done": bool(done[k]) or n < last and k != "installed"} for n, k in enumerate(keys)],
            "now": now, "now_text": "Rejected. Put it right and apply again" if rejected and now else STEPS[now][2] if now else "All done" if keys else "No papers needed", "who": "us" if rejected else STEPS[now][3] if now else None, "since": since or None, "waiting": waiting if now else 0, "limit": limit,
            "late": late, "late_by": max(waiting - limit, 0) if late and not look_on else max(days_between(look_on, today), 0) if late else 0, "look_on": doc.get("look_on") or None, "rejected": rejected, "finished": not now and bool(keys),
            "papers": [{"name": n, "got": n in (doc.get("documents") or [])} for n in PAPERS[track]], "owner_id": doc.get("owner_id") or s["owner_id"], "owner_name": doc.get("owner_name") or s["owner_name"]}


def status_of(doc: Dict[str, Any]) -> str:
    """The one word older reports use, from the dates."""
    if doc.get("status") == "rejected":
        return "rejected"
    return "disbursed" if doc.get("disbursement_date") else "approved" if doc.get("approval_date") else "under_review" if doc.get("feasibility_date") or doc.get("claim_date") else "applied" if doc.get("application_date") else "eligible"


async def records(db, ids: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    """{project id: its record}, with the net meter application the site diary says was made when nobody entered its date."""
    ids = list(ids)
    docs = {d["project_id"]: d async for d in db.subsidy_tracking.find({"project_id": {"$in": ids}})}
    async for d in db.site_diaries.find({"project_id": {"$in": ids}, "stages_done": DIARY_STAGE}, {"project_id": 1, "date": 1}).sort("date", 1):
        doc = docs.setdefault(d["project_id"], {"project_id": d["project_id"]})
        if not doc.get("meter_application_date") and not doc.get("diary_off"):
            doc["meter_application_date"] = d.get("date")
    return docs


async def record(db, pid: str) -> Optional[Dict[str, Any]]:
    return (await records(db, [pid])).get(pid)


async def board(db, query: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every won project that has papers to make, the latest first to look at."""
    s, today = await settings(db), today_ist()
    projects = await db.projects.find({"status": {"$in": list(WON)}, "deleted_at": {"$exists": False}, **query}, FIELDS).to_list(None)
    docs = await records(db, [str(p["_id"]) for p in projects])
    out = []
    for p in projects:
        pid, c = str(p["_id"]), p.get("customer") or {}
        d = docs.get(pid) or {}
        x = look(p, d, s, today)
        if x["track"] == "none":
            continue
        amount = _f(d.get("disbursed_amount")) or _f(d.get("approved_amount")) or _f(d.get("eligible_amount")) or project_subsidy(p)
        out.append({"project_id": pid, "customer": c.get("name") or "Customer", "phone": c.get("phone") or "", "ref": p.get("reference_number"), "kw": project_kw(p) or None, "district": (p.get("location") or {}).get("district") or "", "location_id": p.get("location_id"), "finished_job": p.get("status") == "completed",
                    "amount": round(amount, 2) if x["track"] != "meter" else 0, "paid_to": "company" if subsidy_paid_to_us(p) else "customer", "application_number": d.get("application_number") or "", "last_note": next(iter(reversed(d.get("log") or [])), None), **x})
    out.sort(key=lambda r: (r["finished"], not r["late"], -(r["late_by"] or 0), -r["waiting"]))
    return out


def summary(rows: Iterable[Dict[str, Any]], fy: str) -> Dict[str, Any]:
    rows = list(rows)
    left = [r for r in rows if not r["finished"]]
    by: Dict[str, int] = defaultdict(int)
    for r in left:
        by[r["now"]] += 1
    got = [r for r in rows if r["track"] != "meter" for s in r["steps"] if s["key"] == "received" and s["done_on"]]
    return {"open": len(left), "ours": sum(r["who"] == "us" for r in left), "eb": sum(r["who"] == "eb" for r in left), "gov": sum(r["who"] == "gov" for r in left), "late": sum(r["late"] for r in left), "to_come": round(sum(r["amount"] for r in left), 2), "to_come_count": sum(r["amount"] > 0 for r in left),
            "received": round(sum(r["amount"] for r in got if (next(s["done_on"] for s in r["steps"] if s["key"] == "received")) >= fy), 2), "by_step": [{"key": k, "label": STEPS[k][2], "count": by[k]} for k in STEPS if by[k]]}


async def remind(db, get_permissions) -> None:
    """Every morning: the papers that wait too long, to whoever looks after them; without one, to the admins. Once a day each."""
    today = today_ist()
    rows = [r for r in await board(db, {}) if r["late"]]
    admins = [str(u["_id"]) async for u in db.users.find({"role": "admin", "active": {"$ne": False}}, {"_id": 1})]
    working = {str(u["_id"]) async for u in db.users.find({"active": {"$ne": False}}, {"_id": 1})}
    to: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        for uid in [r["owner_id"]] if r["owner_id"] in working else admins:
            to[uid].append(r)
    await db.notifications.delete_many({"kind": "papers_late", "status": "pending"})
    for uid, its in to.items():
        n = len(its)
        await notify.plan(db, kind="papers_late", source_type="user", source_id=uid, user_ids=[uid], title=f"{n} subsidy or net meter {'papers wait' if n != 1 else 'paper waits'} too long", message="; ".join(f"{r['customer']}: {r['now_text'][0].lower()}{r['now_text'][1:]}, {r['waiting']} days" for r in its[:3]) + (f" and {n - 3} more" if n > 3 else ""),
                          link="/dashboard/subsidy?show=late", notify_at=notify.morning_of(today), tag=today.isoformat())


def log_line(user: Dict[str, Any], what: str) -> Dict[str, Any]:
    return {"at": now_iso(), "by": user.get("name") or "", "what": what[:500]}

