"""Accounts → Fixed costs: rent, EB, software, insurance and the like. The list, paying, what nobody entered and renewals. The rules are
in fixed_costs.py; a payment is an ordinary expense of Accounts."""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import fixed_costs as fixed
import money
import twice
from core import check_module_permission, create_audit_log, db, get_current_user
from dates import add_months, now_iso, to_day, today_ist
from guard import not_twice, oid
from locations import location_allowed, location_scope_filter
from routes.accounts import _entry, _has_overdraft, _its_branch, _reader

router = APIRouter()
UNDO_MINUTES = 15


class CostIn(BaseModel):
    name: str
    amount: float
    first_due: str                              # YYYY-MM-DD: the first day it was, or will be, due
    kind: str = "other"                         # see fixed_costs.KINDS
    every: int = 1                              # months between: 1, 2, 3, 6 or 12
    varies: bool = False                        # a different amount each time, like EB
    location_id: Optional[str] = None           # the branch it is for; "all" = shared by every branch; left out = the branch of who enters it
    paid_by: Optional[str] = None               # how it is usually paid: cash|bank|upi|card|cheque|od
    payee: Optional[str] = ""
    remind_days: Optional[int] = None           # how many days before to remind
    note: Optional[str] = ""
    entry_ids: List[str] = Field(default_factory=list)          # expenses that are in already and were payments of it


class CostChange(BaseModel):
    name: Optional[str] = None
    amount: Optional[float] = None
    first_due: Optional[str] = None
    kind: Optional[str] = None
    every: Optional[int] = None
    varies: Optional[bool] = None
    location_id: Optional[str] = None
    paid_by: Optional[str] = None
    payee: Optional[str] = None
    remind_days: Optional[int] = None
    note: Optional[str] = None
    ends_on: Optional[str] = None               # the last day it can be due; "" = it goes on
    from_start: bool = False                    # the new amount is also right for the days before today


class Payment(BaseModel):
    due: str
    amount: float
    paid_on: Optional[str] = None               # today when left out


class PayIn(BaseModel):
    payments: List[Payment]
    paid_by: Optional[str] = None
    note: Optional[str] = ""
    part: bool = False                          # only some of it: the rest is still to pay
    new_amount: bool = False                    # it is this much from now on
    anyway: bool = False


class LinkIn(BaseModel):
    entry_id: str
    due: Optional[str] = None


class SkipIn(BaseModel):
    due: List[str]
    why: Optional[str] = ""
    undo: bool = False


class IgnoreIn(BaseModel):
    key: str = Field(max_length=300)


async def _cost(user: Dict[str, Any], cost_id: str) -> Dict[str, Any]:
    c = await db.fixed_costs.find_one({"_id": oid(cost_id, "This fixed cost")})
    if not c or not location_allowed(user, c.get("location_id")):
        raise HTTPException(status_code=404, detail="This fixed cost was not found")
    return c


def _checked(v: Dict[str, Any]) -> Dict[str, Any]:
    name, first, today = " ".join(str(v.get("name") or "").split())[:80], to_day(v.get("first_due")), today_ist()
    if not name:
        raise HTTPException(status_code=400, detail="Say what it is for, like Office rent")
    if v.get("kind") not in fixed.KINDS:
        raise HTTPException(status_code=400, detail=f"Pick what kind of cost it is: {', '.join(fixed.KINDS)}")
    if v.get("every") not in fixed.EVERY:
        raise HTTPException(status_code=400, detail="Pick how often it comes: every month, every 2, 3 or 6 months, or every year")
    if not first or not today.year - 10 <= first.year <= today.year + 5:
        raise HTTPException(status_code=400, detail="Enter the first day it is due")
    remind = fixed.REMIND[v["every"]] if v.get("remind_days") is None else int(v["remind_days"])
    if not 0 <= remind <= 60:
        raise HTTPException(status_code=400, detail="A reminder can come up to 60 days before")
    return {"name": name, "kind": v["kind"], "amount": money.clean_amount(v.get("amount")), "every": v["every"], "varies": bool(v.get("varies")), "first_due": first.isoformat(), "paid_by": money.clean_mode(v["paid_by"]) if v.get("paid_by") else None,
            "payee": str(v.get("payee") or "").strip()[:120], "remind_days": remind, "note": str(v.get("note") or "").strip()[:500]}


async def _only_one(doc: Dict[str, Any], skip: Any = None) -> None:
    async for c in db.fixed_costs.find({"_id": {"$ne": skip}, "location_id": doc.get("location_id")}):
        if c["name"].lower() == doc["name"].lower() and not fixed.stopped(c, today_ist()):
            raise HTTPException(status_code=409, detail=f"{c['name']} is on the list already. Change that one, or give this one another name")


async def _days(cost: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Its due days up to a year from now, each with how it stands."""
    id_ = str(cost["_id"])
    return {d["due"]: d for d in fixed.days_of(cost, (await fixed.linked(db, [id_]))[id_], today_ist(), add_months(today_ist(), 13))}


# ───────────── the list ─────────────
@router.get("/accounts/fixed")
async def list_fixed(request: Request, location_id: Optional[str] = None):
    """The fixed costs with what is to be paid, what nobody entered and renewals to come. Admins also see all that goes out every
    month, with salaries and EMIs, and the sales that carry it."""
    user = await _reader(request)
    out = await fixed.book(db, location_scope_filter(user, location_id))
    out["every_month"] = await fixed.every_month(db, out["summary"]["per_month"]) if user["role"] == "admin" and not location_id else None
    return {**out, "kinds": [{"key": k, "label": label, "every": n, "varies": varies} for k, (label, _, n, varies) in fixed.KINDS.items()], "every": [{"key": k, "label": f"Every {v}"} for k, v in fixed.EVERY.items()]}


@router.post("/accounts/fixed")
async def add_fixed(payload: CostIn, request: Request):
    user = await get_current_user(request)
    doc = {**_checked(payload.model_dump()), "ends_on": None, "location_id": user.get("branch_id"), "created_at": now_iso(), "created_by": user.get("name", ""), "created_by_id": user["id"]}
    await _its_branch(user, doc, payload.location_id)
    doc.pop("shared", None)
    await _has_overdraft(doc)
    await _only_one(doc)
    async with not_twice(db, f"fixed:{user['id']}:{doc['name'].lower()}:{doc['location_id']}", doc["name"]):
        made = await db.fixed_costs.insert_one(doc)
    n = await fixed.adopt(db, made.inserted_id, payload.entry_ids[:60]) if payload.entry_ids else 0
    await create_audit_log(user["id"], user.get("name", ""), "create", "fixed_cost", str(made.inserted_id), None, doc)
    return {"id": str(made.inserted_id), "payments": n, "message": f"{doc['name']} is on the list" + (f", with {n} payment{'s' if n != 1 else ''} already entered" if n else "")}


@router.post("/accounts/fixed/ignore")
async def not_a_fixed_cost(payload: IgnoreIn, request: Request):
    """This expense doesn't come back by itself: it isn't suggested again."""
    user = await get_current_user(request)
    key = " ".join(sorted(fixed.tokens(payload.key)))
    if key:
        await db.fixed_cost_settings.update_one({"_id": "main"}, {"$addToSet": {"not_fixed": key}}, upsert=True)
        await create_audit_log(user["id"], user.get("name", ""), "update", "fixed_cost", "suggestions", None, {"not_fixed": key})
    return {"message": "It won't be suggested again"}


@router.get("/accounts/fixed/{cost_id}")
async def get_fixed(cost_id: str, request: Request):
    """One fixed cost with each due day: paid, skipped, not entered or still to come."""
    return await fixed.one(db, await _cost(await _reader(request), cost_id))


@router.put("/accounts/fixed/{cost_id}")
async def change_fixed(cost_id: str, payload: CostChange, request: Request):
    """Changes it, stops it (`ends_on`) or starts it again (`ends_on` empty). Payments that are in stay; when the day changes they go
    with it."""
    user = await get_current_user(request)
    cost, today = await _cost(user, cost_id), today_ist()
    given = {k: v for k, v in payload.model_dump(exclude_unset=True).items() if v is not None}
    doc = {**_checked({**cost, **given}), "location_id": cost.get("location_id"), "ends_on": cost.get("ends_on"), "was": cost.get("was") or [], "skips": cost.get("skips") or []}
    if "every" in given and "remind_days" not in given and cost.get("remind_days") == fixed.REMIND.get(cost.get("every")):
        doc["remind_days"] = fixed.REMIND[doc["every"]]
    await _its_branch(user, doc, payload.location_id)
    doc.pop("shared", None)
    if "paid_by" in given:
        await _has_overdraft(doc)
    if doc["name"].lower() != cost["name"].lower() or doc["location_id"] != cost.get("location_id"):
        await _only_one(doc, cost["_id"])
    if doc["amount"] != cost["amount"]:
        doc["was"] = [] if payload.from_start else fixed.was_until(cost, today.isoformat())
    if "ends_on" in given:
        end = to_day(given["ends_on"])
        if given["ends_on"] and not end:
            raise HTTPException(status_code=400, detail="Enter the last day as a date")
        if not end and fixed.stopped(cost, today):          # it was stopped for a while: what lies between isn't missing
            doc["skips"] = [*doc["skips"], *({"due": d.isoformat(), "why": "Stopped then", "by": user.get("name", ""), "at": now_iso()} for d in fixed.due_days({**doc, "ends_on": None}, today - timedelta(days=1)) if d.isoformat() > cost["ends_on"])]
        doc["ends_on"] = end.isoformat() if end else None
    await db.fixed_costs.update_one({"_id": cost["_id"]}, {"$set": {**doc, "updated_at": now_iso()}})
    if (doc["first_due"], doc["every"]) != (cost.get("first_due"), cost.get("every")):
        for entry_id, due in fixed.moved(doc, (await fixed.linked(db, [cost_id]))[cost_id], today):
            await db.account_entries.update_one({"_id": entry_id}, {"$set": {"fixed_for": due}})
    await create_audit_log(user["id"], user.get("name", ""), "update", "fixed_cost", cost_id, {k: cost.get(k) for k in doc}, doc)
    again = "ends_on" in given and cost.get("ends_on") and not doc["ends_on"]
    return {"message": f"{doc['name']} goes on again" if again else f"{doc['name']} is stopped. What was paid stays" if doc["ends_on"] and "ends_on" in given else f"{doc['name']} is changed"}


@router.delete("/accounts/fixed/{cost_id}")
async def delete_fixed(cost_id: str, request: Request):
    """Takes it off the list. Its payments stay in the expenses."""
    user = await get_current_user(request)
    cost = await _cost(user, cost_id)
    entries = (await fixed.linked(db, [cost_id]))[cost_id]
    keys = {" ".join(sorted(fixed.tokens(e.get("description")))) for e in entries} - {""}
    await db.account_entries.update_many({"fixed_cost_id": cost_id}, {"$unset": {"fixed_cost_id": "", "fixed_for": "", "fixed_part": ""}})
    await db.fixed_costs.delete_one({"_id": cost["_id"]})
    if keys:          # and it isn't suggested straight away again
        await db.fixed_cost_settings.update_one({"_id": "main"}, {"$addToSet": {"not_fixed": {"$each": sorted(keys)}}}, upsert=True)
    await create_audit_log(user["id"], user.get("name", ""), "delete", "fixed_cost", cost_id, cost, None)
    return {"message": f"{cost['name']} is off the list" + (f". Its {len(entries)} payment{'s stay' if len(entries) != 1 else ' stays'} in the expenses" if entries else "")}


# ───────────── paying ─────────────
@router.post("/accounts/fixed/{cost_id}/pay")
async def pay_fixed(cost_id: str, payload: PayIn, request: Request):
    """Enters one or more of its payments as expenses, each for its own due day."""
    user = await get_current_user(request)
    cost = await _cost(user, cost_id)
    if not payload.payments or len({p.due for p in payload.payments}) != len(payload.payments):
        raise HTTPException(status_code=400, detail="Tick what was paid, each once")
    mode = payload.paid_by or cost.get("paid_by")
    if not mode:
        raise HTTPException(status_code=400, detail="Say how it was paid: cash, UPI, bank, card or cheque")
    days, docs, one = await _days(cost), [], len(payload.payments) == 1
    for p in payload.payments:
        d = days.get(p.due)
        if not d:
            raise HTTPException(status_code=400, detail=f"{cost['name']} isn't due on {p.due}")
        if d["state"] == "paid":
            raise HTTPException(status_code=409, detail=f"{cost['name']} for {d['label']} is paid already")
        note = (payload.note or "").strip()[:200]
        docs.append({**_entry({"entry_type": "marketing_expense" if cost.get("kind") == "marketing" else "operational_expense", "entry_date": p.paid_on or today_ist().isoformat(), "amount": p.amount, "paid_by": mode, "description": f"{cost['name']}, {d['label']}" + (f" ({note})" if note else "")}),
                     "location_id": cost.get("location_id"), "shared": not cost.get("location_id"), "entered_by_id": user["id"], "entered_by": user.get("name", ""), "created_at": now_iso(), "fixed_cost_id": cost_id, "fixed_for": p.due,
                     **({"fixed_part": True} if payload.part and one and p.amount < d["left"] - 0.5 else {}), **({"repeat_ok": True} if payload.anyway else {})})
    await _has_overdraft(docs[0])
    for doc in docs:
        await twice.spending(db, doc, payload.anyway)
    ids = []
    for doc in sorted(docs, key=lambda x: x["fixed_for"]):
        async with not_twice(db, f"fixed:{cost_id}:{doc['fixed_for']}:{doc['amount']}", f"{cost['name']} for {days[doc['fixed_for']]['label']}", 8, again=payload.anyway):
            ids.append(str((await db.account_entries.insert_one(doc)).inserted_id))
        await create_audit_log(user["id"], user.get("name", ""), "create", "account_entry", ids[-1], None, doc)
    upd: Dict[str, Any] = {} if cost.get("paid_by") else {"paid_by": docs[0]["paid_by"]}
    if payload.new_amount and one and not cost.get("varies") and not payload.part and docs[0]["amount"] != cost["amount"]:
        upd.update({"amount": docs[0]["amount"], "was": fixed.was_until(cost, docs[0]["fixed_for"])})
    done = {d["fixed_for"] for d in docs}
    if any(s["due"] in done for s in cost.get("skips") or []):
        upd["skips"] = [s for s in cost["skips"] if s["due"] not in done]
    if upd:
        await db.fixed_costs.update_one({"_id": cost["_id"]}, {"$set": {**upd, "updated_at": now_iso()}})
    total = money.money(round(sum(d["amount"] for d in docs), 2))
    return {"ids": ids, "message": f"{cost['name']} for {days[docs[0]['fixed_for']]['label']} is entered: {total}" if one else f"{len(docs)} payments of {cost['name']} are entered: {total}"}


async def _payment(user: Dict[str, Any], cost_id: str, entry_id: str) -> Dict[str, Any]:
    e = await db.account_entries.find_one({"_id": oid(entry_id, "This payment")})
    if not e or e.get("fixed_cost_id") != cost_id or not location_allowed(user, e.get("location_id")):
        raise HTTPException(status_code=404, detail="This payment was not found")
    return e


@router.post("/accounts/fixed/{cost_id}/undo")
async def undo_payment(cost_id: str, payload: LinkIn, request: Request):
    """Takes a payment out that was just entered by mistake: whoever entered it for a quarter of an hour, someone who may delete in Accounts any
    time."""
    user = await get_current_user(request)
    cost, e = await _cost(user, cost_id), await _payment(user, cost_id, payload.entry_id)
    since = (datetime.now(timezone.utc) - timedelta(minutes=UNDO_MINUTES)).isoformat()
    if not await check_module_permission(user, "module_credits", "delete") and not (e.get("entered_by_id") == user["id"] and str(e.get("created_at")) >= since):
        raise HTTPException(status_code=403, detail="Only someone who may delete in Accounts can take this payment out now")
    await db.account_entries.delete_one({"_id": e["_id"]})
    await db.recent_saves.delete_many({"_id": {"$regex": f"^fixed:{cost_id}:{e['fixed_for']}:"}})          # so the right one can be entered at once
    await create_audit_log(user["id"], user.get("name", ""), "delete", "account_entry", payload.entry_id, e, None)
    return {"message": f"Taken out. {cost['name']} for {fixed.month_name(e['fixed_for'])} is open again"}


@router.post("/accounts/fixed/{cost_id}/link")
async def link_payment(cost_id: str, payload: LinkIn, request: Request):
    """An expense that is in already was this payment."""
    user = await get_current_user(request)
    cost = await _cost(user, cost_id)
    e, d = await db.account_entries.find_one({"_id": oid(payload.entry_id, "This expense")}), (await _days(cost)).get(payload.due or "")
    if not e or not location_allowed(user, e.get("location_id")) or e.get("entry_type") not in money.EXPENSES:
        raise HTTPException(status_code=404, detail="This expense was not found")
    if e.get("fixed_cost_id"):
        raise HTTPException(status_code=409, detail="This expense is a payment of a fixed cost already")
    if not d or d["state"] == "paid":
        raise HTTPException(status_code=409 if d else 400, detail=f"{cost['name']} for {d['label']} is paid already" if d else "Pick which one it was for")
    await db.account_entries.update_one({"_id": e["_id"]}, {"$set": {"fixed_cost_id": cost_id, "fixed_for": payload.due}})
    await create_audit_log(user["id"], user.get("name", ""), "update", "account_entry", payload.entry_id, None, {"fixed_cost_id": cost_id, "fixed_for": payload.due})
    return {"message": f"Counted as {cost['name']} for {d['label']}"}


@router.post("/accounts/fixed/{cost_id}/unlink")
async def unlink_payment(cost_id: str, payload: LinkIn, request: Request):
    """That expense was for something else: it stays, and the due day is open again."""
    user = await get_current_user(request)
    cost, e = await _cost(user, cost_id), await _payment(user, cost_id, payload.entry_id)
    await db.account_entries.update_one({"_id": e["_id"]}, {"$unset": {"fixed_cost_id": "", "fixed_for": "", "fixed_part": ""}})
    await create_audit_log(user["id"], user.get("name", ""), "update", "account_entry", payload.entry_id, {"fixed_cost_id": cost_id, "fixed_for": e.get("fixed_for")}, {"fixed_cost_id": None})
    return {"message": f"The expense stays. {cost['name']} for {fixed.month_name(e['fixed_for'])} is open again"}


@router.post("/accounts/fixed/{cost_id}/skip")
async def skip_due_days(cost_id: str, payload: SkipIn, request: Request):
    """It wasn't due that time (a free month, a shop that was closed), or with `undo` it was after all."""
    user = await get_current_user(request)
    cost = await _cost(user, cost_id)
    days, skips = await _days(cost), [s for s in cost.get("skips") or [] if s["due"] not in payload.due]
    if not payload.due or any(x not in days for x in payload.due):
        raise HTTPException(status_code=400, detail="Pick which ones were not due")
    if not payload.undo:
        if any(days[x]["state"] == "paid" for x in payload.due):
            raise HTTPException(status_code=409, detail="This one is paid already")
        skips += [{"due": x, "why": (payload.why or "").strip()[:200], "by": user.get("name", ""), "at": now_iso()} for x in sorted(set(payload.due))]
    await db.fixed_costs.update_one({"_id": cost["_id"]}, {"$set": {"skips": skips, "updated_at": now_iso()}})
    await create_audit_log(user["id"], user.get("name", ""), "update", "fixed_cost", cost_id, {"skips": cost.get("skips") or []}, {"skips": skips})
    n = len(set(payload.due))
    return {"message": f"{'It is' if n == 1 else 'They are'} on the list again" if payload.undo else f"{cost['name']} for {days[payload.due[0]]['label']} was not due" if n == 1 else f"{n} are marked as not due"}
