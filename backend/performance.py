"""What each person did in a period, from the records: what they sold, whom they visited and called, the installations they were part
of, their leads and daily reports. Nothing is typed for it, and nobody gets a mark from the program; the monthly mark is a manager's."""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from typing import Any, Dict, List, Optional, Set

from bson import ObjectId

import workdays
from business_numbers import person_key, sold, win_rate
from dates import between, ist_day, months_back, to_day, today_ist
from locations import all_branches
from project_numbers import FIELDS, WON, installed_day, project_kw

VISITS = ("visit", "meeting")
CALLS = ("call", "whatsapp")
OPEN_LEADS = ("new", "contacted", "site_visit", "quoted")


class _Rows:
    """One row for one person, also when their name was typed in two ways or they have two logins."""

    def __init__(self, users: List[Dict[str, Any]], head: str = ""):
        self.rows: Dict[str, Dict[str, Any]] = {}
        self.of_id: Dict[str, str] = {}
        for u in users:
            k = person_key(u.get("name")) or str(u["_id"])
            self.of_id[str(u["_id"])] = k
            if u.get("active") is not False:
                r = self.row(k, u.get("name"))
                if not r["id"]:
                    r.update(id=str(u["_id"]), role=u.get("role"), job=u.get("designation") or "", branches=u.get("location_ids") or ([u["default_location_id"]] if u.get("default_location_id") else []), home=str(u.get("default_location_id") or (u.get("location_ids") or [""])[0] or head), user=u)

    def row(self, k: str, name: Any) -> Dict[str, Any]:
        return self.rows.setdefault(k, {"key": k, "id": "", "name": str(name or "Someone").strip(), "role": "left", "job": "", "branches": [], "home": "", "user": None, "sales": 0, "sales_value": 0.0, "profit": 0.0, "quotes": 0, "won": 0, "lost": 0, "visits": 0, "site_visits": 0, "lead_visits": 0, "service_visits": 0,
                                        "installs": 0, "installs_kw": 0.0, "installs_sold": 0, "calls": 0, "leads": 0, "leads_won": 0, "late_leads": 0, "asked_money": 0, "reports": 0, "reports_due": 0, "present": 0, "mark": None, "list": [], "done": {}})

    def get(self, uid: Any = None, name: Any = None) -> Optional[Dict[str, Any]]:
        k = self.of_id.get(str(uid or "")) or person_key(name)
        return self.row(k, name) if k and (k in self.rows or name) else None


async def _crews(db) -> Dict[str, Set[str]]:
    out = {}
    async for t in db.internal_teams.find({}, {"member_user_ids": 1, "lead_user_id": 1}):
        out[str(t["_id"])] = {str(x) for x in [*(t.get("member_user_ids") or []), t.get("lead_user_id")] if x}
    return out


async def people(db, loc: Optional[Dict[str, Any]], start: str, end: str, only: Optional[str] = None) -> List[Dict[str, Any]]:
    """One row for each person, the best sellers first. `only`: one person's id, with the list of what they did. With one branch in
    `loc`, what was entered without a branch counts where the person works."""
    users = await db.users.find({"role": {"$ne": "customer"}}, {"name": 1, "role": 1, "active": 1, "designation": 1, "location_ids": 1, "default_location_id": 1, "daily_report_required": 1, "created_at": 1, "joining_date": 1}).to_list(None)
    loc = loc or {}
    branch = loc["location_id"] if isinstance(loc.get("location_id"), str) else ""
    if branch:
        loc = {"location_id": {"$in": [branch, None, ""]}}
    r = _Rows(users, next((b["id"] for b in await all_branches(db) if b["type"] == "head_office"), "") if branch else "")
    has = lambda day: between(ist_day(day), start, end)  # noqa: E731
    here = lambda x, d: x and (not branch or str(d.get("location_id") or x["home"]) == branch)  # noqa: E731

    def note(x: Optional[Dict[str, Any]], day: Any, kind: str, what: str, link: Optional[str] = None, amount: Optional[float] = None) -> None:
        if x and only and x["id"] == only:
            x["list"].append({"day": ist_day(day), "kind": kind, "what": what, "link": link, "amount": amount})

    projects = await db.projects.find({**loc, "deleted_at": {"$exists": False}}, {**FIELDS, "team_ids": 1, "rejected_at": 1, "updated_at": 1}).to_list(None)
    name_of = lambda p: (p.get("customer") or {}).get("name") or p.get("reference_number") or "Project"  # noqa: E731
    for s in await sold(db, loc, start, end, projects):
        x = r.get(s["who_id"], s["who"])
        if here(x, s):
            x["sales"], x["sales_value"], x["profit"], x["won"] = x["sales"] + 1, x["sales_value"] + s["value"], x["profit"] + s["profit"], x["won"] + (s["stream"] == "projects")
            note(x, s["day"], "sale", f"{s.get('customer') or 'Customer'}, {s['ref'] or 'sale'}", f"/dashboard/projects/{s['id']}" if s["stream"] == "projects" else f"/dashboard/sales?sale={s['id']}" if s["stream"] == "sales" else None, s["value"])

    crews, on_site = await _crews(db), defaultdict(set)
    done = {str(p["_id"]): p for p in projects if p.get("status") == "completed" and has(installed_day(p))}
    if done:
        async for d in db.site_diaries.find({"project_id": {"$in": list(done)}}, {"project_id": 1, "created_by": 1}):
            on_site[str(d["project_id"])].add(str(d.get("created_by") or ""))
        async for d in db.daily_reports.find({"site_work.project_id": {"$in": list(done)}}, {"user_id": 1, "site_work.project_id": 1}):
            for w in d.get("site_work") or []:
                if str(w.get("project_id")) in done:
                    on_site[str(w["project_id"])].add(str(d.get("user_id") or ""))
    for pid, p in done.items():
        who = on_site[pid] | {u for t in p.get("team_ids") or [] for u in crews.get(str(t)) or ()}
        seller = r.get(p.get("created_by"), p.get("created_by_name"))
        rows = {id(x): x for x in [*(r.get(u) for u in who if u), seller] if x}
        for x in rows.values():
            if not here(x, p):
                continue
            x["installs"], x["installs_kw"], x["done"][pid] = x["installs"] + 1, x["installs_kw"] + project_kw(p), project_kw(p)
            note(x, installed_day(p), "install", f"{name_of(p)} finished" + (f", {project_kw(p):g} kW" if project_kw(p) else ""), f"/dashboard/projects/{pid}")
        if here(seller, p):
            seller["installs_sold"] += 1
    for p in projects:
        x = r.get(p.get("created_by"), p.get("created_by_name"))
        if not here(x, p):
            continue
        if has(p.get("created_at")):
            x["quotes"], x["site_visits"] = x["quotes"] + 1, x["site_visits"] + 1
            note(x, p.get("created_at"), "visit", f"Site visit: {name_of(p)}", f"/dashboard/projects/{p['_id']}")
        if p.get("status") == "rejected" and has(p.get("rejected_at") or p.get("updated_at")):
            x["lost"] += 1
    async for q in db.material_quotes.find({**loc, "source": {"$ne": "odoo"}}, {"created_by": 1, "created_by_name": 1, "created_at": 1, "location_id": 1}):
        x = r.get(q.get("created_by"), q.get("created_by_name")) if has(q.get("created_at")) else None
        if here(x, q):
            x["quotes"] += 1

    today = today_ist().isoformat()
    async for lead in db.website_leads.find({**loc, "merged_into": {"$exists": False}}, {"name": 1, "phone": 1, "status": 1, "assigned_to": 1, "created_by": 1, "created_at": 1, "closed_at": 1, "follow_up_on": 1, "activity": 1, "location_id": 1}):
        x, who, link = r.get(lead.get("assigned_to") or lead.get("created_by")), lead.get("name") or lead.get("phone") or "Lead", f"/dashboard/leads?lead={lead['_id']}"
        if here(x, lead):
            x["leads"] += has(lead.get("created_at"))
            x["leads_won"] += lead.get("status") == "won" and has(lead.get("closed_at"))
            x["late_leads"] += lead.get("status") in OPEN_LEADS and "" < str(lead.get("follow_up_on") or "")[:10] < today
        for a in lead.get("activity") or []:
            y = r.get(a.get("by_id")) if a.get("by_id") and a.get("type") in (*VISITS, *CALLS) and has(a.get("at")) else None
            if here(y, lead):
                y["lead_visits" if a["type"] in VISITS else "calls"] += 1
                note(y, a.get("at"), "visit" if a["type"] in VISITS else "call", f"{who}: {str(a.get('text') or '')[:90]}", link)
    async for v in db.amc_service_visits.find({"status": "completed", "technician_id": {"$nin": [None, ""]}}, {"technician_id": 1, "technician_name": 1, "actual_date": 1, "scheduled_date": 1, "contract_id": 1}):
        x = r.get(v["technician_id"], v.get("technician_name")) if has(v.get("actual_date") or v.get("scheduled_date")) else None
        if here(x, {}):
            x["service_visits"] += 1
            note(x, v.get("actual_date") or v.get("scheduled_date"), "visit", "Maintenance visit", f"/dashboard/amc?contract={v.get('contract_id')}")
    async for c in db.due_calls.find({"day": {"$gte": start, "$lte": end}}, {"by_id": 1, "day": 1, "name": 1}):
        x = r.get(c.get("by_id"))
        if here(x, {}):
            x["asked_money"] += 1
            note(x, c["day"], "call", f"Asked {c.get('name')} for money", "/dashboard/credits?section=dues")

    # daily reports and attendance, against the days they had to work
    from core import daily_report_required
    first, last = to_day(start), min(to_day(end), today_ist())
    ids = [x["id"] for x in r.rows.values() if x["id"]]
    days = await workdays.load(db, first, last, ids) if first <= last else None
    sent: Dict[str, Set[str]] = defaultdict(set)
    async for d in db.daily_reports.find({"date": {"$gte": start, "$lte": end}, "status": "submitted"}, {"user_id": 1, "date": 1}):
        sent[str(d.get("user_id"))].add(str(d.get("date"))[:10])
    here: Dict[str, Set[str]] = defaultdict(set)
    async for d in db.attendance.find({"date": {"$gte": start, "$lte": end}}, {"user_id": 1, "date": 1}):
        here[str(d.get("user_id"))].add(str(d.get("date"))[:10])
    marks: Dict[str, Dict[str, Any]] = {}
    async for m in db.employee_scores.find({"period": {"$gte": start[:7], "$lte": end[:7]}}).sort("period", 1):
        marks[str(m.get("user_id"))] = {"score": m.get("score"), "period": m.get("period"), "notes": m.get("notes") or "", "by": m.get("entered_by_name") or ""}
    out = []
    for x in r.rows.values():
        uid, u = x["id"], x.pop("user")
        if uid:
            x["reports"], x["present"], x["mark"] = len(sent[uid]), len(here[uid]), marks.get(uid)
            joined = to_day((u or {}).get("joining_date")) or to_day((u or {}).get("created_at")) or first
            if days and daily_report_required(u or {}):
                d = max(first, joined)
                while d <= last:
                    iso = d.isoformat()
                    x["reports_due"] += not days.off(uid, d) and days.away(uid, iso) != "leave" and (iso != today or iso in sent[uid])          # today's can still come
                    d += timedelta(days=1)
        x["visits"] = x["site_visits"] + x["lead_visits"] + x["service_visits"]
        x["win_rate"] = win_rate(x["won"], x["lost"])
        x.update({k: round(x[k], 2) for k in ("sales_value", "profit", "installs_kw")})
        x["list"].sort(key=lambda a: a["day"], reverse=True)
        if (x["id"] or x["sales"] or x["quotes"] or x["installs"]) and (only is None or uid == only):
            out.append(x)
    out.sort(key=lambda x: (-x["sales_value"], -x["installs"], -x["visits"], -x["calls"], x["name"].lower()))
    return out


async def months(db, uid: str, n: int = 6) -> List[Dict[str, Any]]:
    """One person's last months: what was sold and finished."""
    keys = months_back(today_ist(), n)
    u = await db.users.find_one({"_id": ObjectId(uid)}, {"name": 1}) if ObjectId.is_valid(uid) else None
    me, out = person_key((u or {}).get("name")), {m: {"month": m, "sales_value": 0.0, "installs": 0} for m in keys}
    ps = await db.projects.find({"status": {"$in": list(WON)}, "deleted_at": {"$exists": False}}, FIELDS).to_list(None)
    for s in await sold(db, {}, keys[0] + "-01", None, ps):
        if s["day"][:7] in out and (str(s.get("who_id") or "") == uid or me and person_key(s["who"]) == me):
            out[s["day"][:7]]["sales_value"] += s["value"]
    for p in ps:
        if p.get("status") == "completed" and installed_day(p)[:7] in out and (str(p.get("created_by") or "") == uid or me and person_key(p.get("created_by_name")) == me):
            out[installed_day(p)[:7]]["installs"] += 1
    return [{**v, "sales_value": round(v["sales_value"], 2)} for v in out.values()]


def totals(rows: List[Dict[str, Any]], finished: Dict[str, float]) -> Dict[str, Any]:
    """The top line. An installation several people worked on is one installation."""
    finished = {**finished, **{k: v for x in rows for k, v in x["done"].items()}}
    add = lambda k: sum(x[k] for x in rows)  # noqa: E731
    return {"people": sum(1 for x in rows if x["id"]), "sales_value": round(add("sales_value"), 2), "sales": add("sales"), "visits": add("visits"), "calls": add("calls") + add("asked_money"), "installs": len(finished), "installs_kw": round(sum(finished.values()), 2), "reports": add("reports"), "reports_due": add("reports_due"), "late_leads": add("late_leads")}


async def finished(db, loc: Optional[Dict[str, Any]], start: str, end: str) -> Dict[str, float]:
    """{project: kW} finished in the period."""
    return {str(p["_id"]): project_kw(p) async for p in db.projects.find({**(loc or {}), "status": "completed", "deleted_at": {"$exists": False}}, FIELDS) if between(installed_day(p), start, end)}
