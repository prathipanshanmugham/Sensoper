"""The mark a manager gives a person for a month, 1 to 5. One mark a month: a second one replaces the first (both used to be kept)."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from core import create_audit_log, db, require_role
from dates import now_iso, to_day, today_ist
from guard import oid
from locations import location_allowed

router = APIRouter()


class EmployeeScoreCreate(BaseModel):
    user_id: str
    period: str  # YYYY-MM
    score: int = Field(ge=1, le=5)
    notes: Optional[str] = Field(default="", max_length=500)


def _shares_a_branch(user: Dict[str, Any], target: Dict[str, Any]) -> bool:
    locs = target.get("location_ids") or []
    return not locs or any(location_allowed(user, x) for x in locs)


@router.post("/employee-scores")
async def create_employee_score(payload: EmployeeScoreCreate, request: Request):
    user = await require_role("admin", "manager")(request)
    month = payload.period.strip()[:7]
    if to_day(f"{month}-01") is None or month > today_ist().isoformat()[:7]:
        raise HTTPException(status_code=400, detail="Choose this month or an earlier one")
    target = await db.users.find_one({"_id": oid(payload.user_id, "User")})
    if not target or not _shares_a_branch(user, target):
        raise HTTPException(status_code=404, detail="User not found")
    if payload.user_id == user["id"]:
        raise HTTPException(status_code=400, detail="Someone else gives you your mark")
    if target.get("role") == "admin" and user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Only an admin gives an admin a mark")
    key = {"user_id": payload.user_id, "period": month}
    before = await db.employee_scores.find_one(key)
    new = {"user_name": target.get("name", ""), "score": payload.score, "notes": payload.notes, "entered_by": user["id"], "entered_by_name": user["name"], "created_at": now_iso()}
    await db.employee_scores.update_one(key, {"$set": new}, upsert=True)
    doc = await db.employee_scores.find_one(key)
    await create_audit_log(user["id"], user["name"], "update" if before else "create", "employee_score", str(doc["_id"]), {"score": before.get("score")} if before else None, {"user_name": new["user_name"], "score": new["score"], "period": month})
    return {**{k: v for k, v in doc.items() if k != "_id"}, "id": str(doc["_id"])}


@router.get("/employee-scores")
async def list_employee_scores(request: Request, user_id: Optional[str] = None, period: Optional[str] = None):
    await require_role("admin", "manager")(request)
    q: Dict[str, Any] = {**({"user_id": user_id} if user_id else {}), **({"period": period} if period else {})}
    return [{**{k: v for k, v in d.items() if k != "_id"}, "id": str(d["_id"])} for d in await db.employee_scores.find(q).sort([("period", -1), ("created_at", -1)]).to_list(500)]
