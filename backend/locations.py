"""Multi-location access control (Iter 42 Change 8). Scoped deliberately: a
`locations` registry, a location assignment on users, and read-side
filtering on the highest-traffic collections (projects, inventory, purchase
orders — assets & AMC already carry location_id from Change 5/6). Admins
always see everything and can filter by location; everyone else is scoped
to their assigned location(s). Legacy documents without a location_id stay
visible to everyone so existing data is never orphaned by turning this on.
"""
from __future__ import annotations
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from guard import oid

LOCATION_TYPES = ["branch", "warehouse", "business_unit", "head_office"]


# ───────────── which branch a new record belongs to ─────────────
async def home_branch(db, user: Dict[str, Any]) -> Optional[str]:
    """The branch of what this person enters: their own, else the only one they work at, else the head office. (Records without a
    branch are left out of every branch's figures.)"""
    ids = user.get("location_ids") or []
    if user.get("default_location_id"):
        return user["default_location_id"]
    if len(ids) == 1:
        return ids[0]
    head = await db.locations.find_one({"type": "head_office", "active": {"$ne": False}, **({"_id": {"$in": [ObjectId(i) for i in ids if ObjectId.is_valid(str(i))]}} if ids else {})}, {"_id": 1})
    return str(head["_id"]) if head else None


async def all_branches(db) -> List[Dict[str, Any]]:
    """[{id, name, short, district, type}]. When every name begins with the company's ("Sensoper_Salem"), the short one leaves it out."""
    rows = [{"id": str(b["_id"]), "name": str(b.get("name") or "Branch"), "district": str(b.get("district") or "").strip(), "type": b.get("type") or "branch"} async for b in db.locations.find({"active": {"$ne": False}}).sort("name", 1)]
    words = [re.split(r"[\s_\-]+", b["name"].strip()) for b in rows]
    same = len(rows) > 1 and all(len(w) > 1 and w[0].lower() == words[0][0].lower() for w in words)
    return [{**b, "short": " ".join(w[1:] if same else w)} for b, w in zip(rows, words)]


def branch_at(branches: List[Dict[str, Any]], *places: Any) -> Optional[str]:
    """The branch in the same district or town, from the words of an address; the surest place first (district, town, address). None
    when no place names just one branch."""
    for place in places:
        text = str(place or "").lower()
        hits = {b["id"] for b in branches if b["type"] != "warehouse" for w in {b["district"].lower(), b["short"].lower()} if len(w) > 3 and re.search(rf"\b{re.escape(w)}\b", text)}
        if len(hits) == 1:
            return next(iter(hits))
    return None


class OrgLocationCreate(BaseModel):
    name: str
    code: Optional[str] = None
    type: str = "branch"
    address: Optional[str] = None
    district: Optional[str] = None
    state: Optional[str] = None
    latitude: Optional[float] = None      # for distances on the Expansion page
    longitude: Optional[float] = None


def location_scope_filter(user: Dict[str, Any], location_id_param: Optional[str] = None) -> Dict[str, Any]:
    if user.get("role") == "admin":
        return {"location_id": location_id_param} if location_id_param else {}
    scope = user.get("location_ids") or []
    if location_id_param and (not scope or location_id_param in scope):
        return {"location_id": location_id_param}
    if not scope:
        return {}
    return {"$or": [{"location_id": {"$in": scope}}, {"location_id": None}, {"location_id": {"$exists": False}}]}


def location_allowed(user: Dict[str, Any], location_id: Optional[str]) -> bool:
    """One record's location against the user's scope — the same rule as location_scope_filter: admins and users with
    no assigned location see everything, records without a location are shared, everyone else only their own."""
    if user.get("role") == "admin" or not location_id:
        return True
    scope = user.get("location_ids") or []
    return not scope or location_id in scope


def _strip_id(d: Dict[str, Any]) -> Dict[str, Any]:
    oid = d.pop("_id")
    return {**d, "id": str(oid)}


def create_router(db, get_current_user, require_role, create_audit_log):
    router = APIRouter()

    @router.get("/locations")
    async def list_locations(request: Request):
        user = await get_current_user(request)
        docs = await db.locations.find({"active": {"$ne": False}}).sort("name", 1).to_list(500)
        short = {b["id"]: b["short"] for b in await all_branches(db)}
        result = [{**d, "short": short.get(d["id"]) or d.get("name")} for d in map(_strip_id, docs)]
        if user.get("role") != "admin" and user.get("location_ids"):
            result = [l for l in result if l["id"] in user["location_ids"]]
        return result

    async def _clean(payload: Dict[str, Any], me: Optional[str] = None) -> Dict[str, Any]:
        """What was typed for a branch, checked: a name nobody else has, a known kind, a real position on the map."""
        d = {k: (v.strip() if isinstance(v, str) else v) for k, v in payload.items() if k in ("name", "code", "type", "address", "district", "state", "latitude", "longitude", "active")}
        if "name" in d:
            if not d["name"]:
                raise HTTPException(status_code=400, detail="Enter the branch's name")
            same = await db.locations.find_one({"active": {"$ne": False}, "name": {"$regex": f"^{re.escape(d['name'])}$", "$options": "i"}}, {"_id": 1})
            if same and str(same["_id"]) != me:
                raise HTTPException(status_code=400, detail=f"There is already a branch called {d['name']}")
        if d.get("type") and d["type"] not in LOCATION_TYPES:
            raise HTTPException(status_code=400, detail="Unknown kind of branch")
        for k, top in (("latitude", 90), ("longitude", 180)):
            if k in d:
                try:
                    d[k] = None if d[k] in (None, "") else float(d[k])
                except (TypeError, ValueError):
                    d[k] = 999.0
                if d[k] is not None and not -top <= d[k] <= top:
                    raise HTTPException(status_code=400, detail="The position doesn't look right. Copy it from Google Maps, like 11.3410, 77.7172")
        return d

    @router.post("/locations")
    async def create_location(payload: OrgLocationCreate, request: Request):
        user = await require_role("admin")(request)
        doc = await _clean(payload.model_dump())
        now_iso = datetime.now(timezone.utc).isoformat()
        doc.update({"active": True, "created_at": now_iso, "updated_at": now_iso})
        res = await db.locations.insert_one(doc)
        doc.pop("_id", None)
        await create_audit_log(user["id"], user["name"], "location_created", "location", str(res.inserted_id), None, {"name": doc["name"]})
        return {**doc, "id": str(res.inserted_id)}

    @router.put("/locations/{location_id}")
    async def update_location(location_id: str, payload: Dict[str, Any], request: Request):
        user = await require_role("admin")(request)
        upd = await _clean(payload, location_id)
        r = await db.locations.update_one({"_id": oid(location_id, "Branch")}, {"$set": {**upd, "updated_at": datetime.now(timezone.utc).isoformat()}})
        if r.matched_count == 0:
            raise HTTPException(status_code=404, detail="Branch not found")
        await create_audit_log(user["id"], user["name"], "location_updated", "location", location_id, None, upd)
        return {"message": "Branch updated"}

    @router.delete("/locations/{location_id}")
    async def delete_location(location_id: str, request: Request):
        user = await require_role("admin")(request)
        in_use = await db.users.count_documents({"location_ids": location_id, "active": {"$ne": False}})
        if in_use:
            raise HTTPException(status_code=400, detail=f"{in_use} {'person works' if in_use == 1 else 'people work'} at this branch. Move them first.")
        stock = await db.inventory_items.count_documents({"location_id": location_id, "quantity": {"$gt": 0}, "deleted_at": {"$exists": False}})
        if stock:
            raise HTTPException(status_code=400, detail=f"{stock} {'item is' if stock == 1 else 'items are'} in stock at this branch. Move or use them first.")
        r = await db.locations.update_one({"_id": oid(location_id, "Branch"), "active": {"$ne": False}}, {"$set": {"active": False, "removed_at": datetime.now(timezone.utc).isoformat(), "removed_by": user["name"]}})
        if r.matched_count == 0:
            raise HTTPException(status_code=404, detail="Branch not found")
        await create_audit_log(user["id"], user["name"], "location_removed", "location", location_id)
        costs = await db.fixed_costs.count_documents({"location_id": location_id, "ends_on": None})
        return {"message": "Branch removed" + (f". {'A fixed cost of it still goes' if costs == 1 else f'{costs} fixed costs of it still go'} on, like its rent: stop {'it' if costs == 1 else 'them'} under Accounts → Fixed costs" if costs else "")}

    @router.put("/users/{user_id}/locations")
    async def assign_user_locations(user_id: str, payload: Dict[str, Any], request: Request):
        """Where someone works. No branch = they see every branch."""
        admin_user = await require_role("admin")(request)
        ids = list(dict.fromkeys(str(x) for x in payload.get("location_ids") or []))
        known = {str(x["_id"]) async for x in db.locations.find({"active": {"$ne": False}}, {"_id": 1})}
        if set(ids) - known:
            raise HTTPException(status_code=400, detail="One of these branches no longer exists")
        first = payload.get("default_location_id") or None
        if first not in ids:          # the usual branch is one of theirs
            first = ids[0] if len(ids) == 1 else None
        r = await db.users.update_one({"_id": oid(user_id, "User")}, {"$set": {"location_ids": ids, "default_location_id": first}})
        if r.matched_count == 0:
            raise HTTPException(status_code=404, detail="User not found")
        await create_audit_log(admin_user["id"], admin_user["name"], "user_locations_assigned", "user", user_id, None, {"location_ids": ids, "default_location_id": first})
        return {"message": "Saved", "location_ids": ids, "default_location_id": first}

    return router
