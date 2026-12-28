"""Audit-log quarterly archive & retention (Iteration 49 §5).

Guarantee: a quarter's live audit_logs may only be purged AFTER a complete archive (XLSX + PDF) of that
quarter is written to object storage, recorded in `log_archives`, and its row count re-verified against
the live table at purge time. Hard-delete snapshot entries travel inside the archive, so the permanent
audit-trail guarantee moves from the live table to the archived file — never lost.
Defaults: archive automatically at quarter end, keep current + previous quarter live, purge is MANUAL.
"""
from __future__ import annotations
import io
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

log = logging.getLogger("log_archive")
DELETION_ACTIONS = ("hard_delete", "hard-delete", "force_delete", "delete")


def quarter_label(dt: datetime) -> str:
    return f"{dt.year}-Q{(dt.month - 1) // 3 + 1}"


def quarter_bounds(label: str):
    year, q = label.split("-Q")
    year, q = int(year), int(q)
    start = datetime(year, 3 * (q - 1) + 1, 1, tzinfo=timezone.utc)
    end = datetime(year + (q == 4), 1 if q == 4 else 3 * q + 1, 1, tzinfo=timezone.utc)
    return start.isoformat(), end.isoformat()


def quarter_index(label: str) -> int:
    y, q = label.split("-Q")
    return int(y) * 4 + int(q) - 1


def is_purgeable(label: str, keep_quarters_live: int, now: Optional[datetime] = None) -> bool:
    """A quarter may be purged only if it is older than the `keep_quarters_live` most recent quarters."""
    current = quarter_index(quarter_label(now or datetime.now(timezone.utc)))
    return quarter_index(label) <= current - max(int(keep_quarters_live), 1)


def previous_quarter(now: Optional[datetime] = None) -> str:
    idx = quarter_index(quarter_label(now or datetime.now(timezone.utc))) - 1
    return f"{idx // 4}-Q{idx % 4 + 1}"


def _cell(v: Any) -> str:
    """Text for one cell; Excel refuses more than 32,767 characters and control characters."""
    text = "" if v is None else v if isinstance(v, str) else json.dumps(v, default=str)
    return "".join(c for c in text if c >= " " or c in "\n\t")[:32000]


def _rows_to_xlsx(rows) -> bytes:
    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active; ws.title = "audit_logs"
    # before and after go in too: they are what a deleted record leaves behind once the live log is cleared
    cols = ["timestamp", "user_name", "action_type", "entity_type", "entity_id", "details", "old_data", "new_data"]
    ws.append(cols)
    for r in rows:
        ws.append([_cell(r.get(c)) for c in cols])
    buf = io.BytesIO(); wb.save(buf); return buf.getvalue()


def _rows_to_pdf(rows, label: str) -> bytes:
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib import colors
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib.styles import getSampleStyleSheet
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=24, rightMargin=24, topMargin=24, bottomMargin=24)
    st = getSampleStyleSheet()
    data = [["Timestamp", "User", "Action", "Entity", "Entity ID", "Details"]]
    for r in rows:
        det = json.dumps(r.get("details"), default=str)
        data.append([str(r.get("timestamp", ""))[:19], str(r.get("user_name", ""))[:22], str(r.get("action_type", ""))[:22], str(r.get("entity_type", ""))[:18], str(r.get("entity_id", ""))[:26], det[:120]])
    t = Table(data, repeatRows=1, colWidths=[95, 90, 90, 70, 120, 300])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                           ("FONTSIZE", (0, 0), (-1, -1), 6.5), ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
                           ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")])]))
    doc.build([Paragraph(f"Activity log, {label} ({len(rows)} entries)", st["Title"]), Spacer(1, 8), t])
    return buf.getvalue()


class RetentionConfig(BaseModel):
    keep_quarters_live: int = 2
    auto_archive: bool = True
    auto_purge: bool = False


def create_router(db, get_current_user, require_role, create_audit_log, put_object, get_object, app_name: str):
    router = APIRouter()

    async def get_config() -> Dict[str, Any]:
        doc = await db.log_retention_config.find_one({"_id": "singleton"}) or {}
        return {**RetentionConfig().model_dump(), **{k: v for k, v in doc.items() if k != "_id"}}

    async def quarter_live_rows(label: str):
        start, end = quarter_bounds(label)
        return await db.audit_logs.find({"timestamp": {"$gte": start, "$lt": end}}).sort("timestamp", 1).to_list(500000)

    async def run_archive(label: str, user: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        rows = await quarter_live_rows(label)
        deletion_n = sum(1 for r in rows if any(a in str(r.get("action_type", "")).lower() for a in DELETION_ACTIONS))
        now = datetime.now(timezone.utc).isoformat()
        doc = {"quarter": label, "row_count": len(rows), "deletion_snapshot_count": deletion_n, "created_at": now,
               "created_by": (user or {}).get("name", "automatic"), "status": "failed", "purged_at": None, "error": None}
        try:
            xlsx = _rows_to_xlsx(rows); pdf = _rows_to_pdf(rows, label)
            base = f"{app_name}/log-archives/{label}/audit_logs_{label}_{now[:10]}"
            doc["xlsx_path"] = put_object(f"{base}.xlsx", xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")["path"]
            doc["pdf_path"] = put_object(f"{base}.pdf", pdf, "application/pdf")["path"]
            # verify the archive is readable before declaring success
            if len(get_object(doc["xlsx_path"])[0]) == 0:
                raise RuntimeError("archive verification failed: empty object")
            doc["status"] = "archived"
        except Exception as e:  # noqa: BLE001
            doc["error"] = str(e)
            log.error("Archive %s failed: %s", label, e)
        if doc["status"] == "archived":
            # archived again before it was cleared: the newer copy holds everything the first one did, and what came after
            await db.log_archives.update_one({"quarter": label, "status": "archived"}, {"$set": doc}, upsert=True)
            await db.log_archives.delete_many({"quarter": label, "status": "failed"})   # a success clears earlier failed attempts
        else:
            # Iter 53: ONE failed row per quarter (the daily scheduler used to insert a fresh red row on every retry)
            prev = await db.log_archives.find_one({"quarter": label, "status": "failed"})
            doc["attempts"] = int((prev or {}).get("attempts", 0)) + 1
            doc["first_failed_at"] = (prev or {}).get("first_failed_at") or now
            await db.log_archives.update_one({"quarter": label, "status": "failed"}, {"$set": doc}, upsert=True)
        saved = await db.log_archives.find_one({"quarter": label, "status": "archived"}) or await db.log_archives.find_one({"quarter": label, "status": "failed"}) or doc
        return _clean(saved)

    def _clean(d):
        d = dict(d); d["id"] = str(d.pop("_id", "")); return d

    @router.get("/audit-logs/archive-config")
    async def read_config(request: Request):
        await require_role("admin")(request)
        return await get_config()

    @router.put("/audit-logs/archive-config")
    async def write_config(payload: RetentionConfig, request: Request):
        user = await require_role("admin")(request)
        if payload.keep_quarters_live < 1:
            raise HTTPException(status_code=400, detail="The current quarter always stays in the log")
        await db.log_retention_config.update_one({"_id": "singleton"}, {"$set": payload.model_dump()}, upsert=True)
        await create_audit_log(user["id"], user["name"], "update", "log_retention_config", "singleton", None, payload.model_dump())
        return await get_config()

    @router.get("/audit-logs/archives")
    async def list_archives(request: Request):
        await require_role("admin", "manager")(request)
        docs = await db.log_archives.find({}).sort("created_at", -1).to_list(500)
        return [_clean(d) for d in docs]

    @router.post("/audit-logs/archives/run")
    async def archive_now(request: Request, quarter: Optional[str] = None):
        user = await require_role("admin")(request)
        label = quarter or previous_quarter()
        try:
            quarter_bounds(label)
        except Exception:
            raise HTTPException(status_code=400, detail="The quarter must look like 2026-Q1")
        if await db.log_archives.find_one({"quarter": label, "status": "archived", "purged_at": {"$ne": None}}):
            raise HTTPException(status_code=409, detail=f"{label} was put away and cleared already. Its files are in the list.")
        if not await quarter_count(label):
            raise HTTPException(status_code=400, detail=f"There is nothing in the log for {label}")
        result = await run_archive(label, user)
        await create_audit_log(user["id"], user["name"], "archive", "audit_logs", label, None, {"status": result["status"], "rows": result["row_count"]})
        return result

    async def quarter_count(label: str) -> int:
        start, end = quarter_bounds(label)
        return await db.audit_logs.count_documents({"timestamp": {"$gte": start, "$lt": end}})

    async def clear_quarter(archive: Dict[str, Any], by: str) -> int:
        """Takes a quarter off the live log, only while its archive holds every line of it."""
        start, end = quarter_bounds(archive["quarter"])
        res = await db.audit_logs.delete_many({"timestamp": {"$gte": start, "$lt": end}})
        await db.log_archives.update_one({"_id": archive["_id"]}, {"$set": {"purged_at": datetime.now(timezone.utc).isoformat(), "purged_rows": res.deleted_count, "purged_by": by}})
        return res.deleted_count

    @router.post("/audit-logs/archives/{quarter}/purge")
    async def purge_quarter(quarter: str, request: Request):
        user = await require_role("admin")(request)
        cfg = await get_config()
        try:
            allowed = is_purgeable(quarter, cfg["keep_quarters_live"])
        except ValueError:
            raise HTTPException(status_code=400, detail="The quarter must look like 2026-Q1")
        if not allowed:
            raise HTTPException(status_code=409, detail=f"{quarter} is still kept in the log: the latest {cfg['keep_quarters_live']} quarters stay")
        archive = await db.log_archives.find_one({"quarter": quarter, "status": "archived"})
        if not archive:
            raise HTTPException(status_code=409, detail=f"{quarter} hasn't been put into a file yet. Do that first.")
        live = await quarter_count(quarter)
        if live != archive["row_count"]:
            raise HTTPException(status_code=409, detail=f"The file of {quarter} holds {archive['row_count']} lines and the log has {live}. Make the file again first.")
        cleared = await clear_quarter(archive, user["name"])
        await create_audit_log(user["id"], user["name"], "purge", "audit_logs", quarter, None, {"purged_rows": cleared, "archive_id": str(archive["_id"])})
        return {"quarter": quarter, "purged_rows": cleared, "archive_id": str(archive["_id"])}

    @router.get("/audit-logs/archives/{archive_id}/download")
    async def download_archive(archive_id: str, request: Request, format: str = "xlsx"):
        await require_role("admin", "manager")(request)
        from bson import ObjectId
        doc = await db.log_archives.find_one({"_id": ObjectId(archive_id)}) if ObjectId.is_valid(archive_id) else None
        if not doc or doc.get("status") != "archived":
            raise HTTPException(status_code=404, detail="Archive not found")
        path = doc["pdf_path"] if format == "pdf" else doc["xlsx_path"]
        data, ct = get_object(path)
        return Response(content=data, media_type=ct, headers={"Content-Disposition": f'attachment; filename="audit_logs_{doc["quarter"]}.{format}"'})

    async def run_due():
        """Once a day: puts the quarter that ended into a file (again, if lines came after the file was made), and clears old quarters
        when an admin asked for that."""
        cfg = await get_config()
        if cfg["auto_archive"]:
            label = previous_quarter()
            made = await db.log_archives.find_one({"quarter": label, "status": "archived"})
            lines = await quarter_count(label)
            if lines and (not made or (not made.get("purged_at") and made["row_count"] != lines)):
                await run_archive(label)
        if cfg["auto_purge"]:
            async for a in db.log_archives.find({"status": "archived", "purged_at": None}):
                if is_purgeable(a["quarter"], cfg["keep_quarters_live"]) and await quarter_count(a["quarter"]) == a["row_count"]:
                    await clear_quarter(a, "automatic")

    router.run_due = run_due

    @router.post("/audit-logs/archives/run-due")
    async def run_due_now(request: Request):
        await require_role("admin")(request)
        await run_due()
        return {"ok": True, "checked_quarter": previous_quarter()}

    return router
