"""Collecting what customers owe: one row per customer, how old the money is, what they promised, and the day to ask again.

What is owed is money.dues(). Kept here is only what was said (`due_calls`: a call, a visit or a message, perhaps with a promise).
Whether a promise was kept is worked out from the payments that came after it, so nobody has to tick anything.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from typing import Any, Dict, List, Optional

import money
import notify
from dates import now_iso, to_day, today_ist
from follow_ups import working_days
from locations import location_scope_filter
from project_numbers import _f

HOW = {"call": "Call", "visit": "Visit", "message": "Message"}
# what they said: (words, days until it is time to ask again)
SAID = {"promised": ("Will pay", 0), "no_answer": ("No answer", 1), "later": ("Asked for time", 7), "bill": ("Wants the bill again", 2), "problem": ("Not happy with the work", 3),
        "reminded": ("Reminder sent", 3), "other": ("Something else", 5)}
RESULT = {"waiting": "Waiting", "kept": "Kept", "late": "Paid late", "part": "Part came", "broken": "Not kept", "moved": "New day agreed"}
FAILED = ("broken", "part")
LATE_ENTRY = 7          # a payment typed after the promise, with a date up to a week before it, still counts for it


def nice(day: Any) -> str:
    d = to_day(day)
    return f"{d.day} {d:%b}" if d else ""


def _plus(day: str, n: int) -> str:
    return (to_day(day) + timedelta(days=n)).isoformat()


# ───────────── who is who ─────────────
class People:
    """Finds the customer a call or a payment belongs to: by phone, or by the name when one of the two has no phone."""

    def __init__(self, groups: Dict[str, List[Dict[str, Any]]]):
        self.keys = set(groups)
        self.names: Dict[str, set] = defaultdict(set)
        for k, rows in groups.items():
            for r in rows:
                self.names[money.customer_key(r["customer"])].add(k)

    def find(self, name: Any, phone: Any) -> Optional[str]:
        k = money.customer_key(name, phone)
        if k in self.keys:
            return k
        same = {x for x in self.names.get(money.customer_key(name)) or () if not money.phone_key(phone) or not money.phone_key(x)}
        return next(iter(same)) if len(same) == 1 else None


# ───────────── was the promise kept? ─────────────
def _after(p: Dict[str, Any], call: Dict[str, Any]) -> bool:
    typed = p["at"] if len(p["at"]) > 10 else f"{p['day']}T23:59:59"
    return typed > call["at"] and p["day"] >= _plus(call["day"], -LATE_ENTRY)


def judge(calls: List[Dict[str, Any]], pays: List[Dict[str, Any]], today: str) -> List[Dict[str, Any]]:
    """The calls of one customer (oldest first), each promise with what came of it: {result, got}."""
    asked = [c for c in calls if c.get("promise_on")]
    out = {}
    for n, c in enumerate(asked):
        then = asked[n + 1] if n + 1 < len(asked) else None
        mine = [p for p in pays if _after(p, c) and not (then and _after(p, then))]
        want, on = _f(c.get("promise_amount")) - 1, c["promise_on"]
        got, in_time = sum(p["amount"] for p in mine), sum(p["amount"] for p in mine if p["day"] <= on)
        out[id(c)] = {"got": round(got, 2), "result": "kept" if in_time >= want else "late" if got >= want else "moved" if then and then["day"] <= on else "waiting" if on >= today and not then else "part" if got >= 1 else "broken"}
    return [{**c, **out.get(id(c), {})} for c in calls]


# ───────────── the list ─────────────
def _plan(row: Dict[str, Any], today: str) -> Dict[str, Any]:
    """{next_on, state, why}: the day to ask this customer again and the reason, from the last promise, the last call, or the bill's own date."""
    p, last = row["promise"], row["last"]
    say = money.money
    if p and p["result"] == "waiting" and (p is last or last["said"] == "reminded"):
        return {"next_on": p["promise_on"], "state": "today" if p["promise_on"] == today else "promised", "why": f"Promised {say(p['promise_amount'])} for {'today' if p['promise_on'] == today else nice(p['promise_on'])}"}
    if p and p["result"] in FAILED and p is last:
        came = f"{say(p['got'])} came" if p["got"] >= 1 else "nothing came"
        return {"next_on": _plus(p["promise_on"], 1), "state": "today", "why": f"Promised {say(p['promise_amount'])} for {nice(p['promise_on'])}, {came}"}
    if last and last.get("next_on"):
        words = SAID.get(last.get("said"), SAID["other"])[0]
        return {"next_on": last["next_on"], "state": "today" if last["next_on"] <= today else "later", "why": f"{words if last.get('said') != 'other' else last.get('text') or 'Asked'} on {nice(last['day'])}"}
    if row["late"] > 0:
        paid = f"Paid {say(p['got'])}, but {say(row['late'])} is late" if p and p["result"] in ("kept", "late") else None
        return {"next_on": today, "state": "today", "why": paid or ("Nobody has asked yet" if not last else f"Last asked on {nice(last['day'])}")}
    return {"next_on": row["due_on"], "state": "later", "why": f"To be paid by {nice(row['due_on'])}" if row["due_on"] else "Not late yet"}


async def customers(db, loc: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """{rows, summary}: every customer with an unpaid bill, the ones to ask today first."""
    day = today_ist()
    today = day.isoformat()
    groups = {k: v for k, v in money.by_customer(await money.dues(db, loc, day)).items() if any(not r["running"] for r in v)}
    calls = await _calls(db, groups)
    rows = []
    for key, bills in groups.items():
        now = sorted((b for b in bills if not b["running"]), key=lambda b: (-b["overdue_days"], b["billed_on"] or ""))
        mine, phone = calls.get(key) or [], next((b["phone"] for b in bills if money.phone_key(b["phone"])), "")
        promises = [c for c in mine if c.get("promise_on")]
        row = {"key": key, "name": now[0]["customer"], "phone": phone, "location_ids": sorted({b["location_id"] for b in now if b["location_id"]}), "owed": round(sum(b["balance"] for b in now), 2),
               "late": round(sum(b["balance"] for b in now if b["overdue_days"] > 0), 2), "running": round(sum(b["balance"] for b in bills if b["running"]), 2),
               "overdue_days": now[0]["overdue_days"], "age_days": max(b["age_days"] for b in now), "due_on": min((b["due_on"] for b in now if b["due_on"]), default=""),
               "bands": {k: round(sum(b["balance"] for b in now if a <= b["age_days"] <= z), 2) for k, _, a, z in money.AGE_BANDS}, "bills": now,
               "last": mine[-1] if mine else None, "promise": promises[-1] if promises else None, "kept": sum(c["result"] == "kept" for c in promises), "failed": sum(c["result"] in (*FAILED, "late") for c in promises)}
        rows.append({**row, **({"next_on": "", "state": "subsidy", "why": "Paid by the government"} if all(b.get("payer") == "subsidy" for b in now) else _plan(row, today))})
    order = {"today": 0, "promised": 1, "later": 2, "subsidy": 3}
    rows.sort(key=lambda r: (order[r["state"]], -(bool(r["promise"]) and r["promise"]["result"] in FAILED) if r["state"] == "today" else 0, r["next_on"] if r["state"] != "today" else "", -r["late"], -r["owed"]))
    pick = lambda *s: [r for r in rows if r["state"] in s]  # noqa: E731
    waiting = [r["promise"] for r in rows if r["promise"] and r["promise"]["result"] == "waiting"]
    judged = [c["result"] for r in rows for c in calls.get(r["key"]) or [] if c.get("result") in ("kept", "late", *FAILED)]
    return {"rows": rows, "summary": {
        "customers": len(rows), "total": round(sum(r["owed"] for r in rows), 2), "late": round(sum(r["late"] for r in rows), 2), "late_customers": sum(r["late"] > 0 for r in rows),
        "today": len(pick("today")), "today_amount": round(sum(r["late"] or r["owed"] for r in pick("today")), 2), "promised": len(waiting), "promised_amount": round(sum(_f(p["promise_amount"]) for p in waiting), 2),
        "promised_week": round(sum(_f(p["promise_amount"]) for p in waiting if p["promise_on"] <= _plus(today, 7)), 2), "not_kept": sum(1 for r in pick("today") if r["promise"] and r["promise"] is r["last"] and r["promise"]["result"] in FAILED),
        "never_asked": sum(1 for r in rows if r["late"] > 0 and not r["last"] and r["state"] != "subsidy"), "promises": len(judged), "kept": judged.count("kept")}}


async def _calls(db, groups: Dict[str, List[Dict[str, Any]]]) -> Dict[str, List[Dict[str, Any]]]:
    """{customer key: calls, oldest first, promises judged}."""
    if not groups:
        return {}
    who, out = People(groups), defaultdict(list)
    async for c in db.due_calls.find({}).sort("at", 1):
        k = who.find(c.get("name"), c.get("phone"))
        if k:
            out[k].append(view(c))
    promised = [c["day"] for v in out.values() for c in v if c.get("promise_on")]
    pays: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    if promised:
        for r in await money.receipts(db, {}, _plus(min(promised), -LATE_ENTRY)):
            if r["kind"] in ("sale", "project", "amc", "credit", "odoo_in") and r.get("payer") != "subsidy":
                k = who.find(r["what"], r.get("phone"))
                if k in out:
                    pays[k].append(r)
    today = today_ist().isoformat()
    return {k: judge(v, pays[k], today) for k, v in out.items()}


def view(c: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": str(c["_id"]), **{k: c.get(k) for k in ("name", "phone", "how", "said", "text", "promise_on", "promise_amount", "next_on", "owed", "at", "day", "by", "by_id")}}


async def one(db, key: str, loc: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """One customer with everything that was said, latest first."""
    row = next((r for r in (await customers(db, loc))["rows"] if r["key"] == key), None)
    if row:
        row["calls"] = ((await _calls(db, {key: row["bills"]})).get(key) or [])[::-1]
    return row


async def ask_again(db, said: str) -> str:
    """When to ask again after that answer: the usual number of days, moved to a working day."""
    return (await working_days(db, today_ist() + timedelta(days=SAID.get(said, SAID["other"])[1] or 1), 1))[0].isoformat()


# ───────────── the reminder ─────────────
async def reminder(db, row: Dict[str, Any]) -> str:
    """The words of a reminder: what is due, on which bills, and where to pay."""
    from companies import company_of
    co = await company_of(db, row["location_ids"][0] if len(row["location_ids"]) == 1 else None)
    bills = [b for b in row["bills"] if b.get("payer") != "subsidy"]
    late = [b for b in bills if b["overdue_days"] > 0]
    show = late or bills
    total = money.money(sum(b["balance"] for b in show))
    lines = [f"Hello {row['name']},", "", f"This is a reminder from {co.get('company_name') or 'Sensoper Controls & Renewables'}: {total} {'is due' if late else 'is to be paid'}" + (" on these bills:" if len(show) > 1 else "")
             + (f"{' for ' + str(show[0]['ref']) if show[0]['ref'] else ''}, {'since' if late else 'by'} {nice(show[0]['due_on'])}." if len(show) == 1 else "")]
    if len(show) > 1:
        lines += [f"• {b['ref'] or 'Bill'}: {money.money(b['balance'])}, {'due since' if b['overdue_days'] > 0 else 'to be paid by'} {nice(b['due_on'])}" for b in show[:10]]
    bank = co.get("bank_details") or {}
    if bank.get("upi_id") or bank.get("account_number"):
        lines += ["", "You can pay to:"]
        if bank.get("upi_id"):
            lines.append(f"UPI: {bank['upi_id']}")
        if bank.get("account_number"):
            lines.append(", ".join(x for x in (bank.get("account_name") or co.get("company_name"), bank.get("bank_name"), f"account {bank['account_number']}", f"IFSC {bank['ifsc_code']}" if bank.get("ifsc_code") else "") if x))
    return "\n".join([*lines, "", "Please tell us once it is paid. If you have paid already, thank you, and please ignore this."])


# ───────────── every morning ─────────────
async def remind(db, get_permissions) -> None:
    """Every working morning, to whoever records payments: the customers to ask today, broken promises first."""
    today = today_ist()
    if (await working_days(db, today, 1))[0] != today:
        return
    at, tag = notify.morning_of(today), today.isoformat()
    async for u in db.users.find({"active": {"$ne": False}, "role": {"$in": ["admin", "manager", "staff"]}}, {"name": 1, "role": 1, "location_ids": 1}):
        uid = str(u["_id"])
        await notify.clear(db, "collections", "user", uid)
        if u["role"] != "admin" and not ((await get_permissions(u.get("role", "staff"))).get("module_credits") or {}).get("create"):
            continue
        got = await customers(db, location_scope_filter({**u, "id": uid}))
        rows, s = [r for r in got["rows"] if r["state"] == "today"], got["summary"]
        if rows:
            await notify.plan(db, kind="collections", source_type="user", source_id=uid, user_ids=[uid], title=f"Ask {len(rows)} customer{'s' if len(rows) != 1 else ''} for {money.money(round(s['today_amount']))}" + (f", {s['not_kept']} promise{'s' if s['not_kept'] != 1 else ''} not kept" if s["not_kept"] else ""),
                              message=". ".join(f"{r['name']}: {r['why']}" for r in rows[:4]) + (f". And {len(rows) - 4} more" if len(rows) > 4 else ""), link="/dashboard/credits?section=dues&show=today", notify_at=at, tag=tag)


# ───────────── for the report ─────────────
async def said(db, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Everything that was said by these customers, latest first, each promise with what came of it."""
    calls = await _calls(db, {r["key"]: r["bills"] for r in rows})
    return sorted((c for v in calls.values() for c in v), key=lambda c: c["at"], reverse=True)


def record(row: Dict[str, Any], user: Dict[str, Any], **said: Any) -> Dict[str, Any]:
    return {"key": row["key"], "name": row["name"], "phone": row["phone"], "owed": row["owed"], **said, "at": now_iso(), "day": today_ist().isoformat(), "by_id": user["id"], "by": user.get("name", "")}
