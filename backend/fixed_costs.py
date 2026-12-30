"""Costs that come back by themselves: rent, EB, internet, software, insurance, the auditor.

Each is set up once: its amount, how often it comes and the first day it was due. Whether a due day is paid isn't stored: it is, when an
expense in Accounts carries this cost and that day (`fixed_cost_id`, `fixed_for`). So a payment counts once, on every page, and when the
expense is deleted the day is open again. What nobody entered stays on the list until somebody pays it, or says it wasn't due.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple

from bson import ObjectId
from pymongo.errors import DuplicateKeyError

import money
import notify
import twice
from dates import add_months, days_between, fy_start, month_end, month_start, now_iso, to_day, today_ist
from locations import all_branches, location_scope_filter
from project_numbers import _f

EVERY = {1: "month", 2: "2 months", 3: "3 months", 6: "6 months", 12: "year"}
REMIND = {1: 3, 2: 3, 3: 7, 6: 15, 12: 15}          # days before, when nobody says
# key: (label, the words that give it away, months between when nobody says, is the amount different each time)
KINDS: Dict[str, Tuple[str, str, int, bool]] = {
    "rent": ("Rent", r"rent|lease", 1, False),
    "electricity": ("Electricity", r"eb|electricity|tneb|tangedco|tnpdcl|current bill|power bill", 2, True),
    "phone": ("Internet and phone", r"internet|wi ?fi|broadband|fib(?:er|re)(?:net)?|recharge|airtel|jio|bsnl|phone bill|mobile bill", 1, False),
    "software": ("Software and subscriptions", r"software|subscriptions?|hosting|domain|servers?|vps|odoo|tally|zoho|workspace|canva|adobe|chatgpt|openai|claude|hostinger|godaddy|crm|erp|microsoft|tech", 1, False),
    "insurance": ("Insurance", r"insurance|premium|lic", 12, False),
    "auditor": ("Auditor and filing", r"audit(?:ors?)?|accountants?|accounting|(?:gst|tds|return|itr) filing", 1, False),
    "upkeep": ("Cleaning and upkeep", r"cleaning|housekeeping|maintenance|watchman|security guard|water cans?|drinking water|pest control", 1, False),
    "licence": ("Membership and licences", r"membership|bni|licen[cs]es?|renewal|association|chamber", 12, False),
    "marketing": ("Advertising", r"advertis\w+|hoardings?", 1, False),
    "salary": ("Salary outside Payroll", r"salar(?:y|ies)|wages?|stipend", 1, False),
    "other": ("Other", r"(?!)", 1, False),
}
SALARY = re.compile(rf"\b(?:{KINDS['salary'][1]})\b")
NOT_FIXED = re.compile(r"\b(labour|transp?o\w*|lorry|auto|courier|courior|parcel|petrol|fuel|diesel|travel|sites?|projects?|purchased?|advance|incentives?|bonus|reimburs\w*|refund|lawyer|legal|repairs?|install\w*|deposit|stamp)\b")
MONTHS = "jan feb mar apr may jun jul aug sep sept oct nov dec january february march april june july august september october november december".split()
FILLER = {"the", "and", "for", "from", "of", "to", "in", "on", "by", "paid", "payment", "amount", "charge", "charges", "fee", "fees", "bill", "bills", "cost", "costs", "expense", "expenses", "expence", "expences", "month", "monthly", "year", "yearly", *MONTHS}
OF_A_MONTH = re.compile(rf"[\s,.(-]*\b(?:for|of|in)?\s*(?:the\s+month\s+of\s+)?\b(?:{'|'.join(MONTHS)})\b(?:\s+month)?[\s,.'’-]*(?:20\d\d|\d\d)?\b\)?", re.I)
OPEN = ("late", "due", "part")
AHEAD = 90              # days: what comes a few times a year is shown this long before
LOOK_BACK = 400


def month_name(day: Any) -> str:
    return f"{to_day(day):%b %Y}"


# ───────────── words ─────────────
def tokens(v: Any) -> set:
    return {x for x in re.findall(r"[a-z]{2,}", str(v or "").lower())} - FILLER


def name_of(v: Any) -> str:
    """What it is called without the month it was typed for: "Shop rent for Nov 2026" is "Shop rent"."""
    said = " ".join(str(v or "").split())
    return (OF_A_MONTH.sub(" ", said).strip(" ,.-") or said)[:80]


def kind_of(v: Any) -> Optional[str]:
    text = re.sub(r"[^a-z0-9]+", " ", str(v or "").lower()).strip()
    return next((k for k, (_, rx, _, _) in KINDS.items() if re.search(rf"\b(?:{rx})\b", text)), None)


def way(mode: Any) -> Optional[str]:
    """How it is usually paid; None when nobody has said, so the page asks instead of guessing."""
    m = money.mode_of(mode or "other")
    return None if m == "other" else m


def _near(a: float, b: float, share: float) -> bool:
    return abs(a - b) <= max(1.0, share * max(a, b))


# ───────────── due days ─────────────
def every(cost: Dict[str, Any]) -> int:
    return int(cost.get("every") or 1)


def due_days(cost: Dict[str, Any], until: date) -> List[date]:
    """Every due day up to `until`, from the first one. The 31st is the last day of a shorter month."""
    first, end, out = to_day(cost.get("first_due")), to_day(cost.get("ends_on")), []
    for i in range(1200 if first else 0):
        d = add_months(first, i * every(cost))
        if d > until or end and d > end:
            break
        out.append(d)
    return out


def next_after(cost: Dict[str, Any], day: date) -> Optional[date]:
    """The first due day after `day`; None once it has stopped."""
    first = to_day(cost.get("first_due"))
    if not first:
        return None
    if first > day:
        return first
    return next((d for d in due_days(cost, add_months(day, every(cost) + 1)) if d > day), None)


def stopped(cost: Dict[str, Any], today: date) -> bool:
    """Nothing more is due after today. What was missed before stays on the list."""
    end = to_day(cost.get("ends_on"))
    return bool(end and end <= today)


def typical(cost: Dict[str, Any], entries: List[Dict[str, Any]]) -> float:
    """What to expect: the amount that was agreed or, when it is different each time, the average of the last three bills."""
    if not cost.get("varies") or not entries:
        return _f(cost.get("amount"))
    bills: Dict[str, float] = defaultdict(float)
    for e in entries:
        bills[str(e.get("fixed_for"))] += _f(e.get("amount"))
    last = [bills[k] for k in sorted(bills)[-3:]]
    return round(sum(last) / len(last), 2)


def amount_on(cost: Dict[str, Any], entries: List[Dict[str, Any]], d: date) -> float:
    """What it was on that day: a rent that went up later counts from the day it did."""
    was = next((w for w in sorted(cost.get("was") or [], key=lambda w: w["until"]) if d.isoformat() < w["until"]), None)
    return _f(was["amount"]) if was else typical(cost, entries)


def was_until(cost: Dict[str, Any], since: str) -> List[Dict[str, Any]]:
    """Its old amounts, when a new one holds from `since` on: what was due before that day keeps the amount it had."""
    was = cost.get("was") or []
    return was if any(w["until"] == since for w in was) else [*(w for w in was if w["until"] < since), {"until": since, "amount": cost["amount"]}]


def days_of(cost: Dict[str, Any], entries: List[Dict[str, Any]], today: date, until: Optional[date] = None) -> List[Dict[str, Any]]:
    """Each due day with how it stands: paid, part (some of it), skipped, late, due (within the reminder) or later."""
    by, soon = defaultdict(list), today + timedelta(days=int(cost.get("remind_days") or 0))
    for e in entries:
        by[str(e.get("fixed_for"))[:10]].append(e)
    skips, out = {s["due"]: s for s in cost.get("skips") or []}, []
    for d in due_days(cost, until or soon):
        key, usual = d.isoformat(), amount_on(cost, entries, d)
        got = sorted(by.get(key, []), key=lambda e: str(e.get("entry_date")))
        paid = round(sum(_f(e.get("amount")) for e in got), 2)
        part = bool(got) and all(e.get("fixed_part") for e in got) and paid < usual - 0.5 and key not in skips
        state = "part" if part else "paid" if got else "skipped" if key in skips else "late" if d < today else "due" if d <= soon else "later"
        out.append({"due": key, "label": month_name(d), "state": state, "days": (d - today).days, "usual": usual, "paid": paid, "left": 0.0 if state in ("paid", "skipped") else round(usual - paid, 2),
                    "paid_on": got[-1].get("entry_date") if got else None, "why": skips[key].get("why") if state == "skipped" else None,
                    "entries": [{"id": str(e["_id"]), "day": e.get("entry_date"), "amount": _f(e.get("amount")), "what": e.get("description"), "by": e.get("entered_by"), "paid_by": money.MODE_LABEL.get(e.get("paid_by"), "")} for e in got]})
    return out


# ───────────── the list ─────────────
async def linked(db, ids: Iterable[str]) -> Dict[str, List[Dict[str, Any]]]:
    """{cost: the expenses that paid it}."""
    out: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    async for e in db.account_entries.find({"fixed_cost_id": {"$in": list(ids)}, "entry_type": {"$in": list(money.EXPENSES)}}):
        out[e["fixed_cost_id"]].append(e)
    return out


async def loose(db, loc: Optional[Dict[str, Any]], today: date) -> List[Dict[str, Any]]:
    """Expenses that aren't for a site and belong to no fixed cost yet, oldest first."""
    q = {"entry_type": {"$in": ["operational_expense", "marketing_expense"]}, "entry_date": {"$gte": (today - timedelta(days=LOOK_BACK)).isoformat()}, "fixed_cost_id": {"$in": [None, ""]}, "project_id": {"$in": [None, ""]}}
    return [e for e in await db.account_entries.find(q).sort([("entry_date", 1), ("created_at", 1)]).to_list(None) if money._in_branch(loc or {}, e.get("location_id"))]


def view(cost: Dict[str, Any], entries: List[Dict[str, Any]], today: date, names: Dict[str, str]) -> Dict[str, Any]:
    ahead = max([to_day(e.get("fixed_for")) or today for e in entries], default=today)          # paid before it was due
    days = days_of(cost, entries, today, max(today + timedelta(days=int(cost.get("remind_days") or 0)), ahead))
    open_, done, nxt = [d for d in days if d["state"] in OPEN], {d["due"] for d in days if d["state"] in ("paid", "skipped")}, next_after(cost, today - timedelta(days=1))
    while nxt and nxt.isoformat() in done:
        nxt = next_after(cost, nxt)
    last, over, amount = max(entries, key=lambda e: str(e.get("entry_date")), default=None), stopped(cost, today), typical(cost, entries)
    return {"id": str(cost["_id"]), **{k: cost.get(k) for k in ("name", "kind", "varies", "first_due", "ends_on", "location_id", "paid_by", "payee", "remind_days", "note")}, "amount": amount, "every": every(cost),
            "kind_label": KINDS.get(cost.get("kind"), KINDS["other"])[0], "every_label": f"every {EVERY[every(cost)]}", "branch": names.get(str(cost.get("location_id") or "")), "per_month": round(amount / every(cost), 2),
            "stopped": over, "state": "late" if any(d["state"] == "late" for d in open_) else "due" if open_ else "stopped" if over else "ok", "next_due": nxt.isoformat() if nxt else None,
            "open": open_, "open_amount": round(sum(d["left"] for d in open_), 2), "recent": [{k: d[k] for k in ("due", "label", "state")} for d in days if d["state"] != "later"][-12:],
            "last_paid": {"day": last.get("entry_date"), "amount": _f(last.get("amount"))} if last else None, "payments": len(entries),
            "paid_year": round(sum(_f(e.get("amount")) for e in entries if str(e.get("entry_date")) >= fy_start(today).isoformat()), 2)}


async def rows_of(db, loc: Optional[Dict[str, Any]] = None, today: Optional[date] = None) -> List[Dict[str, Any]]:
    """Each cost as {cost, entries, view}, by name."""
    today, raw = today or today_ist(), await db.fixed_costs.find(loc or {}).sort("name", 1).to_list(None)
    paid, names = await linked(db, [str(c["_id"]) for c in raw]), {b["id"]: b["short"] for b in await all_branches(db)}
    return [{"cost": c, "entries": paid[str(c["_id"])], "view": view(c, paid[str(c["_id"])], today, names)} for c in raw]


def totals(rows: List[Dict[str, Any]], today: date) -> Dict[str, Any]:
    """What it comes to: each month, this month, and what nobody has entered."""
    going, days = [r["view"] for r in rows if not r["view"]["stopped"]], [d for r in rows for d in r["view"]["open"]]
    late, soon = [d for d in days if d["state"] == "late"], [d for d in days if d["state"] != "late"]
    month = [d for r in rows for d in days_of(r["cost"], r["entries"], today, month_end(today)) if d["due"] >= month_start(today).isoformat()]
    per = round(sum(v["per_month"] for v in going), 2)
    return {"count": len(going), "per_month": per, "per_year": round(per * 12, 2), "month": {"label": f"{today:%B}", "paid": round(sum(d["paid"] for d in month), 2), "left": round(sum(d["left"] for d in month), 2)},
            "late": len(late), "late_amount": round(sum(d["left"] for d in late), 2), "due": len(soon), "due_amount": round(sum(d["left"] for d in soon), 2)}


async def book(db, loc: Optional[Dict[str, Any]] = None, today: Optional[date] = None) -> Dict[str, Any]:
    """What the page shows: the totals, what is to be paid, renewals to come, the list, and what looks like one in the expenses."""
    today = today or today_ist()
    rows, free = await rows_of(db, loc, today), await loose(db, loc, today)
    costs, used, where = [r["cost"] for r in rows], set(), await towns(db)
    for r in rows:
        for d in r["view"]["open"]:
            near = [e for e in free if e["_id"] not in used and _fits(r["cost"], d["due"], e.get("entry_date")) and alike(r["cost"], e, costs, where)]
            if near:
                e = min(near, key=lambda e: abs(days_between(d["due"], e.get("entry_date"))))
                used.add(e["_id"])
                d["maybe"] = {"id": str(e["_id"]), "what": e.get("description"), "amount": _f(e.get("amount")), "day": e.get("entry_date")}
    views = [r["view"] for r in rows]
    pay = sorted((v for v in views if v["open"]), key=lambda v: (v["open"][0]["due"], v["name"].lower()))
    ahead = [{**{k: v[k] for k in ("id", "name", "kind_label", "amount", "varies")}, "due": v["next_due"], "days": days_between(today.isoformat(), v["next_due"])} for v in views if v["every"] >= 3 and v["next_due"] and not v["open"]]
    rank = {"late": 0, "due": 1, "ok": 2, "stopped": 3}
    return {"summary": totals(rows, today), "to_pay": pay, "ahead": sorted((a for a in ahead if a["days"] <= AHEAD), key=lambda a: a["due"]), "costs": sorted(views, key=lambda v: (rank[v["state"]], v["next_due"] or "9", v["name"].lower())),
            "suggestions": await suggestions(db, costs, [e for e in free if e["_id"] not in used])}


async def one(db, cost: Dict[str, Any], today: Optional[date] = None) -> Dict[str, Any]:
    """One cost with its due days, latest first, up to the next one to pay."""
    today, id_ = today or today_ist(), str(cost["_id"])
    entries, names = (await linked(db, [id_]))[id_], {b["id"]: b["short"] for b in await all_branches(db)}
    v = view(cost, entries, today, names)
    days = days_of(cost, entries, today, max([to_day(x) for x in (today.isoformat(), v["next_due"], *(e.get("fixed_for") for e in entries)) if to_day(x)]))
    known = {d["due"] for d in days}
    return {**v, "days": days[::-1][:36], "earlier": [{"id": str(e["_id"]), "day": e.get("entry_date"), "amount": _f(e.get("amount")), "what": e.get("description")} for e in entries if e.get("fixed_for") not in known]}


# ───────────── which expense is which cost ─────────────
def _same_place(cost: Dict[str, Any], e: Dict[str, Any]) -> bool:
    a, b = str(cost.get("location_id") or ""), str(e.get("location_id") or "")
    return not a or not b or a == b


async def towns(db) -> Dict[str, str]:
    """{a word that names a branch: its id}, so "Rent, Salem" isn't taken for the office's."""
    return {w: b["id"] for b in await all_branches(db) for w in tokens(f"{b['short']} {b['district']}") if len(w) > 3}


def alike(cost: Dict[str, Any], e: Dict[str, Any], costs: List[Dict[str, Any]], where: Dict[str, str]) -> bool:
    """Is this expense, by its words and amount, a payment of that cost? The kind alone ("rent") is enough while there is one of that
    kind and the words name no other branch."""
    name, said, kind = tokens(cost.get("name")), tokens(e.get("description")), cost.get("kind")
    only = kind != "other" and kind_of(e.get("description")) == kind and sum(1 for c in costs if c.get("kind") == kind and _same_place(c, e)) == 1
    elsewhere = any(where[w] != cost.get("location_id") for w in said - name if w in where)
    return _same_place(cost, e) and not elsewhere and (bool(name) and name <= said or only) and _near(_f(e.get("amount")), _f(cost.get("amount")), 0.6 if cost.get("varies") else 0.35)


def _fits(cost: Dict[str, Any], due: Any, day: Any) -> bool:
    """Could money paid on `day` be for that due day? A little before it, or up to half the time to the next one after it."""
    gap = days_between(due, day)
    return -(10 if every(cost) == 1 else 30) <= gap <= {1: 20, 2: 30, 3: 45}.get(every(cost), 60)


def _day_for(cost: Dict[str, Any], entries: List[Dict[str, Any]], day: Any, today: date, states: Tuple[str, ...]) -> Optional[Dict[str, Any]]:
    """The due day a payment of that date belongs to: one that is open first, then the nearest."""
    near = [d for d in days_of(cost, entries, today, add_months(today, every(cost) + 1)) if d["state"] in states and _fits(cost, d["due"], day)]
    return min(near, key=lambda d: (d["state"] == "later", abs(days_between(d["due"], day))), default=None)


async def recognise(db, doc: Dict[str, Any], anyway: bool = False) -> Optional[Dict[str, Any]]:
    """An expense typed by hand that is one of the fixed costs gets its `fixed_cost_id` and `fixed_for`, so it isn't asked for again.
    When that day was paid already, it asks whether this is another one."""
    if doc.get("entry_type") not in ("operational_expense", "marketing_expense") or doc.get("project_id") or doc.get("fixed_cost_id"):
        return None
    today = today_ist()
    costs, where = [c for c in await db.fixed_costs.find({}).to_list(None) if not stopped(c, today)], await towns(db)
    hits = [c for c in costs if alike(c, doc, costs, where) and (c.get("varies") or abs(_f(c.get("amount")) - _f(doc["amount"])) < 1)]
    hits = [c for c in hits if c.get("location_id") and c.get("location_id") == doc.get("location_id")] or hits
    if len(hits) != 1:
        return None
    cost, id_ = hits[0], str(hits[0]["_id"])
    entries = (await linked(db, [id_]))[id_]
    d = _day_for(cost, entries, doc["entry_date"], today, (*OPEN, "later"))
    if d:
        doc.update({"fixed_cost_id": id_, "fixed_for": d["due"]})
        return {"id": id_, "name": cost["name"], "due": d["due"], "label": d["label"]}
    d = None if anyway else _day_for(cost, entries, doc["entry_date"], today, ("paid",))
    if d:
        raise twice.Repeated(f"{cost['name']} for {d['label']} is entered already.", [{"title": f"{money.money(e['amount'])} for {e['what']}", "day": e["day"], "by": e["by"] or "", "link": f"/dashboard/credits?section=fixed&cost={id_}"} for e in d["entries"]])
    return None


async def suggestions(db, costs: List[Dict[str, Any]], free: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Expenses that look as if they come back: rent, EB, a subscription; or the same words and about the same amount in two months."""
    no = set((await db.fixed_cost_settings.find_one({"_id": "main"}) or {}).get("not_fixed") or [])
    groups, names, out = defaultdict(list), [tokens(c.get("name")) for c in costs], []
    for e in free:
        groups[" ".join(sorted(tokens(e.get("description"))))].append(e)
    for key, es in groups.items():
        last, words = es[-1], set(key.split())
        kind, steady = kind_of(last.get("description")), all(_near(_f(e["amount"]), _f(last["amount"]), 0.25) for e in es)
        again = steady and len({str(e["entry_date"])[:7] for e in es}) > 1
        if not key or key in no or NOT_FIXED.search(str(last.get("description")).lower()) or kind in (None, "salary") and not again or any(n and (n <= words or words <= n) for n in names):
            continue
        kind = kind or ("marketing" if last["entry_type"] == "marketing_expense" else "other")
        gaps = sorted(days_between(a["entry_date"], b["entry_date"]) for a, b in zip(es, es[1:]) if a["entry_date"][:7] != b["entry_date"][:7])
        out.append({"key": key, "name": name_of(last["description"]), "kind": kind, "kind_label": KINDS[kind][0], "amount": _f(last["amount"]), "varies": KINDS[kind][3] or not steady, "every": min(EVERY, key=lambda n: abs(n * 30.4 - gaps[len(gaps) // 2])) if gaps else KINDS[kind][2],
                    "first_due": es[0]["entry_date"], "last_on": last["entry_date"], "times": len(es), "location_id": last.get("location_id"), "paid_by": way(last.get("paid_by")), "entry_ids": [str(e["_id"]) for e in es]})
    return sorted(out, key=lambda s: (-s["times"], -s["amount"]))[:12]


async def begin(db) -> int:
    """The list starts with what the expenses already show: the rent, EB, software and so on, each with the payments that are in. What
    is only a guess (the same words twice, a salary) waits on the page for a yes."""
    if await db.fixed_costs.count_documents({}):
        return 0
    try:
        await db.fixed_cost_settings.insert_one({"_id": "begun", "at": now_iso()})          # two server processes start at the same time
    except DuplicateKeyError:
        return 0
    found = [s for s in await suggestions(db, [], await loose(db, None, today_ist())) if s["kind"] not in ("salary", "marketing", "other")]
    for s in found:
        s = {**s, "remind_days": REMIND[s["every"]], "payee": "", "note": "", "ends_on": None, "created_at": now_iso(), "created_by": "From the expenses"}
        await adopt(db, (await db.fixed_costs.insert_one({k: v for k, v in s.items() if k not in ("key", "kind_label", "last_on", "times", "entry_ids")})).inserted_id, s["entry_ids"])
    return len(found)


async def adopt(db, cost_id: Any, entry_ids: List[str]) -> int:
    """Expenses that are in already become its payments, each for the due day nearest to it."""
    cost, today, n = await db.fixed_costs.find_one({"_id": cost_id}), today_ist(), 0
    q = {"_id": {"$in": [ObjectId(i) for i in entry_ids if ObjectId.is_valid(i)]}, "entry_type": {"$in": list(money.EXPENSES)}, "fixed_cost_id": {"$in": [None, ""]}}
    for e in await db.account_entries.find(q).sort("entry_date", 1).to_list(None):
        d = _day_for(cost, (await linked(db, [str(cost_id)]))[str(cost_id)], e["entry_date"], today, (*OPEN, "later", "paid"))
        if d:
            await db.account_entries.update_one({"_id": e["_id"]}, {"$set": {"fixed_cost_id": str(cost_id), "fixed_for": d["due"]}})
            n += 1
    return n


def moved(cost: Dict[str, Any], entries: List[Dict[str, Any]], today: date) -> List[Tuple[Any, str]]:
    """After its day or rhythm changed: (payment, the due day it belongs to now) for the ones that move. One that is far from every
    due day (the list starts later now) keeps its own."""
    days, out = [d.isoformat() for d in due_days(cost, add_months(max([today, *(to_day(e.get("fixed_for")) or today for e in entries)]), every(cost)))], []
    for e in entries:
        near = min(days, key=lambda d: abs(days_between(d, e.get("fixed_for"))), default=None)
        if near and near != e.get("fixed_for") and abs(days_between(near, e.get("fixed_for"))) <= 16 * every(cost):
            out.append((e["_id"], near))
    return out


# ───────────── what goes out every month ─────────────
async def every_month(db, fixed: float) -> Dict[str, Any]:
    """What has to be paid each month whatever is sold, and the sales that carry it at what this year's sales really left after the
    goods and the installations (branch_profit)."""
    from branch_profit import work_out
    from loans import REVOLVING, apply_payments
    today = today_ist()
    parts = [{"key": "fixed", "label": "Fixed costs", "amount": fixed, "note": None}]
    run = await db.payroll_runs.find({"status": {"$in": ["approved", "paid"]}, "month": {"$gte": add_months(today, -3).isoformat()[:7]}}, {"totals": 1, "month": 1}).sort("month", -1).limit(1).to_list(1)
    if run:
        t = run[0].get("totals") or {}
        parts.append({"key": "salaries", "label": "Salaries", "amount": round(_f(t.get("cost") or t.get("net")), 2), "note": f"Payroll of {month_name(run[0]['month'] + '-01')}"})
    else:          # typed as expenses: the last whole month that has them
        typed: Dict[str, float] = defaultdict(float)
        async for e in db.account_entries.find({"entry_type": "operational_expense", "entry_date": {"$gte": add_months(month_start(today), -6).isoformat(), "$lt": month_start(today).isoformat()}, "fixed_cost_id": {"$in": [None, ""]}, "project_id": {"$in": [None, ""]}}, {"description": 1, "amount": 1, "entry_date": 1}):
            if SALARY.search(str(e.get("description")).lower()):
                typed[e["entry_date"][:7]] += _f(e.get("amount"))
        if typed:
            parts.append({"key": "salaries", "label": "Salaries", "amount": round(typed[max(typed)], 2), "note": f"Typed as expenses in {month_name(max(typed) + '-01')}"})
    emi = 0.0
    async for l in db.loans.find({"status": {"$in": [None, "active"]}, "loan_type": {"$nin": list(REVOLVING)}, "emi_amount": {"$gt": 0}}):
        emi += _f(l["emi_amount"]) if apply_payments(l, await db.loan_payments.find({"loan_id": str(l["_id"])}).to_list(None))["balance"] > 0 else 0
    if emi:
        parts.append({"key": "emi", "label": "Loan EMIs", "amount": round(emi, 2), "note": None})
    limits = await money.overdrafts(db)
    interest = round(sum(x["interest_month"] for x in limits if x["entered"]), 2)
    if interest:
        parts.append({"key": "od", "label": "Overdraft interest", "amount": interest, "note": "On what is used now"})
    year = (await work_out(db, fy_start(today).isoformat(), today.isoformat()))["total"]
    total, known = round(sum(p["amount"] for p in parts), 2), round(year["net"] - year["unknown"], 2)
    need = lambda v: round(v * known / year["gross"]) if known > 0 and year["gross"] > 0 else None  # noqa: E731
    return {"parts": parts, "total": total, "missing": [w for w, there in (("salaries", any(p["key"] == "salaries" for p in parts)), ("overdraft", all(x["entered"] for x in limits))) if not there],
            "margin_pct": year["margin_pct"] if known > 0 else None, "known": known, "sold": year["net"], "sales_for_fixed": need(fixed), "sales_for_all": need(total)}


# ───────────── reminders ─────────────
def when(days: int) -> str:
    return "today" if days == 0 else "tomorrow" if days == 1 else f"in {days} days" if days > 0 else "yesterday" if days == -1 else f"{-days} days ago"


def line(v: Dict[str, Any]) -> str:
    """One cost in a sentence: "Office rent ₹5,000, due tomorrow" or "EB ₹4,200, 2 missed"."""
    late = sum(1 for d in v["open"] if d["state"] == "late")
    return f"{v['name']} {money.money(round(v['open_amount']))}, " + (f"{late} missed" if late > 1 else f"due {when(v['open'][0]['days'])}")


async def remind(db, get_permissions) -> None:
    """In the morning, to whoever enters expenses: what is due soon and what nobody entered. Only on the days that matter: when a
    reminder starts, on the due day, the day after, and on Mondays while something is missed."""
    today, rows = today_ist(), await rows_of(db)
    async for u in db.users.find({"active": {"$ne": False}, "role": {"$in": ["admin", "manager", "staff"]}}, {"name": 1, "role": 1, "location_ids": 1}):
        uid = str(u["_id"])
        await notify.clear(db, "fixed_costs", "user", uid)
        if u["role"] != "admin" and not ((await get_permissions(u["role"])).get("module_credits") or {}).get("create"):
            continue
        loc = location_scope_filter({**u, "id": uid})
        pay = sorted((r["view"] for r in rows if r["view"]["open"] and money._in_branch(loc, r["cost"].get("location_id"))), key=lambda v: v["open"][0]["due"])
        if not any(d["days"] in (-1, 0, v["remind_days"]) or d["days"] < 0 and today.weekday() == 0 for v in pay for d in v["open"]):
            continue
        title = line(pay[0]) if len(pay) == 1 else f"{len(pay)} fixed costs to pay, {money.money(round(sum(v['open_amount'] for v in pay)))}"
        message = (". ".join(line(v) for v in pay[:4]) + (f". And {len(pay) - 4} more" if len(pay) > 4 else "") if len(pay) > 1 else "Press Paid once it is paid") + (". Paid already? Enter it, so the profit is right" if any(d["state"] == "late" for v in pay for d in v["open"]) else "")
        await notify.plan(db, kind="fixed_costs", source_type="user", source_id=uid, user_ids=[uid], title=title, message=message, link="/dashboard/credits?section=fixed", notify_at=notify.morning_of(today), tag=today.isoformat())


async def calendar_items(db, start: date, end: date, user: Dict[str, Any]) -> List[Dict[str, Any]]:
    out, today = [], today_ist()
    for r in await rows_of(db, location_scope_filter(user), today):
        for d in days_of(r["cost"], r["entries"], today, end):
            if d["due"] >= start.isoformat() and d["state"] != "skipped":
                out.append({"date": d["due"], "title": f"{r['cost']['name']} {money.money(round(d['paid'] or d['usual']))}", "detail": {"paid": "Paid", "late": "Missed"}.get(d["state"]), "source": "fixed_costs", "link": f"/dashboard/credits?section=fixed&cost={r['view']['id']}", "id": f"fixed-{r['view']['id']}-{d['due']}"})
    return out
