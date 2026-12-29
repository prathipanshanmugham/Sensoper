"""Project updates (the older daily updates)."""

from datetime import datetime, timezone

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request

from core import db, get_current_user
from models import DailyUpdateCreate, DailyUpdateUpdate

router = APIRouter()


# ================== DAILY UPDATES ==================

@router.post("/daily-updates")
async def create_daily_update(update: DailyUpdateCreate, request: Request):
    user = await get_current_user(request)
    doc = {
        "project_id": update.project_id,
        "update_type": update.update_type,
        "data": update.data,
        "created_by": user["id"],
        "created_by_name": user["name"],
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    result = await db.daily_updates.insert_one(doc)
    return {"id": str(result.inserted_id), "message": "Update created"}


@router.get("/daily-updates")
async def list_daily_updates(request: Request, project_id: str = None, update_type: str = None, date_from: str = None, date_to: str = None):
    user = await get_current_user(request)
    query = {}
    if user["role"] not in ("admin", "manager"):
        query["created_by"] = user["id"]
    if project_id:
        query["project_id"] = project_id
    if update_type:
        query["update_type"] = update_type
    if date_from:
        query.setdefault("created_at", {})["$gte"] = date_from
    if date_to:
        query.setdefault("created_at", {})["$lte"] = date_to + "T23:59:59"
    updates = await db.daily_updates.find(query).sort("created_at", -1).to_list(500)
    for u in updates:
        u["id"] = str(u.pop("_id"))
    return updates


@router.get("/daily-updates/project/{project_id}")
async def get_project_updates(project_id: str, request: Request):
    await get_current_user(request)
    updates = await db.daily_updates.find({"project_id": project_id}).sort("created_at", -1).to_list(200)
    for u in updates:
        u["id"] = str(u.pop("_id"))
    return updates


@router.put("/daily-updates/{update_id}")
async def update_daily_update(update_id: str, body: DailyUpdateUpdate, request: Request):
    user = await get_current_user(request)
    doc = await db.daily_updates.find_one({"_id": ObjectId(update_id)}) if ObjectId.is_valid(update_id) else None
    if not doc:
        raise HTTPException(status_code=404, detail="Update not found")
    if user["role"] not in ("admin", "manager") and doc.get("created_by") != user["id"]:
        raise HTTPException(status_code=403, detail="You can only change your own entries")
    update_data = {"updated_at": datetime.now(timezone.utc).isoformat()}
    if body.data is not None:
        update_data["data"] = body.data
    if body.update_type is not None:
        update_data["update_type"] = body.update_type
    await db.daily_updates.update_one({"_id": ObjectId(update_id)}, {"$set": update_data})
    return {"message": "Update modified"}


@router.delete("/daily-updates/{update_id}")
async def delete_daily_update(update_id: str, request: Request):
    user = await get_current_user(request)
    doc = await db.daily_updates.find_one({"_id": ObjectId(update_id)}) if ObjectId.is_valid(update_id) else None
    if not doc:
        raise HTTPException(status_code=404, detail="Update not found")
    if user["role"] not in ("admin", "manager") and doc.get("created_by") != user["id"]:
        raise HTTPException(status_code=403, detail="You can only delete your own entries")
    await db.daily_updates.delete_one({"_id": doc["_id"]})
    return {"message": "Update deleted"}
