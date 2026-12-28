"""Requests that wait for a manager or an admin. Approving one runs the same code as doing it directly, with the same checks."""

from typing import Any, Dict, Optional

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request

import project_status
from core import check_permission, create_audit_log, db, features, get_current_user, logger
from dates import now_iso
from guard import oid
from models import InventoryItemUpdate
from routes.action_requests import not_your_own
from routes.hard_delete import HardDeletePayload, hard_delete_delivery, hard_delete_po, hard_delete_sale
from routes.inventory import change_item, remove_item
from routes.project_deletion import soft_delete
from routes.projects import apply_margins

router = APIRouter()


# ================== APPROVALS ==================

PERMISSION = {"deletion": "can_approve_deletion", "margin_change": "can_approve_margin", "quotation_approval": "can_approve_quotation", "inventory_edit": "can_approve_inventory",
              "user_access_change": "can_change_user_access"}
APPROVAL_TYPES = list(PERMISSION)
HARD_DELETE_ENTITY_TYPES = ("sale", "purchase_order", "delivery", "partner")


@router.get("/approvals")
async def list_approvals(request: Request, status: str = None, type: str = None, requested_by: str = None):
    user = await get_current_user(request)
    query = {k: v for k, v in (("status", status), ("type", type), ("requested_by", requested_by)) if v}
    # Staff can only see their own requests
    if user["role"] == "staff":
        query["requested_by"] = user["id"]
    approvals = await db.approvals.find(query).sort("timestamp", -1).to_list(200)
    return [
        {
            "id": str(a["_id"]),
            "type": a["type"],
            "requested_by": a["requested_by"],
            "requested_by_name": a.get("requested_by_name", "Unknown"),
            "role": a.get("role", "staff"),
            "description": a.get("description", ""),
            "entity_type": a.get("entity_type", ""),
            "entity_id": a.get("entity_id", ""),
            "data_payload": a.get("data_payload", {}),
            "status": a["status"],
            "approved_by": a.get("approved_by"),
            "approved_by_name": a.get("approved_by_name"),
            "rejection_reason": a.get("rejection_reason"),
            "timestamp": a["timestamp"],
            "resolved_at": a.get("resolved_at")
        }
        for a in approvals
    ]


async def _json(request: Request) -> Dict[str, Any]:
    try:
        body = await request.json()
    except Exception:
        return {}
    return body if isinstance(body, dict) else {}


@router.post("/approvals")
async def create_approval(request: Request):
    user = await get_current_user(request)
    body = await _json(request)
    kind, payload = body.get("type"), body.get("data_payload") or {}
    if kind not in APPROVAL_TYPES:
        raise HTTPException(status_code=400, detail=f"Invalid type. Must be: {', '.join(APPROVAL_TYPES)}")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="data_payload must be an object")
    if kind == "user_access_change" and payload.get("new_role") not in ("admin", "manager", "staff"):
        raise HTTPException(status_code=400, detail="The new role must be admin, manager or staff")
    if kind != "user_access_change" and not ObjectId.is_valid(str(body.get("entity_id") or "")):
        raise HTTPException(status_code=400, detail="Say which record this is about")
    if await db.approvals.find_one({"type": kind, "entity_id": body.get("entity_id", ""), "requested_by": user["id"], "status": "pending", "data_payload": payload}, {"_id": 1}):
        raise HTTPException(status_code=400, detail="You already asked for this. It is waiting for approval")
    doc = {
        "type": kind,
        "requested_by": user["id"],
        "requested_by_name": user["name"],
        "role": user["role"],
        "description": str(body.get("description") or "")[:1000],
        "entity_type": body.get("entity_type", ""),
        "entity_id": body.get("entity_id", ""),
        "data_payload": payload,
        "status": "pending",
        "timestamp": now_iso()
    }
    result = await db.approvals.insert_one(doc)
    await create_audit_log(user["id"], user["name"], "create", "approval", str(result.inserted_id), None, {"type": kind})
    return {"id": str(result.inserted_id), "message": "Approval request created"}


async def _pending(user: Dict[str, Any], approval_id: str, verb: str) -> Dict[str, Any]:
    approval = await db.approvals.find_one({"_id": oid(approval_id, "Approval")})
    if not approval:
        raise HTTPException(status_code=404, detail="Approval not found")
    if approval["status"] != "pending":
        raise HTTPException(status_code=400, detail="Approval already resolved")
    if not await check_permission(user, PERMISSION.get(approval["type"], "")):
        raise HTTPException(status_code=403, detail=f"You don't have permission to {verb} this type")
    if user["role"] != "admin" and (approval["type"] == "user_access_change" or approval["type"] == "deletion" and approval.get("entity_type") in HARD_DELETE_ENTITY_TYPES):
        raise HTTPException(status_code=403, detail="Changing someone's role is for an admin only" if approval["type"] == "user_access_change"
                            else "Permanent deletion of sales, purchase orders, deliveries and partners can only be approved by an admin")
    return approval


async def _resolve(approval: Dict[str, Any], user: Dict[str, Any], status: str, **extra) -> None:
    r = await db.approvals.update_one({"_id": approval["_id"], "status": "pending"}, {"$set": {"status": status, "approved_by": user["id"], "approved_by_name": user["name"], "resolved_at": now_iso(), **extra}})
    if r.matched_count == 0:
        raise HTTPException(status_code=400, detail="Approval already resolved")


@router.put("/approvals/{approval_id}/approve")
async def approve_request(approval_id: str, request: Request):
    user = await get_current_user(request)
    approval = await _pending(user, approval_id, "approve")
    not_your_own(user, approval)
    await _resolve(approval, user, "approved")          # claimed first: two approvals at once run it once
    try:
        # a failed action must NOT be recorded as approved (Iter 53 root-cause fix)
        executed = await execute_approval_action(approval, user, request)
    except Exception:
        await db.approvals.update_one({"_id": approval["_id"]}, {"$set": {"status": "pending"}, "$unset": {"approved_by": "", "approved_by_name": "", "resolved_at": ""}})
        raise
    await db.approvals.update_one({"_id": approval["_id"]}, {"$set": {"execution_result": executed}})
    await create_audit_log(user["id"], user["name"], "approve", "approval", approval_id, None, {"type": approval["type"], "requested_by": approval.get("requested_by_name")})
    return {"message": "Request approved and executed", "execution_result": executed}


@router.put("/approvals/{approval_id}/reject")
async def reject_request(approval_id: str, request: Request):
    user = await get_current_user(request)
    reason = str((await _json(request)).get("reason") or "")[:500]
    approval = await _pending(user, approval_id, "reject")
    await _resolve(approval, user, "rejected", rejection_reason=reason)
    await create_audit_log(user["id"], user["name"], "reject", "approval", approval_id)
    return {"message": "Request rejected"}


async def execute_approval_action(approval: dict, user: Dict[str, Any], request: Optional[Request] = None) -> str:
    """Carry out what was asked. Raises HTTPException(409) on failure so the approval stays pending instead of being marked
    approved with an 'Error: …' string (Iter 53 fix)."""
    kind, payload, eid = approval["type"], approval.get("data_payload") or {}, str(approval.get("entity_id") or "")
    try:
        if kind == "deletion":
            what = approval.get("entity_type", "")
            reason = approval.get("description") or "Approved deletion request"
            if what == "project" and eid:
                await soft_delete(user, str((await project_status.find(db, eid))["_id"]))
                return "Project deleted"
            if what == "inventory_item" and eid:
                await remove_item(user, eid)
                return "Inventory item deleted"
            if what in ("sale", "purchase_order", "delivery") and eid and request is not None:
                # Iter 53: manager-requested hard deletes run through the SAME admin-only hard-delete handlers
                fn = {"sale": hard_delete_sale, "purchase_order": hard_delete_po, "delivery": hard_delete_delivery}[what]
                res = await fn(eid, HardDeletePayload(reason=reason, gst_warning_acknowledged=bool(payload.get("gst_warning_acknowledged"))), request)
                return res.get("message", f"{what} deleted")
            if what == "partner" and eid and request is not None:
                res = await features.delete_partner(eid, request, {"reason": reason})
                return res.get("message", "Partner deleted")
            raise ValueError(f"Nothing to delete for entity_type '{what}'")
        if kind == "margin_change" and eid and payload.get("item_margins"):
            await apply_margins(user, eid, payload["item_margins"])
            return "Margins updated"
        if kind == "quotation_approval" and eid:
            project = await project_status.find(db, eid)
            if project.get("status") == "draft":
                await project_status.move(db, user, project, "submitted")
                project = await project_status.find(db, eid)
            await project_status.move(db, user, project, "approved")
            return "Quotation approved"
        if kind == "inventory_edit" and eid:
            fields = {k: payload[k] for k in ("name", "unit_price", "margin_pct", "gst_percentage", "hsn_code", "quantity", "category", "reorder_level") if k in payload}
            if fields:
                await change_item(user, eid, InventoryItemUpdate(**fields, quantity_reason=f"Approved request from {approval.get('requested_by_name')}"))
                return "Inventory item updated"
        if kind == "user_access_change" and payload.get("new_role") in ("admin", "manager", "staff") and ObjectId.is_valid(str(payload.get("user_id") or "")):
            r = await db.users.update_one({"_id": ObjectId(str(payload["user_id"]))}, {"$set": {"role": payload["new_role"]}})
            if r.matched_count:
                return f"User role changed to {payload['new_role']}"
        raise ValueError("No action matched this approval. Check type/entity_type/data_payload")
    except HTTPException as e:
        logger.error(f"Approval execution refused: {e.detail}")
        raise HTTPException(status_code=409, detail=f"Could not execute the approved action: {e.detail}")
    except Exception as e:
        logger.error(f"Approval execution error: {e}")
        raise HTTPException(status_code=409, detail=f"Could not execute the approved action: {e}")
