"""Cancelling or deleting something that needs someone else's yes."""

from typing import Any, Dict, Optional

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request

from core import create_audit_log, db, require_role
from dates import now_iso
from guard import oid
from locations import location_allowed
from routes.deliveries import apply_delivery_cancellation
from routes.returns import _delete_brand_return

router = APIRouter()


def not_your_own(user: Dict[str, Any], doc: Dict[str, Any]) -> None:
    """A request is there to get a second person's yes. Admins can act on anything directly, so for them it makes no difference."""
    if user.get("role") != "admin" and str(doc.get("requested_by") or "") == str(user["id"]):
        raise HTTPException(status_code=403, detail="You asked for this yourself. An admin or another manager has to approve it")


# ── Generic action-request queue (delivery cancel, asset archive, sale cancel — Iter 42/43) ──
async def _apply_action_request(doc: Dict[str, Any], user: Dict[str, Any]):
    rt, rid = doc["resource_type"], doc["resource_id"]
    gone = f"This {rt.replace('_', ' ')} was already changed, so there is nothing left to approve"
    if rt == "delivery":
        if not await apply_delivery_cancellation(rid, user):
            raise HTTPException(status_code=400, detail=gone)
    elif rt == "asset":
        r = await db.assets.update_one({"_id": ObjectId(rid), "active": {"$ne": False}, "status": {"$ne": "issued"}}, {"$set": {"active": False, "removed_at": now_iso(), "removed_by": user.get("name")}})
        if r.matched_count == 0:
            raise HTTPException(status_code=400, detail=gone)
    elif rt == "sale":
        from sales import apply_sale_cancellation
        if not await apply_sale_cancellation(db, rid, user.get("name") or "admin", user):
            raise HTTPException(status_code=400, detail=gone)
    elif rt == "brand_return" and doc.get("action") == "delete":
        await _delete_brand_return(rid, doc.get("requested_by"), doc.get("requested_by_name"), doc.get("reason") or "", approved=True)
    else:
        raise HTTPException(status_code=400, detail=f"Unknown resource type: {rt}")


@router.get("/action-requests")
async def list_action_requests(request: Request, status: Optional[str] = None, resource_type: Optional[str] = None):
    user = await require_role("admin", "manager")(request)
    query: Dict[str, Any] = {}
    if status: query["status"] = status
    if resource_type: query["resource_type"] = resource_type
    docs = await db.action_requests.find(query).sort("requested_at", -1).to_list(200)
    docs = [d for d in docs if location_allowed(user, d.get("location_id"))]
    return [{**{k: v for k, v in d.items() if k != "_id"}, "id": str(d["_id"]), "mine": str(d.get("requested_by") or "") == str(user["id"])} for d in docs]


async def _pending(user: Dict[str, Any], req_id: str) -> Dict[str, Any]:
    doc = await db.action_requests.find_one({"_id": oid(req_id, "Request")})
    if not doc or doc.get("status") != "pending":
        raise HTTPException(status_code=400, detail="This request is no longer pending")
    if not location_allowed(user, doc.get("location_id")):
        raise HTTPException(status_code=403, detail="This request belongs to a location outside your assignment")
    return doc


async def _resolve(doc: Dict[str, Any], user: Dict[str, Any], status: str, **extra) -> None:
    r = await db.action_requests.update_one({"_id": doc["_id"], "status": "pending"}, {"$set": {"status": status, "resolved_by": user["id"], "resolved_by_name": user["name"], "resolved_at": now_iso(), **extra}})
    if r.matched_count == 0:
        raise HTTPException(status_code=400, detail="This request is no longer pending")


@router.post("/action-requests/{req_id}/approve")
async def approve_action_request(req_id: str, request: Request):
    user = await require_role("admin", "manager")(request)
    doc = await _pending(user, req_id)
    not_your_own(user, doc)
    await _resolve(doc, user, "approved")           # claimed first, so two approvals at once apply it once
    try:
        await _apply_action_request(doc, user)
    except Exception:
        await db.action_requests.update_one({"_id": doc["_id"]}, {"$set": {"status": "pending"}, "$unset": {"resolved_by": "", "resolved_by_name": "", "resolved_at": ""}})
        raise
    await create_audit_log(user["id"], user["name"], f"{doc['resource_type']}_{doc['action']}_approved", doc["resource_type"], doc["resource_id"], None, {"requested_by": doc.get("requested_by_name")})
    return {"message": "Request approved and applied"}


@router.post("/action-requests/{req_id}/reject")
async def reject_action_request(req_id: str, request: Request):
    user = await require_role("admin", "manager")(request)
    doc = await _pending(user, req_id)
    try:
        reason = str(((await request.json()) or {}).get("reason") or "")
    except Exception:
        reason = ""
    await _resolve(doc, user, "rejected", rejection_reason=reason[:500])
    return {"message": "Request rejected"}
