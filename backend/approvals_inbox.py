"""Iter 53 — Unified approvals inbox.

Root cause of "approvals not working": the app grew FIVE independent approval flows (generic engine,
project submit→approve, project deletion requests, inbound reversal requests, PO approval) but the
Approvals page only read the generic engine — and nothing in the UI ever wrote to it. Requests
therefore vanished from the approver's view. This module lists every pending item from every source
in one inbox and dispatches approve/reject to the *existing* handler for that source, so each flow
keeps its own business rules while approvers see one queue."""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request

from buying import po_total, waits_for_approval
from dates import to_day
from locations import location_allowed
from money import money
from project_numbers import price_problems, project_kw, project_price

SOURCES = ("approval", "project_submission", "deletion_request", "inbound_action", "purchase_order", "action_request", "leave")
LEAVE = {"leave": "Leave", "sick": "Sick leave", "training": "Training", "field_work": "Work outside", "other": "Time off"}


def _leave(c: Dict[str, Any]) -> tuple:
    """("Leave for Ravi", "2 Jan to 4 Jan, 3 days, a wedding")"""
    a, b = to_day(c.get("start_date")), to_day(c.get("end_date"))
    n = (b - a).days + 1 if a and b else 0
    when = "" if not n else a.strftime("%-d %b") if n == 1 else f"{a.strftime('%-d %b')} to {b.strftime('%-d %b')}"
    return f"{LEAVE.get(c.get('reason'), 'Leave')} for {c.get('absent_name') or 'someone'}", ", ".join(x for x in (when, f"{n} day{'s' if n != 1 else ''}" if n else "", c.get("handover_notes") or "") if x)


def _sid(doc: Dict[str, Any]) -> str:
    return str(doc["_id"])


def _name(r: Dict[str, Any]) -> str:
    snap = r.get("snapshot") or {}
    return r.get("title") or snap.get("invoice_number") or snap.get("item_name") or snap.get("customer_name") or snap.get("name") or ""


RECORD = {"project": "project", "sale": "sale", "purchase_order": "purchase order", "delivery": "delivery", "partner": "subcontractor", "inventory_item": "stock item", "brand_return": "return", "asset": "tool or asset", "user": "login"}
ASKED = {"margin_change": "Change the margins of a quotation", "quotation_approval": "Approve a quotation", "inventory_edit": "Change a stock item", "user_access_change": "Change what someone may do"}
DO = {"cancel": "Cancel", "delete": "Delete", "archive": "Archive", "write_off": "Write off"}
PAGE = {"project": "/dashboard/projects/{}", "sale": "/dashboard/sales?sale={}", "purchase_order": "/dashboard/purchase-inbound?tab=orders&po={}", "delivery": "/dashboard/delivery-outbound?delivery={}", "inventory_item": "/dashboard/inventory?item={}",
        "partner": "/dashboard/partners/{}", "brand_return": "/dashboard/returns", "asset": "/dashboard/assets", "user": "/dashboard/users"}


def _asked(a: Dict[str, Any]) -> str:
    """What a request asks for, in words: "Delete a sale"."""
    if a.get("type") == "deletion":
        return f"Delete a {RECORD.get(a.get('entity_type'), 'record')}"
    return ASKED.get(a.get("type"), str(a.get("type") or "Request").replace("_", " ").capitalize())


def _action(r: Dict[str, Any]) -> str:
    what = f"{DO.get(r.get('action'), str(r.get('action') or '').replace('_', ' ').capitalize())} the {RECORD.get(r.get('resource_type'), str(r.get('resource_type') or 'record').replace('_', ' '))}"
    return f"{what} {_name(r)}".strip()


def _things(items: Any, qty: str = "qty") -> str:
    rows = [f"{float(i.get(qty) or 0):g} {i.get('name') or 'item'}" for i in items or []]
    return ", ".join(rows[:3]) + (f" and {len(rows) - 3} more" if len(rows) > 3 else "")


def _size(p: Dict[str, Any]) -> str:
    kw = project_kw(p)
    return f"{kw:g} kW" if kw else ""


async def pending_items(db, user: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Everything waiting for a yes or no in this login's branch, newest first in each kind. `can_act` says whether this person
    may decide it, and `why_not` tells them why when they can't (their own request, or for an admin only)."""
    items: List[Dict[str, Any]] = []

    def add(source, doc, kind, title, description, entity_type, entity_id, by_name, by_id, at, data=None, roles=("admin", "manager"), location=None):
        if not location_allowed(user, location):
            return
        mine = bool(by_id) and str(by_id) == str(user["id"])
        why = None
        if user["role"] not in roles:
            why = "An admin decides this one"
        elif mine and user["role"] != "admin" and source in ("deletion_request", "inbound_action", "action_request", "approval", "leave"):
            why = "You asked for this, so someone else decides"
        items.append({"source": source, "id": _sid(doc), "kind": kind, "title": title, "description": description, "entity_type": entity_type, "entity_id": entity_id, "requested_by_name": by_name,
                      "requested_at": at, "data": data or {}, "approver_roles": list(roles), "mine": mine, "can_act": why is None, "why_not": why,
                      "link": PAGE[entity_type].format(entity_id) if entity_type in PAGE and entity_id else None})

    async for a in db.approvals.find({"status": "pending"}).sort("timestamp", -1):
        admin_only = a.get("type") in ("deletion", "user_access_change")
        add("approval", a, a.get("type"), _asked(a), a.get("description", ""), a.get("entity_type"), a.get("entity_id"),
            a.get("requested_by_name"), a.get("requested_by"), a.get("timestamp"), a.get("data_payload") or {}, ("admin",) if admin_only else ("admin", "manager"))
    async for p in db.projects.find({"status": "submitted", "deleted_at": {"$exists": False}}).sort("submitted_at", -1):
        price, problems = project_price(p), price_problems(p)
        add("project_submission", p, "project_review", f"Quotation for {(p.get('customer') or {}).get('name', '')}", ", ".join(x for x in [p.get("reference_number") or "", _size(p), money(price) if price else "no price yet",
            p.get("reapproval_reason") or ""] if x), "project", _sid(p), p.get("created_by_name"), p.get("created_by"), p.get("submitted_at"),
            {"total_cost": price, "price": price, "pricing_issues": problems}, location=p.get("location_id"))
    async for d in db.deletion_requests.find({"status": "pending"}).sort("requested_at", -1):
        add("deletion_request", d, "project_deletion", f"Delete the project of {d.get('project_name', '')}", ", ".join(x for x in (d.get("reference_number"), d.get("project_status"), d.get("reason")) if x), "project", d.get("project_id"),
            d.get("requested_by_name"), d.get("requested_by"), d.get("requested_at"), location=d.get("location_id"))
    async for r in db.inbound_action_requests.find({"status": "pending"}).sort("requested_at", -1):
        add("inbound_action", r, "inbound_reversal", f"Take back the receipt of {r.get('po_number') or 'an order'}, {r.get('supplier_name', '')}", f"{_things(r.get('received_items_snapshot'), 'qty_received')} would come out of stock", "purchase_order", r.get("po_id"),
            r.get("requested_by_name"), r.get("requested_by"), r.get("requested_at"), location=r.get("location_id"))
    async for po in db.purchase_orders.find({"status": "pending"}).sort("created_at", -1):
        if waits_for_approval(po):          # a price enquiry in Odoo is decided in Odoo, not here
            total = po_total(po)
            add("purchase_order", po, "po_approval", f"Order from {po.get('supplier_name', '')}", ", ".join(x for x in (po.get("po_number"), money(total), _things(po.get("items"))) if x), "purchase_order", _sid(po),
                po.get("created_by_name"), po.get("created_by"), po.get("created_at"), {"total": total}, location=po.get("location_id"))
    # Iter 58 — generic action requests (brand-return delete, delivery/sale cancel, asset scrap) join the inbox
    async for r in db.action_requests.find({"status": "pending"}).sort("requested_at", -1):
        rt, act = r.get("resource_type", ""), r.get("action", "")
        add("action_request", r, f"{rt}_{act}", _action(r), r.get("reason") or (money((r.get("snapshot") or {})["grand_total"]) if (r.get("snapshot") or {}).get("grand_total") else ""),
            rt, r.get("resource_id"), r.get("requested_by_name"), r.get("requested_by"), r.get("requested_at"), location=r.get("location_id"))
    async for c in db.hr_covers.find({"status": "asked"}).sort("created_at", -1):
        title, text = _leave(c)
        add("leave", c, "leave", title, text, None, None, c.get("absent_name"), c.get("absent_user_id"), c.get("created_at"), location=c.get("location_id"))
    return items


async def pending_count(db, user: Dict[str, Any]) -> int:
    """How many this person can decide now — the number on the menu, the dashboard and the CEO report."""
    return sum(1 for i in await pending_items(db, user) if i["can_act"]) if user.get("role") in ("admin", "manager") else 0


def create_router(db, get_current_user, require_role, handlers: Dict[str, Callable]):
    """handlers: approve_<source> / reject_<source> coroutines taking (entity_id, request)."""
    router = APIRouter()

    @router.get("/approvals/inbox")
    async def inbox(request: Request, source: Optional[str] = None):
        user = await require_role("admin", "manager")(request)
        items = await pending_items(db, user)
        if source and source != "all":
            items = [i for i in items if i["source"] == source]
        counts: Dict[str, int] = {}
        for i in items:
            counts[i["source"]] = counts.get(i["source"], 0) + 1
        return {"items": items, "counts": counts, "total": len(items), "to_decide": sum(1 for i in items if i["can_act"])}

    @router.get("/approvals/inbox/count")
    @router.get("/approvals/pending-count")   # older name — same number as the inbox, so they never disagree
    async def inbox_count(request: Request):
        return {"count": await pending_count(db, await get_current_user(request))}

    @router.get("/approvals/inbox/history")
    async def history(request: Request, limit: int = 100):
        user = await require_role("admin", "manager")(request)
        rows: List[Dict[str, Any]] = []

        def add(source, doc, title, status, by, at, reason, asked, location=None):
            if location_allowed(user, location):
                rows.append({"source": source, "id": _sid(doc), "title": title, "status": status, "resolved_by_name": by, "resolved_at": at, "reason": reason, "requested_by_name": asked, "same_person": bool(by) and by == asked})

        async for a in db.approvals.find({"status": {"$ne": "pending"}}).sort("resolved_at", -1).limit(limit):
            add("approval", a, _asked(a), a.get("status"), a.get("approved_by_name"), a.get("resolved_at"), a.get("rejection_reason"), a.get("requested_by_name"))
        async for d in db.deletion_requests.find({"status": {"$ne": "pending"}}).sort("resolved_at", -1).limit(limit):
            add("deletion_request", d, f"Delete the project of {d.get('project_name', '')}", d.get("status"), d.get("resolved_by_name"), d.get("resolved_at"), d.get("rejection_reason") or d.get("reason"), d.get("requested_by_name"), d.get("location_id"))
        async for r in db.inbound_action_requests.find({"status": {"$ne": "pending"}}).sort("resolved_at", -1).limit(limit):
            add("inbound_action", r, f"Take back the receipt of {r.get('po_number') or 'an order'}, {r.get('supplier_name', '')}", r.get("status"), r.get("resolved_by_name"), r.get("resolved_at"), r.get("rejection_reason"), r.get("requested_by_name"), r.get("location_id"))
        async for p in db.projects.find({"status": {"$in": ["approved", "completed"]}, "approved_at": {"$exists": True}, "deleted_at": {"$exists": False}}).sort("approved_at", -1).limit(limit):
            add("project_submission", p, f"Quotation for {(p.get('customer') or {}).get('name', '')}", "approved", p.get("approved_by_name"), p.get("approved_at"), None, p.get("created_by_name"), p.get("location_id"))
        async for p in db.projects.find({"status": "rejected", "deleted_at": {"$exists": False}}).sort("updated_at", -1).limit(limit):
            add("project_submission", p, f"Quotation for {(p.get('customer') or {}).get('name', '')}", "rejected", p.get("rejected_by_name"), p.get("rejected_at") or p.get("updated_at"), p.get("rejection_reason"), p.get("created_by_name"), p.get("location_id"))
        async for po in db.purchase_orders.find({"source": {"$ne": "odoo"}, "$or": [{"approved_at": {"$exists": True}}, {"rejected_at": {"$exists": True}}]}).sort("created_at", -1).limit(limit):
            no = po.get("status") == "rejected"
            add("purchase_order", po, f"Order from {po.get('supplier_name', '')}, {po.get('po_number') or ''}", "rejected" if no else "approved", po.get("rejected_by_name") if no else po.get("approved_by"),
                po.get("rejected_at") if no else po.get("approved_at"), po.get("rejection_reason") if no else None, po.get("created_by_name"), po.get("location_id"))
        async for r in db.action_requests.find({"status": {"$in": ["approved", "rejected"]}}).sort("resolved_at", -1).limit(limit):
            add("action_request", r, _action(r), r.get("status"), r.get("resolved_by_name"), r.get("resolved_at"),
                r.get("rejection_reason") or r.get("reason"), r.get("requested_by_name"), r.get("location_id"))
        async for c in db.hr_covers.find({"decided_at": {"$exists": True}}).sort("decided_at", -1).limit(limit):
            title, text = _leave(c)
            add("leave", c, title, "rejected" if c.get("status") == "refused" else "approved", c.get("decided_by"), c.get("decided_at"), c.get("refused_why") or text, c.get("absent_name"), c.get("location_id"))
        rows.sort(key=lambda r: r.get("resolved_at") or "", reverse=True)
        return rows[:limit]

    @router.post("/approvals/inbox/{source}/{item_id}/approve")
    async def approve_item(source: str, item_id: str, request: Request):
        if source not in SOURCES:
            raise HTTPException(status_code=400, detail=f"Unknown approval source '{source}'")
        await require_role("admin", "manager")(request)
        if not ObjectId.is_valid(item_id):
            raise HTTPException(status_code=400, detail="Invalid id")
        result = await handlers[f"approve_{source}"](item_id, request)
        return {"source": source, "id": item_id, "status": "approved", "result": result}

    @router.post("/approvals/inbox/{source}/{item_id}/reject")
    async def reject_item(source: str, item_id: str, request: Request):
        if source not in SOURCES:
            raise HTTPException(status_code=400, detail=f"Unknown approval source '{source}'")
        await require_role("admin", "manager")(request)
        if not ObjectId.is_valid(item_id):
            raise HTTPException(status_code=400, detail="Invalid id")
        result = await handlers[f"reject_{source}"](item_id, request)
        return {"source": source, "id": item_id, "status": "rejected", "result": result}

    return router
