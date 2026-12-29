"""Serial numbers of panels, inverters and batteries, and their warranty claims. See serials.py."""

import re
from typing import Any, Dict, List, Optional, Union

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import serials
from core import check_module_permission, create_audit_log, db, get_current_user
from dates import now_iso, today_ist
from guard import oid
from locations import location_allowed, location_scope_filter
from models import BrandReturnCreate
from project_numbers import _f

router = APIRouter()

# whose page a place belongs to, and what someone needs there to enter numbers
MODULE = {"store": ("module_inventory", "create"), "po": ("module_purchase_inbound", "create"), "delivery": ("module_delivery_outbound", "create"), "sale": ("module_direct_sales", "create"), "project": ("module_projects", "edit")}
NAME = {"po": "Purchase order", "delivery": "Delivery", "sale": "Sale", "project": "Project"}


class EnterIn(BaseModel):
    serials: Union[str, List[str]] = Field(..., max_length=60000)
    place: str = "store"                                       # store | po | delivery | sale | project
    ref: Optional[str] = None
    item_id: Optional[str] = None
    name: Optional[str] = Field(None, max_length=200)          # for a piece that isn't one of the stock items
    kind: Optional[str] = None
    dcr: Optional[bool] = None


class ChangeIn(BaseModel):
    serial: Optional[str] = Field(None, max_length=60)
    dcr: Optional[bool] = None
    warranty_years: Optional[float] = Field(None, ge=0, le=40)
    to: Optional[str] = None                                   # store = it came back; gone = lost, broken, scrapped
    note: Optional[str] = Field("", max_length=300)


class ClaimIn(BaseModel):
    problem: str = Field(..., max_length=500)
    supplier_name: Optional[str] = Field("", max_length=120)
    claim_no: Optional[str] = Field("", max_length=60)


class SkipIn(BaseModel):
    place: str
    ref: str
    skip: bool = True


async def _may(user: Dict[str, Any], place: str, action: Optional[str] = None) -> bool:
    module, need = MODULE[place]
    return user["role"] == "admin" or await check_module_permission(user, module, action or need)


async def _user(request: Request, place: str, action: Optional[str] = None) -> Dict[str, Any]:
    user = await get_current_user(request)
    if place not in MODULE:
        raise HTTPException(status_code=400, detail="Say where the pieces are")
    if not await _may(user, place, action):
        raise HTTPException(status_code=403, detail="You can't enter serial numbers here" if not action else "You can't see these serial numbers")
    return user


async def _doc(user: Dict[str, Any], place: str, ref: Optional[str]) -> Optional[Dict[str, Any]]:
    if place == "store":
        return None
    d = await db[serials.PLACES[place][0]].find_one({"_id": oid(ref or "", NAME[place])})
    if not d or not location_allowed(user, d.get("location_id")) or (place == "project" and user["role"] == "staff" and d.get("created_by") != user["id"] and not d.get("location_id")):
        raise HTTPException(status_code=404, detail=f"{NAME[place]} not found")
    return d


async def _one(user: Dict[str, Any], serial_id: str) -> Dict[str, Any]:
    s = await db.serials.find_one({"_id": oid(serial_id, "Serial number")})
    if not s or not location_allowed(user, s.get("location_id")):
        raise HTTPException(status_code=404, detail="That serial number was not found")
    return s


async def _change_right(user: Dict[str, Any], s: Dict[str, Any]) -> None:
    if not await _may(user, {"project": "project", "sale": "sale"}.get(s["at"], "store"), "edit") and not await _may(user, "store", "edit"):
        raise HTTPException(status_code=403, detail="You can't change serial numbers")


@router.get("/serials")
async def list_serials(request: Request, q: Optional[str] = None, at: Optional[str] = None, kind: Optional[str] = None, item_id: Optional[str] = None, dcr: Optional[bool] = None, claim: bool = False, ends_soon: bool = False, limit: int = 200):
    """The pieces, newest first, with how many are where. `q` finds a number, an item, a customer or a bill."""
    user = await _user(request, "store", "view")
    scope = location_scope_filter(user)
    query: Dict[str, Any] = {**scope, **({"at": at} if at in serials.AT_LABEL else {}), **({"kind": kind} if kind in serials.KIND_LABEL else {}), **({"item_id": item_id} if item_id else {}), **({"dcr": dcr} if dcr is not None else {}), **({"claim": {"$ne": None}} if claim else {})}
    words = " ".join((q or "").split())[:80]
    if words:
        k, like = serials.key(words), {"$regex": re.escape(words), "$options": "i"}
        ids = lambda coll, *fields: db[coll].find({"$or": [{f: like} for f in fields]}, {"_id": 1}).limit(200)  # noqa: E731
        projects, sales = [str(d["_id"]) async for d in ids("projects", "customer.name", "customer.phone", "reference_number")], [str(d["_id"]) async for d in ids("sales", "customer.name", "customer.phone", "invoice_number")]
        pos = [str(d["_id"]) async for d in ids("purchase_orders", "po_number", "bill_number", "supplier_name")]
        query["$or"] = [*([{"key": {"$regex": re.escape(k)}}] if len(k) >= 3 else []), {"item_name": like}, {"customer": like}, {"project_id": {"$in": projects}}, {"sale_id": {"$in": sales}}, {"po_id": {"$in": pos}}]
    total = await db.serials.count_documents(query)
    rows = await serials.view(db, await db.serials.find(query, {"history": 0, "claims": 0}).sort("updated_at", -1).to_list(5000 if ends_soon else min(max(limit, 1), 2000)))
    if ends_soon:
        rows = sorted((r for r in rows if r["at"] in ("project", "sale") and r["warranty"]["left_days"] is not None and 0 <= r["warranty"]["left_days"] <= serials.SOON), key=lambda r: r["warranty"]["left_days"])
        total = len(rows)
    return {"rows": rows, "total": total, "counts": await serials.counts(db, scope)}


@router.get("/serials/missing")
async def without_numbers(request: Request):
    """Receipts, deliveries and sales of the last three months whose pieces have no number yet."""
    user = await _user(request, "store", "view")
    rows = [r for r in await serials.missing(db, location_scope_filter(user)) if await _may(user, r["place"], "view")]
    return {"rows": rows, "days": serials.LOOK_BACK}


@router.post("/serials/skip")
async def skip(body: SkipIn, request: Request):
    """No numbers will be entered for this one: it isn't listed any more."""
    user = await _user(request, body.place)
    await _doc(user, body.place, body.ref)
    if body.skip:
        await db.serial_skips.update_one({"place": body.place, "ref": body.ref}, {"$set": {"by": user["name"], "at": now_iso()}}, upsert=True)
    else:
        await db.serial_skips.delete_one({"place": body.place, "ref": body.ref})
    return {"message": "Not listed any more" if body.skip else "Listed again"}


@router.get("/serials/at/{place}/{ref}")
async def at(place: str, ref: str, request: Request):
    """What a purchase, delivery, sale or project should have numbers for, the numbers entered, and the ones in the store that fit."""
    user = await _user(request, place, "view")
    doc = await _doc(user, place, ref)
    rows = await serials.at_place(db, place, ref)
    lines = await serials.lines(db, place, doc)
    for ln in lines:
        its = [s for s in rows if serials._is(ln, s)]
        ln["have"] = len(its)
    extra = [s for s in rows if not any(serials._is(ln, s) for ln in lines)]
    by = {}
    for s in extra:          # a piece that isn't on the list: another make was fitted
        row = by.setdefault(s.get("item_id") or s.get("item_name"), {"key": s.get("item_id") or s.get("item_name"), "item_id": s.get("item_id"), "name": s.get("item_name"), "kind": s.get("kind"), "dcr": s.get("dcr"), "qty": 0, "have": 0, "extra": True})
        row["have"] += 1
    ids = [ln["item_id"] for ln in lines if ln["item_id"]]
    store = {}
    if place != "po" and ids:
        async for s in db.serials.find({"item_id": {"$in": ids}, "at": "store", "claim": None}, {"serial": 1, "item_id": 1, "in_on": 1}).sort([("in_on", 1), ("serial", 1)]).limit(2000):
            store.setdefault(s["item_id"], []).append(s["serial"])
    project = doc if place == "project" else None
    return {"lines": [*lines, *by.values()], "rows": await serials.view(db, rows), "store": store, "can_enter": await _may(user, place), "needs_dcr": serials.wants_dcr(project)}


@router.post("/serials")
async def enter(body: EnterIn, request: Request):
    user = await _user(request, body.place)
    doc = await _doc(user, body.place, body.ref)
    kind = body.kind if body.kind in serials.KIND_LABEL else None
    if doc:
        want = await serials.lines(db, body.place, doc)
        line = next((ln for ln in want if (body.item_id and ln["item_id"] == body.item_id) or (not body.item_id and body.name and ln["name"] == body.name)), None)
        if not line and body.place != "project":
            raise HTTPException(status_code=400, detail="Pick which item these numbers are for")
    else:
        line = None
    if not line:
        item = (await serials._items(db, [body.item_id])).get(body.item_id or "")
        name = (item or {}).get("name") or (body.name or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="Pick which item these numbers are for")
        line = {"item_id": body.item_id if item else None, "name": name, "kind": kind or serials.kind_of(item or {}, name)}
    out = await serials.enter(db, user, body.serials, body.place, doc, line, body.dcr)
    n = out["saved"] + out["moved"]
    if n:
        await create_audit_log(user["id"], user["name"], "serials_entered", "serial", body.ref or "store", None, {"item": line["name"], "new": out["saved"], "moved": out["moved"], "place": body.place})
    return {**out, "message": (f"{n} serial number{'s' if n != 1 else ''} saved" if n else "They were all here already" if out["same"] else "None could be saved")}


@router.get("/serials/{serial_id}")
async def one(serial_id: str, request: Request):
    user = await get_current_user(request)
    s = await _one(user, serial_id)
    if not await _may(user, {"project": "project", "sale": "sale"}.get(s["at"], "store"), "view") and not await _may(user, "store", "view"):
        raise HTTPException(status_code=403, detail="You can't see serial numbers")
    return (await serials.view(db, [s]))[0]


@router.put("/serials/{serial_id}")
async def change(serial_id: str, body: ChangeIn, request: Request):
    """A number typed wrong, DCR or not, the warranty, or where the piece went."""
    user = await get_current_user(request)
    s = await _one(user, serial_id)
    await _change_right(user, s)
    now, upd, notes = now_iso(), {}, []
    given = body.model_fields_set
    if "serial" in given and serials.key(body.serial) != s["key"]:
        new = await serials.free(db, body.serial)
        upd |= {"serial": new, "key": serials.key(new)}
        notes.append(f"Number corrected from {s['serial']}")
    if "dcr" in given and s.get("kind") == "panel" and body.dcr != s.get("dcr"):
        upd["dcr"] = body.dcr
        notes.append("Marked as DCR" if body.dcr else "Marked as NDCR" if body.dcr is False else "DCR not known")
    if "warranty_years" in given and _f(body.warranty_years) != _f(s.get("warranty_years")):
        upd["warranty_years"] = body.warranty_years or None
        notes.append(f"Warranty {_f(body.warranty_years):g} years" if body.warranty_years else "Warranty removed")
    if body.to == "store" and s["at"] in ("project", "sale", "gone"):
        upd |= {"at": "store", "project_id": None, "sale_id": None, "delivery_id": None, "customer": None, "out_on": None}
        notes.append("Came back to the store")
    elif body.to == "gone" and s["at"] != "gone":
        if not (body.note or "").strip():
            raise HTTPException(status_code=400, detail="Say what happened to it")
        upd["at"] = "gone"
        notes.append("Lost, broken or scrapped")
    elif body.to:
        raise HTTPException(status_code=400, detail=f"It is {serials.AT_LABEL.get(s['at'], s['at']).lower()}, so that can't be done")
    if not notes and not (body.note or "").strip():
        return {"message": "Nothing changed"}
    what = ". ".join([*notes, *([body.note.strip()] if (body.note or "").strip() else [])])
    await db.serials.update_one({"_id": s["_id"]}, {"$set": {**upd, "updated_at": now}, "$push": {"history": serials._note(user, what, now)}})
    await create_audit_log(user["id"], user["name"], "serial_changed", "serial", serial_id, {k: s.get(k) for k in upd}, upd, what)
    return {"message": notes[0] if notes else "Note saved"}


@router.delete("/serials/{serial_id}")
async def remove(serial_id: str, request: Request):
    """Only for a number entered by mistake."""
    user = await get_current_user(request)
    s = await _one(user, serial_id)
    mine = s.get("created_by") == user.get("name") and str(s.get("created_at"))[:10] >= today_ist().isoformat()
    if not mine and not await _may(user, "store", "delete") and user["role"] not in ("admin", "manager"):
        raise HTTPException(status_code=403, detail="Only a manager can remove a serial number")
    if s.get("claim") or s.get("claims"):
        raise HTTPException(status_code=400, detail="This one has a warranty claim, so it stays")
    await db.serials.delete_one({"_id": s["_id"]})
    await create_audit_log(user["id"], user["name"], "serial_removed", "serial", serial_id, {k: s.get(k) for k in ("serial", "item_name", "at", "project_id", "sale_id")}, None)
    return {"message": f"{s['serial']} removed"}


@router.post("/serials/{serial_id}/claim")
async def claim(serial_id: str, body: ClaimIn, request: Request):
    """It doesn't work: a warranty claim, listed under Brand returns until the brand answers."""
    from routes.returns import add_return
    user = await get_current_user(request)
    s = await _one(user, serial_id)
    await _change_right(user, s)
    if s.get("claim"):
        raise HTTPException(status_code=409, detail="There is a claim open for this one already")
    if s["at"] not in ("store", "project", "sale"):
        raise HTTPException(status_code=400, detail=f"It is {serials.AT_LABEL.get(s['at'], s['at']).lower()}, so no claim can be made")
    if not body.problem.strip():
        raise HTTPException(status_code=400, detail="Say what is wrong with it")
    row = (await serials.view(db, [s]))[0]
    ret = await add_return(user, BrandReturnCreate(project_id=s.get("project_id") or "", supplier_name=(body.supplier_name or row["supplier"] or "").strip(), item_name=s.get("item_name") or "Item", quantity=1, inventory_item_id=s.get("item_id"), reason="warranty",
                                                   notes=body.problem.strip(), from_stock=s["at"] == "store" and bool(s.get("item_id"))), {"serial_id": serial_id, "serial": s["serial"], "claim_no": (body.claim_no or "").strip()})
    now = now_iso()
    c = {"problem": body.problem.strip(), "claim_no": (body.claim_no or "").strip(), "supplier": (body.supplier_name or row["supplier"] or "").strip(), "on": today_ist().isoformat(), "by": user["name"], "return_id": ret["id"]}
    await db.serials.update_one({"_id": s["_id"]}, {"$set": {"claim": c, "updated_at": now}, "$push": {"history": serials._note(user, f"Warranty claim: {c['problem']}", now)}})
    left = row["warranty"]["left_days"]
    return {"message": "Claim opened. When the brand answers, enter it under Brand returns", "return_id": ret["id"], "out_of_warranty": left is not None and left < 0}
