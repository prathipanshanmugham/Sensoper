"""The day on one page, for the owner: revenue, money received, spending and profit, what is in hand, and what needs a look.

The figures come from the same definitions as every other page (sales, money, branch_profit, collect, follow_ups …). Every evening the day
is kept as it stood, the owners are told in the bell, and on WhatsApp when the company's number is linked.
"""
from __future__ import annotations

import logging
import re
from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from bson import ObjectId
from fastapi import HTTPException

import branch_profit
import collect
import fixed_costs
import follow_ups
import money
import notify
import paperwork
import workdays
from business_numbers import low_stock, sold
from dates import ist_day, month_start, now_iso, today_ist
from project_numbers import FIELDS, installed_day, project_kw

logger = logging.getLogger("daily_summary")
DEFAULTS: Dict[str, Any] = {"on": True, "hour": "20:30", "phones": []}
TOP = 8


async def settings(db) -> Dict[str, Any]:
    kept = await db.daily_summary_settings.find_one({"_id": "main"}) or {}
    return {k: kept.get(k, v) for k, v in DEFAULTS.items()}


async def save_settings(db, given: Dict[str, Any]) -> Dict[str, Any]:
    import wa_inbox
    upd: Dict[str, Any] = {}
    if given.get("on") is not None:
        upd["on"] = bool(given["on"])
    if given.get("hour") is not None:
        if not re.fullmatch(r"(1[2-9]|2[0-3]):[0-5]\d", given["hour"]):
            raise HTTPException(status_code=400, detail="Pick an hour between 12:00 and 23:59, once the day's work is entered")
        upd["hour"] = given["hour"]
    if given.get("phones") is not None:
        phones = [wa_inbox.number(p) for p in given["phones"] if str(p).strip()]
        if "" in phones or len(phones) > 10:
            raise HTTPException(status_code=400, detail="Enter up to ten phone numbers, each with 10 digits")
        upd["phones"] = list(dict.fromkeys(phones))
    if upd:
        await db.daily_summary_settings.update_one({"_id": "main"}, {"$set": upd}, upsert=True)
    return await settings(db)


# ───────────── the figures ─────────────
def _top(rows: List[Dict[str, Any]], key: str = "amount") -> List[Dict[str, Any]]:
    return sorted(rows, key=lambda r: -r[key])[:TOP]


async def flows(db, day: date) -> Dict[str, Any]:
    """What happened on that day, and the month up to it."""
    d, first = day.isoformat(), month_start(day).isoformat()
    sales = await sold(db, {}, d, d)
    ins, outs = await money.receipts(db, {}, d, d), await money.outflows(db, {}, d, d)
    came, spent = [r for r in ins if r["income"]], [r for r in outs if r["cost"]]
    one, month = (await branch_profit.work_out(db, d, d))["total"], (await branch_profit.work_out(db, first, d))["total"]
    month_spent = sum(r["amount"] for r in await money.outflows(db, {}, first, d) if r["cost"])
    done = [p async for p in db.projects.find({"status": "completed", "deleted_at": {"$exists": False}}, FIELDS) if installed_day(p) == d]
    leads, calls = 0, 0
    async for x in db.website_leads.find({"merged_into": {"$exists": False}, "updated_at": {"$gte": (day - timedelta(days=1)).isoformat()}}, {"created_at": 1, "activity": 1}):
        leads += ist_day(x.get("created_at")) == d
        calls += sum(1 for a in x.get("activity") or [] if a.get("type") in ("call", "whatsapp", "visit", "meeting") and ist_day(a.get("at")) == d)
    by_mode: Dict[str, float] = defaultdict(float)
    for r in came:
        by_mode[r["mode"]] += r["amount"]
    link = lambda s: f"/dashboard/projects/{s['id']}" if s["stream"] == "projects" else f"/dashboard/sales?sale={s['id']}" if s["stream"] == "sales" else None  # noqa: E731
    return {
        "revenue": {"value": round(sum(s["value"] for s in sales), 2), "count": len(sales), "list": _top([{"who": s.get("customer") or "Customer", "what": s["ref"] or "", "amount": s["value"], "link": link(s)} for s in sales])},
        "received": {"value": round(sum(r["amount"] for r in came), 2), "count": len(came), "modes": [{"label": money.MODE_LABEL.get(k, k), "value": round(v, 2)} for k, v in sorted(by_mode.items(), key=lambda x: -x[1])],
                     "list": _top([{"who": r["what"], "what": r["ref"] or money.KIND_LABEL.get(r["kind"], ""), "amount": r["amount"], "link": r["link"]} for r in came])},
        "spent": {"value": round(sum(r["amount"] for r in spent), 2), "count": len(spent), "other": round(sum(r["amount"] for r in outs if not r["cost"]), 2),
                  "list": _top([{"who": r["what"], "what": money.KIND_LABEL.get(r["kind"], r["kind"]), "amount": r["amount"], "link": r["link"]} for r in spent])},
        "profit": {"value": one["result"], "gross": one["gross"], "costs": one["costs"], "unknown": one["unknown"], "for_sites": round(sum(r["amount"] for r in spent) - one["costs"], 2)},
        "month": {"label": day.strftime("%B"), "sales": month["sales"], "received": month["collected"], "spent": round(month_spent, 2), "profit": month["result"], "unknown": month["unknown"]},
        "work": {"finished": len(done), "kw": round(sum(project_kw(p) for p in done), 2), "finished_list": [{"who": (p.get("customer") or {}).get("name") or p.get("reference_number"), "what": f"{project_kw(p):g} kW", "link": f"/dashboard/projects/{p['_id']}"} for p in done][:TOP],
                 "sites": await db.site_diaries.count_documents({"date": d}), "leads": leads, "calls": calls},
    }


async def _people(db, day: date) -> Dict[str, Any]:
    from core import daily_report_required
    d = day.isoformat()
    users = [u async for u in db.users.find({"active": {"$ne": False}, "role": {"$in": ["manager", "staff", "admin"]}}, {"name": 1, "role": 1, "daily_report_required": 1})]
    here = {str(x["user_id"]) async for x in db.attendance.find({"date": d}, {"user_id": 1})}
    sent = {str(x["user_id"]) async for x in db.daily_reports.find({"date": d, "status": "submitted"}, {"user_id": 1})}
    work = await workdays.load(db, day, day)
    must = [u for u in users if u["role"] != "admin" and not work.off(str(u["_id"]), day) and work.away(str(u["_id"]), d) != "leave"]
    owe = [u for u in users if daily_report_required(u) and not work.off(str(u["_id"]), day) and work.away(str(u["_id"]), d) != "leave"]
    return {"expected": len(must), "present": sum(1 for u in must if str(u["_id"]) in here), "missing": [u.get("name") for u in must if str(u["_id"]) not in here][:12], "reports": sum(1 for u in owe if str(u["_id"]) in sent), "reports_due": len(owe),
            "no_report": [u.get("name") for u in owe if str(u["_id"]) not in sent][:12], "day_off": work.holiday.get(d) or ("Weekly day off" if day.weekday() in work.weekly else None)}


async def stand(db, day: date) -> Dict[str, Any]:
    """How things stand now: what is in hand, what is owed, and what waits for somebody."""
    import odoo_match
    from approvals_inbox import pending_count
    cash, bank, limits = await money.book(db, "cash"), await money.book(db, "bank"), await money.overdrafts(db)
    owed = await collect.customers(db)
    s, tomorrow = owed["summary"], (day + timedelta(days=1)).isoformat()
    late = await follow_ups.state(db)
    papers = sum(1 for r in await paperwork.board(db, {}) if r["late"] and not r["finished"])
    low = await low_stock(db)
    fixed = [r["view"] for r in await fixed_costs.rows_of(db, None, day) if r["view"]["open"]]
    apart = (await odoo_match.last_run(db) or {}).get("open", 0)
    boss = {"id": "", "role": "admin", "location_ids": []}
    waiting = await pending_count(db, boss)
    promised = [r for r in owed["rows"] if r["promise"] and r["promise"]["result"] == "waiting" and r["promise"]["promise_on"] == tomorrow]
    n = lambda c, one, many=None: f"{c} {one if c == 1 else many or one + 's'}"  # noqa: E731
    looks = [
        s["not_kept"] and {"text": f"{n(s['not_kept'], 'promise to pay wasn’t kept', 'promises to pay weren’t kept')}", "link": "/dashboard/credits?section=dues&show=today"},
        s["today"] and {"text": f"{n(s['today'], 'customer')} to ask for {money.money(round(s['today_amount']))}", "link": "/dashboard/credits?section=dues&show=today"},
        late["late"] and {"text": f"{n(late['late'], 'lead follow-up is', 'lead follow-ups are')} late", "link": "/dashboard/leads?view=overdue"},
        late["no_day"] and {"text": f"{n(late['no_day'], 'open lead has', 'open leads have')} no day to call", "link": "/dashboard/leads?view=no_follow_up"},
        waiting and {"text": f"{n(waiting, 'request waits', 'requests wait')} for approval", "link": "/dashboard/approvals"},
        papers and {"text": f"{n(papers, 'subsidy or net meter paper is', 'subsidy or net meter papers are')} late", "link": "/dashboard/subsidy"},
        fixed and {"text": f"{n(len(fixed), 'fixed cost')} to pay or enter: {', '.join(v['name'] for v in fixed[:3])}{' and more' if len(fixed) > 3 else ''}, {money.money(round(sum(v['open_amount'] for v in fixed)))}", "link": "/dashboard/credits?section=fixed"},
        low and {"text": f"{n(len(low), 'item is', 'items are')} running low", "link": "/dashboard/inventory?show=low"},
        apart and {"text": f"{n(apart, 'difference', 'differences')} between Odoo and here", "link": "/dashboard/odoo-match"},
        bank["counted"] is None and {"text": "No bank balance has been entered yet", "link": "/dashboard/credits?enter=account_balance"},
        *({"text": f"Nobody has entered how much of the {x['name']} overdraft is used", "link": f"/dashboard/loans?loan={x['id']}"} for x in limits if not x["entered"]),
    ]
    return {"cash": cash["amount"], "bank": bank["amount"] if bank["counted"] is not None else None, "overdraft": {"limit": round(sum(x["limit"] for x in limits), 2), "used": round(sum(x["used"] for x in limits), 2), "available": round(sum(x["available"] for x in limits), 2), "entered": all(x["entered"] for x in limits)} if limits else None,
            "owed": s["total"], "late": s["late"], "promised_tomorrow": [{"who": r["name"], "amount": r["promise"]["promise_amount"]} for r in promised][:TOP], "people": await _people(db, day), "looks": [x for x in looks if x]}


def words(day: date, f: Dict[str, Any], s: Optional[Dict[str, Any]], company: str) -> str:
    """The summary as a message to pass on."""
    m = money.money
    r = lambda v: m(round(v))  # noqa: E731
    out = [f"*{company}, {day.day} {day:%b %Y}*", "", f"Sales: {r(f['revenue']['value'])}" + (f" ({f['revenue']['count']})" if f["revenue"]["count"] else ""), f"Received: {r(f['received']['value'])}", f"Spent: {r(f['spent']['value'])}", f"Profit of the day: {r(f['profit']['value'])}"]
    if f["work"]["finished"]:
        out.append(f"Installations finished: {f['work']['finished']} ({f['work']['kw']:g} kW)")
    out += ["", f"{f['month']['label']} so far: sales {r(f['month']['sales'])}, received {r(f['month']['received'])}, spent {r(f['month']['spent'])}, profit {r(f['month']['profit'])}"]
    if s:
        out += ["", f"Cash {r(s['cash'])}" + (f", bank {r(s['bank'])}" if s["bank"] is not None else "") + (f", overdraft left {r(s['overdraft']['available'])}" if s["overdraft"] and s["overdraft"]["entered"] else ""), f"Customers owe {r(s['owed'])}, {r(s['late'])} of it late"]
        if s["looks"]:
            out += ["", "To look at:", *(f"• {x['text']}" for x in s["looks"][:6])]
    return "\n".join(out)


async def _company(db) -> str:
    from companies import company_of
    return str((await company_of(db)).get("company_name") or "Sensoper").strip()


async def keep(db, day: date) -> Dict[str, Any]:
    """Keeps the day. How things stood is only known on the day itself, so a day worked out again later keeps what was noted then."""
    old = await db.daily_summaries.find_one({"_id": day.isoformat()}) or {}
    f = await flows(db, day)
    s = await stand(db, day) if day == today_ist() else old.get("stand")
    doc = {"flows": f, "stand": s, "made_at": now_iso(), "text": words(day, f, s, await _company(db))}
    await db.daily_summaries.update_one({"_id": day.isoformat()}, {"$set": doc}, upsert=True)
    return doc


async def of(db, day: date) -> Dict[str, Any]:
    kept = await db.daily_summaries.find_one({"_id": day.isoformat()}) if day != today_ist() else None
    if not kept:
        f, s = await flows(db, day), await stand(db, day) if day == today_ist() else None
        kept = {"flows": f, "stand": s, "made_at": None, "text": words(day, f, s, await _company(db))}
    return {"date": day.isoformat(), "today": day == today_ist(), **kept["flows"], "stand": kept["stand"], "kept_at": kept.get("made_at"), "text": kept["text"]}


async def last_days(db, n: int = 14) -> List[Dict[str, Any]]:
    first = (today_ist() - timedelta(days=n - 1)).isoformat()
    out = {(today_ist() - timedelta(days=i)).isoformat(): {"sales": 0.0, "received": 0.0, "spent": 0.0} for i in range(n - 1, -1, -1)}
    for s in await sold(db, {}, first, None):
        if s["day"] in out:
            out[s["day"]]["sales"] += s["value"]
    for r in await money.receipts(db, {}, first):
        if r["income"] and r["day"] in out:
            out[r["day"]]["received"] += r["amount"]
    for r in await money.outflows(db, {}, first):
        if r["cost"] and r["day"] in out:
            out[r["day"]]["spent"] += r["amount"]
    return [{"day": k, **{x: round(y, 2) for x, y in v.items()}} for k, v in out.items()]


# ───────────── every evening ─────────────
async def hour(db) -> Optional[str]:
    s = await settings(db)
    return s["hour"] if s["on"] else None


async def run(db, get_permissions) -> None:
    """Keeps today and tells the owners. Nobody is told about a day off on which nothing happened."""
    day = today_ist()
    doc = await keep(db, day)
    f, s, m = doc["flows"], doc["stand"], money.money
    if s["people"]["day_off"] and not (f["revenue"]["count"] or f["received"]["count"] or f["spent"]["count"]):
        return
    to = []
    for uid in await notify.users_who_can(db, get_permissions, "module_ceo_dashboard", "view"):
        u = await db.users.find_one({"_id": ObjectId(uid)}, {"role": 1, "location_ids": 1}) or {}
        if u.get("role") == "admin" or not u.get("location_ids"):
            to.append(uid)
    r = lambda v: m(round(v))  # noqa: E731
    await notify.plan(db, kind="daily_summary", source_type="day", source_id=day.isoformat(), user_ids=to, title=f"Today: sales {r(f['revenue']['value'])}, received {r(f['received']['value'])}", message=f"Spent {r(f['spent']['value'])}, profit {r(f['profit']['value'])}. " + (f"{len(s['looks'])} things to look at" if len(s["looks"]) > 1 else s["looks"][0]["text"] if s["looks"] else "Nothing waits"),
                      link=f"/dashboard/daily-summary?date={day.isoformat()}", tag="evening")
    await _on_whatsapp(db, day, doc)


async def _on_whatsapp(db, day: date, doc: Dict[str, Any]) -> None:
    import wa_client
    import wa_inbox
    import wa_reminders
    phones, line = (await settings(db))["phones"], await wa_client.load(db)
    if not phones or not line.get("on"):
        return
    f, s, r = doc["flows"], doc["stand"], lambda v: money.money(round(v))
    hand = f"cash {r(s['cash'])}" + (f", bank {r(s['bank'])}" if s["bank"] is not None else "")
    params = [f"{day.day} {day:%b}", r(f["revenue"]["value"]), r(f["received"]["value"]), r(f["spent"]["value"]), r(f["profit"]["value"]), hand, "; ".join(x["text"] for x in s["looks"][:3]) or "nothing"]
    for phone in phones:
        try:
            if wa_inbox.is_open(await db.wa_chats.find_one({"_id": phone})):
                await wa_inbox.write(db, {"id": None, "name": "Sensoper"}, phone, doc["text"])
            else:
                await wa_inbox.send_template(db, phone, wa_reminders.MESSAGES["day"]["name"], wa_reminders.settings(line)["language"], params, auto="day")
        except HTTPException as e:
            logger.info("Daily summary on WhatsApp: %s", e.detail)

