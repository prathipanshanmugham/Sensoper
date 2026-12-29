"""The steps of the New project form: the fixed ones (Customer, Location, …) and a company's own, each with its own questions.

A step and a question keep the key they were made with: answers on projects are stored under it. Renaming a step used to give it a
new key, and every answer collected under the old name disappeared from the form."""
import re
from datetime import datetime, timezone
from typing import Any, Dict, List

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request

from core import create_audit_log, db, get_current_user, require_permission
from models import FormTabCreate, FormTabUpdate

router = APIRouter()

FIRST = ["customer", "location", "site_electrical", "materials"]          # the form's own steps, always in this order, with the photos last
LAST = "site_docs"
TYPES = {"text", "number", "textarea", "select", "checkbox", "date"}
ROLES = ("admin", "manager", "staff")
TAKEN = {"proposed_solution"}                                             # other things a project keeps beside the answers


def key_of(text: str) -> str:
    key = re.sub(r"[^\w]+", "_", (text or "").strip().lower()).strip("_")[:60]
    return key


def in_order(tabs: List[Dict[str, Any]], asked: List[str] = ()) -> List[Dict[str, Any]]:
    """The fixed steps first, the company's own in the order asked for, the photos last. Pure."""
    place = {i: n for n, i in enumerate(asked)}
    fixed = [t for s in FIRST for t in tabs if t.get("slug") == s]
    own = sorted((t for t in tabs if t.get("slug") not in FIRST and t.get("slug") != LAST), key=lambda t: (place.get(str(t.get("_id")), 10**6), t.get("order") or 999))
    return fixed + own + [t for t in tabs if t.get("slug") == LAST]


async def put_in_order(asked: List[str] = ()) -> None:
    for n, t in enumerate(in_order(await db.form_tabs.find({}).to_list(200), asked), 1):
        if t.get("order") != n:
            await db.form_tabs.update_one({"_id": t["_id"]}, {"$set": {"order": n}})


def clean_fields(fields: List[Dict[str, Any]], before: List[Dict[str, Any]] = ()) -> List[Dict[str, Any]]:
    """Checks the questions. A question that was there before keeps its key, whatever its label says now."""
    known, out, seen = {f.get("name") for f in before}, [], set()
    for f in fields:
        label = (f.get("label") or "").strip()[:120]
        if not label:
            raise HTTPException(status_code=400, detail="Every question needs a name")
        if f.get("type") not in TYPES:
            raise HTTPException(status_code=400, detail=f"“{label}” has an unknown kind of answer")
        options = list(dict.fromkeys(str(o).strip() for o in f.get("options") or [] if str(o).strip()))
        if f["type"] == "select" and len(options) < 2:
            raise HTTPException(status_code=400, detail=f"Give “{label}” at least two answers to choose from")
        key = f.get("name") if f.get("name") in known else key_of(f.get("name") or label)
        base, n = key or "question", 2
        key = base
        while key in seen:
            key, n = f"{base}_{n}", n + 1
        seen.add(key)
        out.append({**f, "name": key, "label": label, "placeholder": (f.get("placeholder") or "").strip()[:160], "options": options if f["type"] == "select" else [],
                    "required": bool(f.get("required")) and f["type"] != "checkbox"})          # a box can't be both optional and required to be ticked
    return out


def _roles(roles: List[str]) -> List[str]:
    chosen = [r for r in ROLES if r in roles]
    if not chosen:
        raise HTTPException(status_code=400, detail="Choose who sees this step")
    return chosen


async def _find(tab_id: str) -> Dict[str, Any]:
    tab = await db.form_tabs.find_one({"_id": ObjectId(tab_id)})
    if not tab:
        raise HTTPException(status_code=404, detail="This step isn't there any more")
    return tab


@router.get("/form-tabs")
async def get_form_tabs(request: Request, all: bool = False):
    """The steps this person fills in. `all` gives every step with its questions, to show the answers of older projects."""
    user = await get_current_user(request)
    query = {} if all or user["role"] == "admin" else {"active": {"$ne": False}, "roles_visible": user["role"]}
    out = []
    async for t in db.form_tabs.find(query).sort("order", 1):
        out.append({**{k: v for k, v in t.items() if k != "_id"}, "id": str(t["_id"]), "system": bool(t.get("system"))})
    return out


@router.post("/form-tabs")
async def create_form_tab(tab: FormTabCreate, request: Request):
    user = await require_permission(request, "can_manage_company")
    name, slug = tab.name.strip()[:60], key_of(tab.name)
    if not slug:
        raise HTTPException(status_code=400, detail="Give the step a name")
    if slug in TAKEN or await db.form_tabs.find_one({"slug": slug}):
        raise HTTPException(status_code=400, detail="There is already a step with this name")
    fields = clean_fields([f.model_dump() for f in tab.fields])
    if not fields:
        raise HTTPException(status_code=400, detail="Add at least one question")
    now = datetime.now(timezone.utc).isoformat()
    result = await db.form_tabs.insert_one({"name": name, "slug": slug, "fields": fields, "roles_visible": _roles(tab.roles_visible), "order": 900, "active": True, "created_at": now, "updated_at": now})
    await put_in_order()
    await create_audit_log(user["id"], user["name"], "create", "form_tab", str(result.inserted_id), None, {"name": name})
    return {"id": str(result.inserted_id), "message": "Step added"}


@router.put("/form-tabs/reorder")
async def reorder_form_tabs(request: Request):
    await require_permission(request, "can_manage_company")
    await put_in_order([str(i) for i in (await request.json()).get("order", [])])
    return {"message": "Order saved"}


@router.put("/form-tabs/{tab_id}")
async def update_form_tab(tab_id: str, updates: FormTabUpdate, request: Request):
    user = await require_permission(request, "can_manage_company")
    tab = await _find(tab_id)
    new: Dict[str, Any] = {"updated_at": datetime.now(timezone.utc).isoformat()}
    if updates.name is not None:
        new["name"] = updates.name.strip()[:60]
        if not new["name"]:
            raise HTTPException(status_code=400, detail="Give the step a name")
        if await db.form_tabs.find_one({"name": {"$regex": f"^{re.escape(new['name'])}$", "$options": "i"}, "_id": {"$ne": tab["_id"]}}):
            raise HTTPException(status_code=400, detail="There is already a step with this name")
    if updates.fields is not None:
        new["fields"] = clean_fields([f.model_dump() for f in updates.fields], tab.get("fields") or [])
        if not new["fields"] and not tab.get("system"):
            raise HTTPException(status_code=400, detail="Add at least one question")
    if updates.roles_visible is not None:
        new["roles_visible"] = list(ROLES) if tab.get("system") else _roles(updates.roles_visible)          # everyone who makes a project needs the form's own steps
    if updates.active is not None:
        if updates.active is False and tab.get("system"):
            raise HTTPException(status_code=400, detail="This step is part of the form and can't be switched off. You can add or remove its extra questions.")
        new["active"] = updates.active
    await db.form_tabs.update_one({"_id": tab["_id"]}, {"$set": new})
    await create_audit_log(user["id"], user["name"], "update", "form_tab", tab_id, {"name": tab.get("name")}, {k: v for k, v in new.items() if k in ("name", "active")})
    return {"message": "Step saved"}


@router.delete("/form-tabs/{tab_id}")
async def delete_form_tab(tab_id: str, request: Request):
    user = await require_permission(request, "can_manage_company")
    tab = await _find(tab_id)
    if tab.get("system"):
        raise HTTPException(status_code=400, detail="This step is part of the form and can't be deleted. You can remove its extra questions.")
    n = await db.projects.count_documents({f"custom_fields.{tab['slug']}": {"$exists": True, "$nin": [None, {}]}, "deleted_at": {"$exists": False}})
    if n:
        raise HTTPException(status_code=409, detail=f"{n} project{'s have' if n != 1 else ' has'} answers in this step. Switch it off instead: the answers stay on the projects.")
    await db.form_tabs.delete_one({"_id": tab["_id"]})
    await put_in_order()
    await create_audit_log(user["id"], user["name"], "delete", "form_tab", tab_id, {"name": tab.get("name")})
    return {"message": "Step deleted"}
