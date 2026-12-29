"""Excess Material Report — reconciles quoted vs issued vs consumed vs returned
per project (Iter 42 Change 4). Returned quantities flow back into inventory
through the same movement trail used by Purchase Inbound / Direct Sales.
"""
from __future__ import annotations
import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

import stock
from guard import oid
from locations import location_allowed
from project_items import key, quoted_items, sent_items


class ReconciliationLine(BaseModel):
    inventory_item_id: Optional[str] = None
    name: str
    sku_code: Optional[str] = None
    category: Optional[str] = None
    qty_quoted: float = 0
    qty_issued: float = 0
    qty_consumed: float = 0
    qty_returned: float = 0
    qty_damaged: float = 0
    qty_at_site: float = 0
    unit_cost: float = 0
    reason: Optional[str] = None
    notes: Optional[str] = None


class ReconciliationSubmit(BaseModel):
    lines: List[ReconciliationLine]
    status: str = "submitted"  # submitted | verified


def create_router(db, get_current_user, require_role, create_audit_log):
    router = APIRouter()

    async def _project(user: Dict[str, Any], project_id: str) -> Dict[str, Any]:
        project = await db.projects.find_one({"_id": oid(project_id, "Project")})
        if not project or not location_allowed(user, project.get("location_id")):
            raise HTTPException(status_code=404, detail="Project not found")
        return project

    async def _build_draft(project: Dict[str, Any], project_id: str) -> List[Dict[str, Any]]:
        """Quoted against sent, with everything that went to the site even when it wasn't in the quotation."""
        sent = await sent_items(db, project_id)
        lines, used = [], set()
        blank = {"qty_consumed": 0, "qty_returned": 0, "qty_damaged": 0, "qty_at_site": 0, "reason": None, "notes": None}
        for item in await quoted_items(db, project):
            k = key(item["inventory_item_id"], item["name"])
            hit = sent.get(k) or sent.get(key(None, item["name"]))
            used.update((k, key(None, item["name"])))
            lines.append({"inventory_item_id": item["inventory_item_id"], "name": item["name"], "sku_code": item["sku_code"], "category": item["category"], "qty_quoted": item["qty"],
                          "qty_issued": hit["qty"] if hit else (0 if sent else item["qty"]), "issued_assumed": not sent, "unit_cost": item["unit_cost"] or 0, **blank})      # no delivery on record at all: taken as quoted
        for k, row in sent.items():
            if k in used:
                continue
            it = await db.inventory_items.find_one({"_id": ObjectId(str(row["item"]))}, {"sku_code": 1, "category": 1, "unit_price": 1}) if row["item"] and ObjectId.is_valid(str(row["item"])) else None
            lines.append({"inventory_item_id": row["item"], "name": row["name"], "sku_code": (it or {}).get("sku_code"), "category": (it or {}).get("category"), "qty_quoted": 0, "qty_issued": row["qty"],
                          "issued_assumed": False, "unit_cost": float((it or {}).get("unit_price") or 0), **blank})
        return lines

    @router.get("/material-reconciliation/{project_id}")
    async def get_reconciliation(project_id: str, request: Request):
        project = await _project(await get_current_user(request), project_id)
        doc = await db.material_reconciliation.find_one({"project_id": project_id})
        if doc:
            doc["id"] = str(doc.pop("_id"))
            return doc
        lines = await _build_draft(project, project_id)
        return {"project_id": project_id, "lines": lines, "status": "pending"}

    @router.put("/material-reconciliation/{project_id}")
    async def submit_reconciliation(project_id: str, payload: ReconciliationSubmit, request: Request):
        user = await get_current_user(request)
        await _project(user, project_id)
        if payload.status not in ("submitted", "verified"):
            raise HTTPException(status_code=400, detail="Status must be submitted or verified")
        if payload.status == "verified" and user.get("role") not in ("admin", "manager"):
            raise HTTPException(status_code=403, detail="Only a manager or admin can verify a material reconciliation")
        for l in payload.lines:
            nums = (l.qty_quoted, l.qty_issued, l.qty_consumed, l.qty_returned, l.qty_damaged, l.qty_at_site, l.unit_cost)
            if any(not math.isfinite(v) or v < 0 for v in nums):
                raise HTTPException(status_code=400, detail=f"{l.name}: quantities and cost can't be negative")
            if l.qty_consumed + l.qty_returned + l.qty_damaged + l.qty_at_site > l.qty_issued + 1e-6:
                raise HTTPException(status_code=400, detail=f"{l.name}: used, returned, damaged and left at site add up to more than the {l.qty_issued:g} sent")
        prev = await db.material_reconciliation.find_one({"project_id": project_id}) or {}
        if prev.get("status") == "verified" and user.get("role") not in ("admin", "manager"):
            raise HTTPException(status_code=403, detail="This reconciliation has been verified. Ask a manager to change it")

        # Saving again must not add the same returned stock twice: only the change since the last save moves stock,
        # and only newly damaged pieces become brand returns
        def _key(x: Dict[str, Any]) -> str:
            return str(x.get("inventory_item_id") or "") + "|" + str(x.get("name") or "")
        prev_ret: Dict[str, float] = {}
        prev_dmg: Dict[str, float] = {}
        for pl in prev.get("lines") or []:
            prev_ret[_key(pl)] = prev_ret.get(_key(pl), 0.0) + float(pl.get("qty_returned") or 0)
            prev_dmg[_key(pl)] = prev_dmg.get(_key(pl), 0.0) + float(pl.get("qty_damaged") or 0)

        now_iso = datetime.now(timezone.utc).isoformat()
        sent = await sent_items(db, project_id)
        lines, moves, not_moved = [], [], []
        for l in payload.lines:
            variance = round(l.qty_issued - (l.qty_consumed + l.qty_returned + l.qty_damaged + l.qty_at_site), 3)      # what nobody can account for
            variance_value = round(variance * l.unit_cost, 2)
            k = _key(l.dict())
            had = next((pl for pl in prev.get("lines") or [] if _key(pl) == k), {})
            # only what a delivery took out of stock can come back into it — otherwise stock would grow from nothing
            out = (sent.get(str(l.inventory_item_id or "")) or {}).get("from_stock", 0.0)
            into_stock = min(l.qty_returned, out)
            before = float(had["qty_into_stock"]) if had.get("qty_into_stock") is not None else min(prev_ret.get(k, 0.0), float(had.get("qty_returned") or 0))
            prev_ret.pop(k, None)
            ret_delta = round(into_stock - before, 3)
            dmg_delta = l.qty_damaged - prev_dmg.pop(k, 0.0)
            lines.append({**l.dict(), "variance": variance, "variance_value": variance_value, "qty_into_stock": into_stock})
            if l.qty_returned > into_stock:
                not_moved.append(l.name)
            if ret_delta and l.inventory_item_id and ObjectId.is_valid(l.inventory_item_id):
                moves.append({"item": l.inventory_item_id, "qty": ret_delta, "kind": "reconciliation_return", "ref_type": "project", "ref_id": project_id,
                              "note": f"Returned to stores from site: {l.name}" if ret_delta > 0 else f"Reconciliation corrected: {l.name}"})
            if dmg_delta > 0:
                # brand_returns is the collection the Returns page lists (this used to go to an unread "returns")
                await db.brand_returns.insert_one({
                    "project_id": project_id, "supplier_name": "", "item_name": l.name,
                    "quantity": dmg_delta, "reason": "damage", "source": "material_reconciliation",
                    "notes": f"Flagged during material reconciliation. {l.notes or ''}".strip(),
                    "status": "pending", "created_by": user["id"], "created_by_name": user["name"], "created_at": now_iso,
                })
        for m in moves:
            await stock.put(db, {m["item"]: m["qty"]})
        await stock.log(db, moves, user)

        doc = {
            "project_id": project_id, "lines": lines, "status": payload.status,
            "reconciled_by": user["id"], "reconciled_by_name": user["name"], "reconciled_at": now_iso,
        }
        if payload.status == "verified":
            doc["verified_by"] = user["id"]; doc["verified_by_name"] = user["name"]; doc["verified_at"] = now_iso
        await db.material_reconciliation.update_one({"project_id": project_id}, {"$set": doc}, upsert=True)
        await create_audit_log(user["id"], user["name"], "material_reconciliation", "project", project_id, None, {"status": payload.status})
        return {"message": "Reconciliation saved", "status": payload.status,
                "note": f"Stock wasn't increased for {', '.join(not_moved[:5])}. No delivery took {'them' if len(not_moved) > 1 else 'it'} out of stock for this project." if not_moved else None}

    @router.get("/material-reconciliation-report")
    async def reconciliation_report(request: Request, category: Optional[str] = None, threshold: float = 0):
        await require_role("admin", "manager")(request)
        docs = await db.material_reconciliation.find({}).to_list(2000)
        item_agg: Dict[str, Dict[str, Any]] = {}
        unreturned_by_project, flagged_projects = [], []
        damaged_total, recoverable_value = 0.0, 0.0

        for d in docs:
            proj = await db.projects.find_one({"_id": ObjectId(d["project_id"])}) if d.get("project_id") else None
            pname = (proj.get("customer", {}) or {}).get("name") if proj else d.get("project_id")
            variance_value_total, at_site_value = 0.0, 0.0
            for l in d.get("lines", []):
                if category and l.get("category") != category:
                    continue
                variance_value_total += l.get("variance_value", 0) or 0
                at_site_value += (l.get("qty_at_site", 0) or 0) * (l.get("unit_cost", 0) or 0)
                damaged_total += l.get("qty_damaged", 0) or 0
                key = l.get("name") or "Unknown"
                agg = item_agg.setdefault(key, {"name": key, "category": l.get("category"), "qty_issued": 0.0, "qty_consumed": 0.0, "variance": 0.0, "projects": 0})
                agg["qty_issued"] += l.get("qty_issued", 0) or 0
                agg["qty_consumed"] += l.get("qty_consumed", 0) or 0
                agg["variance"] += l.get("variance", 0) or 0
                agg["projects"] += 1
            recoverable_value += at_site_value
            if at_site_value > 0:
                unreturned_by_project.append({"project_id": d["project_id"], "project_name": pname, "value_at_site": round(at_site_value, 2)})
            if threshold and abs(variance_value_total) > threshold:
                flagged_projects.append({"project_id": d["project_id"], "project_name": pname, "variance_value": round(variance_value_total, 2)})

        by_item = sorted(item_agg.values(), key=lambda x: abs(x["variance"]), reverse=True)
        for it in by_item:
            it["over_issue_pct"] = round((it["variance"] / it["qty_issued"] * 100), 1) if it["qty_issued"] else 0

        return {
            "total_reconciliations": len(docs),
            "recoverable_value": round(recoverable_value, 2),
            "damaged_total_qty": round(damaged_total, 2),
            "unreturned_by_project": sorted(unreturned_by_project, key=lambda x: x["value_at_site"], reverse=True),
            "by_item": by_item,
            "flagged_projects": flagged_projects,
        }

    @router.get("/material-reconciliation-alerts")
    async def reconciliation_alerts(request: Request, days: int = 7):
        await require_role("admin", "manager")(request)
        from datetime import timedelta
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        completed = await db.projects.find({"status": "completed", "completed_at": {"$lte": cutoff}}).to_list(2000)
        alerts = []
        for p in completed:
            existing = await db.material_reconciliation.find_one({"project_id": str(p["_id"])})
            if not existing or existing.get("status") == "pending":
                alerts.append({
                    "project_id": str(p["_id"]),
                    "project_name": (p.get("customer", {}) or {}).get("name"),
                    "completed_at": p.get("completed_at"),
                })
        return {"count": len(alerts), "projects": alerts}

    return router
