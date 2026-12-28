"""Staff logins: who can sign in, as what, and switching a login off or on again."""

import re
from typing import Any, Dict, List, Optional

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request, Response

from core import create_audit_log, daily_report_required, db, get_permissions, hash_password, require_role
from crm import free_leads
from dates import now_iso
from guard import oid
from models import UserCreate

router = APIRouter()
ROLES = ("admin", "manager", "staff")
MIN_PASSWORD = 8
# where a person leaves something behind: with any of these the login is switched off, not deleted
TRACES = (("attendance", "user_id", "attendance"), ("payroll_runs", "lines.user_id", "salary slips"), ("payroll_profiles", "user_id", "a salary"), ("daily_reports", "user_id", "daily reports"),
          ("projects", "created_by", "projects"), ("sales", "created_by", "sales"), ("material_quotes", "created_by", "quotations"), ("purchase_orders", "created_by", "purchase orders"),
          ("assets", "assigned_to", "company tools"), ("hr_covers", "absent_user_id", "leave"), ("hr_exits", "user_id", "an exit"), ("site_diaries", "created_by", "site diaries"), ("payments", "recorded_by", "payments"))


@router.get("/users/directory")
async def users_directory(request: Request):
    """Names, roles and departments of active staff, for pickers. Open to every staff login; no contact details."""
    await require_role(*ROLES)(request)
    rows = await db.users.find({"active": {"$ne": False}, "role": {"$in": list(ROLES)}}, {"name": 1, "role": 1, "department": 1, "designation": 1}).sort("name", 1).to_list(2000)
    return [{"id": str(u["_id"]), "name": u.get("name") or "", "role": u.get("role"), "department": u.get("department"), "designation": u.get("designation"), "active": True} for u in rows]


def _out(u: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": str(u["_id"]), "email": u.get("email"), "name": u.get("name"), "role": u.get("role"), "phone": u.get("phone"), "created_at": u.get("created_at"),
            "location_ids": u.get("location_ids") or [], "default_location_id": u.get("default_location_id"), "daily_report_required": daily_report_required(u),
            "active": u.get("active") is not False, "designation": u.get("designation"), "last_login_at": u.get("last_login_at"), "access_until": u.get("access_until"),
            "left_on": u.get("left_on"), "two_step": bool(u.get("totp_enabled")), "must_reset_password": bool(u.get("must_reset_password"))}


@router.get("/users")
async def get_users(request: Request):
    await require_role("admin")(request)
    rows = [_out(u) for u in await db.users.find({"role": {"$in": list(ROLES)}}, {"password_hash": 0}).to_list(2000)]
    return sorted(rows, key=lambda r: (not r["active"], ROLES.index(r["role"]), (r["name"] or "").lower()))


def _password(v: Any) -> str:
    if len(str(v or "")) < MIN_PASSWORD:
        raise HTTPException(status_code=400, detail=f"The password needs {MIN_PASSWORD} characters or more")
    return hash_password(str(v))


async def _branches(ids: Any, default: Any) -> Dict[str, Any]:
    ids = list(dict.fromkeys(str(x) for x in ids or [] if x))
    known = {str(x["_id"]) async for x in db.locations.find({"_id": {"$in": [ObjectId(i) for i in ids if ObjectId.is_valid(i)]}}, {"_id": 1})}
    if set(ids) - known:
        raise HTTPException(status_code=400, detail="That branch doesn't exist any more. Reload the page.")
    return {"location_ids": ids, "default_location_id": default if default in ids else (ids[0] if ids else None)}


@router.post("/users")
async def create_user(user_data: UserCreate, request: Request):
    me = await require_role("admin")(request)
    email, name = user_data.email.lower().strip(), user_data.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Enter the person's name")
    if await db.users.find_one({"email": email}, {"_id": 1}) or await db.investors.find_one({"email": email}, {"_id": 1}):
        raise HTTPException(status_code=400, detail="Email already registered")
    # the admin knows this password, so the person is asked to choose their own
    doc = {"email": email, "password_hash": _password(user_data.password), "must_reset_password": True, "name": name, "role": user_data.role, "phone": (user_data.phone or "").strip() or None, "created_at": now_iso()}
    if user_data.daily_report_required is not None:
        doc["daily_report_required"] = bool(user_data.daily_report_required)
    if user_data.location_ids:
        doc.update(await _branches(user_data.location_ids, user_data.default_location_id))
    doc["_id"] = (await db.users.insert_one(doc)).inserted_id
    await create_audit_log(me["id"], me["name"], "create", "user", str(doc["_id"]), None, {"email": email, "role": user_data.role})
    return _out(doc)


async def _still_an_admin(user_id: str) -> None:
    if not await db.users.find_one({"role": "admin", "active": {"$ne": False}, "_id": {"$ne": ObjectId(user_id)}}, {"_id": 1}):
        raise HTTPException(status_code=400, detail="This is the only admin. Make someone else an admin first.")


@router.put("/users/{user_id}")
async def update_user(user_id: str, request: Request, response: Response):
    me = await require_role("admin")(request)
    body: Dict[str, Any] = await request.json()
    target = await db.users.find_one({"_id": oid(user_id, "User")}, {"password_hash": 0})
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    new: Dict[str, Any] = {}
    drop: List[str] = []
    if "name" in body:
        new["name"] = str(body["name"] or "").strip()
        if not new["name"]:
            raise HTTPException(status_code=400, detail="Enter the person's name")
    if "email" in body and str(body["email"] or "").strip().lower() != target.get("email"):
        email = str(body["email"] or "").strip().lower()
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
            raise HTTPException(status_code=400, detail="Enter a full email address")
        if await db.users.find_one({"email": email}, {"_id": 1}) or await db.investors.find_one({"email": email}, {"_id": 1}):
            raise HTTPException(status_code=400, detail="Email already registered")
        new["email"] = email
    if "role" in body and body["role"] != target.get("role"):
        if body["role"] not in ROLES:
            raise HTTPException(status_code=400, detail="Role must be admin, manager or staff")
        if target.get("role") == "admin":
            await _still_an_admin(user_id)
        new["role"] = body["role"]
    if "phone" in body:
        new["phone"] = str(body["phone"] or "").strip() or None
    if "daily_report_required" in body:
        new["daily_report_required"] = bool(body["daily_report_required"])
    if body.get("password"):
        new.update(password_hash=_password(body["password"]), password_changed_at=now_iso(), must_reset_password=user_id != me["id"])
    if "location_ids" in body:
        new.update(await _branches(body["location_ids"], body.get("default_location_id") or target.get("default_location_id")))
    elif "default_location_id" in body:
        new.update(await _branches(target.get("location_ids"), body["default_location_id"]))
    if "active" in body and bool(body["active"]) != (target.get("active") is not False):
        if body["active"]:          # someone who left and is back: the end date of the old notice kept the login shut and the pay at nothing
            new.update(active=True, employment_status="active")
            drop = ["left_on", "access_until", "disabled_at"]
        else:
            if user_id == me["id"]:
                raise HTTPException(status_code=400, detail="You can't switch off your own login")
            if target.get("role") == "admin":
                await _still_an_admin(user_id)
            new.update(active=False, disabled_at=now_iso())
    if not new:
        raise HTTPException(status_code=400, detail="No fields to update")
    await db.users.update_one({"_id": target["_id"]}, {"$set": new, **({"$unset": {k: "" for k in drop}} if drop else {}), **({"$inc": {"session_version": 1}} if "password_hash" in new else {})})
    if "password_hash" in new and user_id == me["id"] and not request.headers.get("Authorization"):          # their own: this screen stays signed in
        from routes.auth import _issue_session
        _issue_session(response, await db.users.find_one({"_id": target["_id"]}))
    if new.get("active") is False:
        await free_leads(db, get_permissions, user_id, target.get("name") or "Someone")
    shown = {k: v for k, v in new.items() if k != "password_hash"}
    await create_audit_log(me["id"], me["name"], "update", "user", user_id, {k: target.get(k) for k in shown}, {**shown, **({"password": "changed"} if "password_hash" in new else {})})
    return {**_out(await db.users.find_one({"_id": target["_id"]})), "message": "User updated successfully"}


async def traces(user_id: str) -> List[str]:
    return [what for coll, field, what in TRACES if await db[coll].find_one({field: user_id}, {"_id": 1})]


@router.delete("/users/{user_id}")
async def delete_user(user_id: str, request: Request):
    """Only a login that was never used for anything. For everyone else it is switched off, so their records keep their name."""
    me = await require_role("admin")(request)
    if me["id"] == user_id:
        raise HTTPException(status_code=400, detail="Cannot delete yourself")
    target = await db.users.find_one({"_id": oid(user_id, "User")})
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if target.get("role") == "admin" and target.get("active") is not False:
        await _still_an_admin(user_id)
    left: Optional[List[str]] = await traces(user_id)
    if left:
        raise HTTPException(status_code=400, detail=f"{target.get('name')} has {', '.join(left[:3])} on record. Switch the login off instead; the history stays.")
    await db.users.delete_one({"_id": target["_id"]})
    await create_audit_log(me["id"], me["name"], "delete", "user", user_id, {"name": target.get("name"), "email": target.get("email"), "role": target.get("role")}, None)
    return {"message": "User deleted successfully"}
