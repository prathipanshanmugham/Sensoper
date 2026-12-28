"""Asking for a project to be deleted, and approving or refusing it. The project keeps its status while the question is open."""

from typing import Any, Dict, Optional

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request

import project_status
from core import create_audit_log, db, get_current_user, require_role
from dates import now_iso
from guard import oid
from locations import location_allowed
from models import DeletionRequestCreate
from routes.action_requests import not_your_own

router = APIRouter()


# ================== PROJECT DELETION WORKFLOW ==================

async def _nothing_attached(project_id: str) -> None:
    held = await project_status.holds_records(db, project_id)
    if held:
        raise HTTPException(status_code=400, detail=f"This project has {' and '.join(held)}. Those records must stay right: cancel the invoice and remove or move the payments first.")


@router.post("/projects/{project_id}/request-deletion")
async def request_project_deletion(project_id: str, deletion: DeletionRequestCreate, request: Request):
    """Staff requests deletion, requires manager approval"""
    user = await get_current_user(request)
    project = await project_status.find(db, project_id)
    if user["role"] == "staff" and project["created_by"] != user["id"]:
        raise HTTPException(status_code=403, detail="Access denied")
    if not deletion.reason.strip():
        raise HTTPException(status_code=400, detail="Say why it should be deleted")
    if await db.deletion_requests.find_one({"project_id": project_id, "status": "pending"}):
        raise HTTPException(status_code=400, detail="Deletion request already pending")
    await _nothing_attached(project_id)
    result = await db.deletion_requests.insert_one({
        "project_id": project_id,
        "project_name": (project.get("customer") or {}).get("name") or project.get("reference_number"),
        "reference_number": project.get("reference_number"), "project_status": project.get("status"), "location_id": project.get("location_id"),
        "requested_by": user["id"], "requested_by_name": user["name"], "reason": deletion.reason.strip()[:500],
        "status": "pending", "requested_at": now_iso()
    })
    # only a mark: the order stays in the sales figures until someone says yes
    await db.projects.update_one({"_id": project["_id"]}, {"$set": {"deletion_requested": True, "updated_at": now_iso()}})
    await create_audit_log(user["id"], user["name"], "deletion_request", "project", project_id, None, {"reason": deletion.reason})
    return {"id": str(result.inserted_id), "message": "Deletion request submitted"}


@router.get("/deletion-requests")
async def get_deletion_requests(request: Request, status: Optional[str] = None):
    """Get all deletion requests (Manager/Admin only)"""
    user = await require_role("admin", "manager")(request)
    requests = await db.deletion_requests.find({"status": status} if status else {}).sort("requested_at", -1).to_list(300)
    return [
        {
            "id": str(r["_id"]),
            "project_id": r["project_id"],
            "project_name": r["project_name"],
            "reference_number": r.get("reference_number"),
            "project_status": r.get("project_status"),
            "requested_by": r["requested_by_name"],
            "mine": str(r.get("requested_by") or "") == str(user["id"]),
            "reason": r["reason"],
            "status": r["status"],
            "requested_at": r["requested_at"],
            "resolved_by": r.get("resolved_by_name"),
            "resolved_at": r.get("resolved_at")
        }
        for r in requests if location_allowed(user, r.get("location_id"))
    ]


async def _pending(user: Dict[str, Any], request_id: str) -> Dict[str, Any]:
    doc = await db.deletion_requests.find_one({"_id": oid(request_id, "Deletion request")})
    if not doc or not location_allowed(user, doc.get("location_id")):
        raise HTTPException(status_code=404, detail="Deletion request not found")
    if doc["status"] != "pending":
        raise HTTPException(status_code=400, detail="Request already processed")
    return doc


async def _resolve(doc: Dict[str, Any], user: Dict[str, Any], status: str) -> None:
    r = await db.deletion_requests.update_one({"_id": doc["_id"], "status": "pending"}, {"$set": {"status": status, "resolved_by": user["id"], "resolved_by_name": user["name"], "resolved_at": now_iso()}})
    if r.matched_count == 0:
        raise HTTPException(status_code=400, detail="Request already processed")


async def soft_delete(user: Dict[str, Any], project_id: str) -> None:
    await _nothing_attached(project_id)
    await db.projects.update_one({"_id": ObjectId(project_id)}, {"$set": {"deleted_at": now_iso(), "deleted_by": user["id"], "deleted_by_name": user["name"], "status": "deleted"}, "$unset": {"deletion_requested": ""}})


@router.post("/deletion-requests/{request_id}/approve")
async def approve_deletion(request_id: str, request: Request):
    """Approve deletion request - soft delete the project"""
    user = await require_role("admin", "manager")(request)
    doc = await _pending(user, request_id)
    not_your_own(user, doc)
    await _nothing_attached(doc["project_id"])
    await _resolve(doc, user, "approved")
    await soft_delete(user, doc["project_id"])
    await create_audit_log(user["id"], user["name"], "deletion_approved", "project", doc["project_id"], None, {"requested_by": doc.get("requested_by_name"), "reason": doc.get("reason")})
    return {"message": "Deletion approved, project soft-deleted"}


@router.post("/deletion-requests/{request_id}/reject")
async def reject_deletion(request_id: str, request: Request):
    """The project stays, exactly as it was."""
    user = await require_role("admin", "manager")(request)
    doc = await _pending(user, request_id)
    await _resolve(doc, user, "rejected")
    await db.projects.update_one({"_id": ObjectId(doc["project_id"])}, {"$unset": {"deletion_requested": ""}, "$set": {"updated_at": now_iso()}})
    await create_audit_log(user["id"], user["name"], "deletion_rejected", "project", doc["project_id"])
    return {"message": "Deletion rejected, project restored"}


@router.delete("/projects/{project_id}/force")
async def force_delete_project(project_id: str, request: Request):
    """Admin force delete (hard delete). A copy of the project stays in the activity log."""
    user = await require_role("admin")(request)
    project = await db.projects.find_one({"_id": oid(project_id, "Project")})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    await _nothing_attached(project_id)
    await db.projects.delete_one({"_id": project["_id"]})
    await db.deletion_requests.delete_many({"project_id": project_id})
    await create_audit_log(user["id"], user["name"], "force_delete", "project", project_id, {k: v for k, v in project.items() if k not in ("_id", "site_photos", "inverter_login")})
    return {"message": "Project permanently deleted"}
