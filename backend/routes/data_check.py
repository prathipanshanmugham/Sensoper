"""Data check (admins): older records that make the figures wrong, and one tap to put each right. See data_check.py."""

from typing import Any, Dict

from fastapi import APIRouter, HTTPException, Request

import data_check
from core import create_audit_log, db, require_role
from dates import now_iso

router = APIRouter()


@router.get("/data-check")
async def look(request: Request):
    """Every check with its rows, and how many things are left."""
    await require_role("admin")(request)
    return await data_check.run(db)


@router.get("/data-check/count")
async def count(request: Request):
    await require_role("admin")(request)
    return {"count": (await data_check.run(db))["total"]}


@router.post("/data-check/{key}/fix")
async def fix(key: str, payload: Dict[str, Any], request: Request):
    """{ids: [...], value?}: corrects those rows. What `value` means depends on the check (how it was paid, a cost, a level …)."""
    user = await require_role("admin")(request)
    n = await data_check.fix(db, user, key, payload)
    await create_audit_log(user["id"], user["name"], "data_corrected", "data_check", key, None, {"ids": [str(i) for i in payload.get("ids") or []][:200], "value": payload.get("value"), "corrected": n})
    return {"corrected": n, "message": f"{n} corrected" if n else "Nothing needed changing"}


@router.post("/data-check/{key}/ok")
async def leave(key: str, payload: Dict[str, Any], request: Request):
    """{ids: [...]}: looked at and right as it is — not shown again."""
    user = await require_role("admin")(request)
    c = data_check.BY_KEY.get(key)
    ids = [str(i) for i in payload.get("ids") or []]
    if not c or not ids:
        raise HTTPException(status_code=400, detail="Pick at least one row")
    for i in ids:
        if c.ok:
            await c.ok(db, user, i)
        await db.data_check_ok.update_one({"check": key, "id": i}, {"$set": {"by": user["name"], "at": now_iso()}}, upsert=True)
    return {"message": "Left as it is"}
