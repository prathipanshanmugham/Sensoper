"""Asking customers for the money they owe: the list, what was said, and the reminder to send. The rules are in collect.py."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import collect
import money
from core import check_module_permission, create_audit_log, db, get_current_user
from dates import to_day, today_ist
from guard import not_twice, oid
from locations import location_scope_filter

router = APIRouter()


class SaidIn(BaseModel):
    key: str                                    # the customer, as in the list
    how: str = "call"                           # call | visit | message
    said: str = "promised"                      # collect.SAID
    text: Optional[str] = Field("", max_length=500)
    promise_amount: Optional[float] = None      # promised: how much (everything owed when left out)
    promise_on: Optional[str] = None            # … and by when
    next_on: Optional[str] = None               # otherwise: the day to ask again (worked out when left out)


async def _customer(user: Dict[str, Any], key: str) -> Dict[str, Any]:
    row = await collect.one(db, key, location_scope_filter(user))
    if not row:
        raise HTTPException(status_code=404, detail="This customer owes nothing any more")
    return row


@router.get("/accounts/collect")
async def to_collect(request: Request, location_id: Optional[str] = None):
    """Every customer with an unpaid bill: how old the money is, what they promised, and who to ask today."""
    user = await get_current_user(request)
    got = await collect.customers(db, location_scope_filter(user, location_id))
    return {**got, "bands": [{"key": k, "label": label} for k, label, _, _ in money.AGE_BANDS]}


@router.get("/accounts/collect/customer")
async def one_customer(key: str, request: Request):
    """One customer: the bills, everything that was said, and the reminder to send."""
    user = await get_current_user(request)
    row = await _customer(user, key)
    may = user["role"] == "admin" or await check_module_permission(user, "module_credits", "delete")
    today = today_ist().isoformat()
    for c in row["calls"]:
        c["mine"] = may or (c["by_id"] == user["id"] and c["day"] == today)
    return {**row, "reminder": await collect.reminder(db, row)}


@router.post("/accounts/collect/said")
async def add_said(payload: SaidIn, request: Request):
    """Keeps what a customer said, and with it the day to ask again."""
    user = await get_current_user(request)
    if payload.how not in collect.HOW or payload.said not in collect.SAID:
        raise HTTPException(status_code=400, detail="Pick what the customer said")
    row, today, text = await _customer(user, payload.key), today_ist().isoformat(), (payload.text or "").strip()
    said: Dict[str, Any] = {"how": payload.how, "said": payload.said, "text": text, "promise_on": None, "promise_amount": None, "next_on": None}
    if payload.said == "promised":
        day = to_day(payload.promise_on)
        if not day or day.isoformat() < today:
            raise HTTPException(status_code=400, detail="By when will they pay? Pick today or a later day")
        amount = money.clean_amount(payload.promise_amount if payload.promise_amount is not None else row["owed"], "amount they will pay")
        if amount > row["owed"] + row["running"] + 1:
            raise HTTPException(status_code=400, detail=f"They owe {money.money(row['owed'])}, so a promise can't be for more")
        said.update(promise_on=day.isoformat(), promise_amount=amount)
    else:
        day = to_day(payload.next_on)
        if payload.next_on and (not day or day.isoformat() < today):
            raise HTTPException(status_code=400, detail="The day to ask again can't be in the past")
        if payload.said == "other" and not text:
            raise HTTPException(status_code=400, detail="Write what they said")
        said["next_on"] = day.isoformat() if day else await collect.ask_again(db, payload.said)
    doc = collect.record(row, user, **said)
    async with not_twice(db, f"said:{user['id']}:{row['key']}:{payload.said}:{said['promise_on']}:{said['promise_amount']}:{text}", "This note"):
        r = await db.due_calls.insert_one(doc)
    await create_audit_log(user["id"], user.get("name", ""), "create", "due_call", str(r.inserted_id), None, said)
    message = f"Noted: {money.money(said['promise_amount'])} by {collect.nice(said['promise_on'])}" if said["promise_on"] else f"Noted. Ask again on {collect.nice(said['next_on'])}"
    return {"id": str(r.inserted_id), "message": message, **said}


@router.delete("/accounts/collect/said/{call_id}")
async def remove_said(call_id: str, request: Request):
    """Takes off a note entered by mistake: the person who wrote it, on the same day, or someone who may delete in Accounts."""
    user = await get_current_user(request)
    doc = await db.due_calls.find_one({"_id": oid(call_id, "This note")})
    if not doc:
        raise HTTPException(status_code=404, detail="This note was not found")
    if not (doc.get("by_id") == user["id"] and doc.get("day") == today_ist().isoformat()) and user["role"] != "admin" and not await check_module_permission(user, "module_credits", "delete"):
        raise HTTPException(status_code=403, detail="Only the person who wrote it can take it off, on the same day")
    await db.due_calls.delete_one({"_id": doc["_id"]})
    await create_audit_log(user["id"], user.get("name", ""), "delete", "due_call", call_id, {k: v for k, v in doc.items() if k != "_id"}, None)
    return {"message": "Taken off"}
