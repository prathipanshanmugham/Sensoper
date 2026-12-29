"""Iter 52 — Internal Teams: named sub-teams (Alpha, Beta…) with rosters, multi-team project assignment
and per-team performance (projects handled / completed / on-time %, revenue)."""
from __future__ import annotations
import re

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from dates import days_between, ist_day
from project_numbers import FIELDS, installed_day, is_won, project_price, won_day


class TeamCreate(BaseModel):
    name: str
    description: str = ""
    lead_user_id: Optional[str] = None
    member_user_ids: List[str] = []
    specialities: List[str] = []
    location_id: Optional[str] = None
    status: str = "active"          # active | inactive


class TeamUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    lead_user_id: Optional[str] = None
    member_user_ids: Optional[List[str]] = None
    specialities: Optional[List[str]] = None
    location_id: Optional[str] = None
    status: Optional[str] = None


class ProjectTeams(BaseModel):
    team_ids: List[str]
    notes: str = ""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _oid(v: str) -> ObjectId:
    try:
        return ObjectId(v)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid id")


def _clean(d: Dict[str, Any]) -> Dict[str, Any]:
    d = {**d}
    d["id"] = str(d.pop("_id"))
    return d


def compute_team_performance(projects: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Pure: projects → handled / completed / on-time % / value / days from the order to a running plant. A quotation that isn't
    won yet is no work for a crew, so only won projects count."""
    work = [p for p in projects if is_won(p)]
    done = [p for p in work if p.get("status") == "completed"]
    dated = [p for p in done if ist_day(p.get("installation_date")) and installed_day(p)]
    days = [days_between(won_day(p), installed_day(p)) for p in done if won_day(p) and installed_day(p)]
    return {
        "projects_handled": len(work), "projects_active": len(work) - len(done), "projects_completed": len(done), "completion_rate_pct": round(len(done) / len(work) * 100, 1) if work else 0,
        "on_time_pct": round(sum(1 for p in dated if installed_day(p) <= ist_day(p["installation_date"])) / len(dated) * 100, 1) if dated else None,
        "avg_days_to_complete": round(sum(max(d, 0) for d in days) / len(days), 1) if days else None,
        "revenue_handled": round(sum(project_price(p) for p in work), 2), "revenue_completed": round(sum(project_price(p) for p in done), 2),
    }


def create_router(db, get_current_user, require_role, create_audit_log):
    router = APIRouter()

    async def _users_by_id(ids: List[str]) -> Dict[str, Dict[str, Any]]:
        valid = [ObjectId(i) for i in ids if ObjectId.is_valid(i)]
        if not valid:
            return {}
        docs = await db.users.find({"_id": {"$in": valid}}, {"name": 1, "email": 1, "role": 1, "active": 1}).to_list(500)
        return {str(u["_id"]): {"id": str(u["_id"]), "name": u.get("name"), "email": u.get("email"), "role": u.get("role"), "left": u.get("active") is False} for u in docs}

    async def _team_out(t: Dict[str, Any], with_perf: bool = False) -> Dict[str, Any]:
        out = _clean(t)
        ids = list(out.get("member_user_ids") or [])
        if out.get("lead_user_id") and out["lead_user_id"] not in ids:
            ids.append(out["lead_user_id"])
        users = await _users_by_id(ids)
        out["members"] = [users[i] for i in out.get("member_user_ids") or [] if i in users]
        out["lead"] = users.get(out.get("lead_user_id") or "")
        out["member_count"] = len(out["members"])
        projects = await db.projects.find({"team_ids": out["id"], "deleted_at": {"$exists": False}}, FIELDS).to_list(None)
        out["performance"] = compute_team_performance(projects)
        return out

    @router.get("/internal-teams")
    async def list_teams(request: Request, status: Optional[str] = None):
        await get_current_user(request)
        q: Dict[str, Any] = {}
        if status and status != "all":
            q["status"] = status
        docs = await db.internal_teams.find(q).sort("name", 1).to_list(500)
        return [await _team_out(t) for t in docs]

    @router.post("/internal-teams")
    async def create_team(payload: TeamCreate, request: Request):
        user = await require_role("admin", "manager")(request)
        name = payload.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="Team name is required")
        if await db.internal_teams.find_one({"name": {"$regex": f"^{re.escape(name)}$", "$options": "i"}}):
            raise HTTPException(status_code=400, detail=f"A team named '{name}' already exists")
        if payload.status not in ("active", "inactive"):
            raise HTTPException(status_code=400, detail="status must be active or inactive")
        doc = {**payload.model_dump(), "name": name, "created_by": user["id"], "created_at": _now(), "updated_at": _now()}
        res = await db.internal_teams.insert_one(doc)
        doc["_id"] = res.inserted_id
        await create_audit_log(user["id"], user["name"], "team_created", "internal_team", str(res.inserted_id), new_data={"name": name})
        return await _team_out(doc)

    @router.get("/internal-teams/performance")
    async def teams_performance(request: Request):
        await require_role("admin", "manager")(request)
        docs = await db.internal_teams.find({}).sort("name", 1).to_list(500)
        rows = []
        for t in docs:
            out = await _team_out(t)
            rows.append({"id": out["id"], "name": out["name"], "status": out.get("status"), "member_count": out["member_count"],
                         "lead": (out.get("lead") or {}).get("name"), **out["performance"]})
        rows.sort(key=lambda r: (r["projects_completed"], r["revenue_completed"]), reverse=True)
        return {"rows": rows, "generated_at": _now()}

    @router.get("/internal-teams/{team_id}")
    async def get_team(team_id: str, request: Request):
        await get_current_user(request)
        t = await db.internal_teams.find_one({"_id": _oid(team_id)})
        if not t:
            raise HTTPException(status_code=404, detail="Team not found")
        out = await _team_out(t)
        projects = await db.projects.find({"team_ids": team_id, "deleted_at": {"$exists": False}}, FIELDS).sort("created_at", -1).to_list(None)
        out["projects"] = [{"id": str(p["_id"]), "reference_number": p.get("reference_number"), "customer_name": (p.get("customer") or {}).get("name"),
                            "status": p.get("status"), "installation_date": p.get("installation_date"),
                            "total_cost": project_price(p), "created_at": p.get("created_at")} for p in projects]
        return out

    @router.put("/internal-teams/{team_id}")
    async def update_team(team_id: str, payload: TeamUpdate, request: Request):
        user = await require_role("admin", "manager")(request)
        oid = _oid(team_id)
        existing = await db.internal_teams.find_one({"_id": oid})
        if not existing:
            raise HTTPException(status_code=404, detail="Team not found")
        # the lead and the branch can be emptied again
        changes = {k: v for k, v in payload.model_dump(exclude_unset=True).items() if v is not None or k in ("lead_user_id", "location_id")}
        if "name" in changes:
            changes["name"] = changes["name"].strip()
            if not changes["name"]:
                raise HTTPException(status_code=400, detail="Team name is required")
            dup = await db.internal_teams.find_one({"_id": {"$ne": oid}, "name": {"$regex": f"^{re.escape(changes['name'])}$", "$options": "i"}})
            if dup:
                raise HTTPException(status_code=400, detail=f"A team named '{changes['name']}' already exists")
        if "status" in changes and changes["status"] not in ("active", "inactive"):
            raise HTTPException(status_code=400, detail="status must be active or inactive")
        changes["updated_at"] = _now()
        await db.internal_teams.update_one({"_id": oid}, {"$set": changes})
        await create_audit_log(user["id"], user["name"], "team_updated", "internal_team", team_id, old_data=_clean(existing), new_data=changes)
        return await _team_out(await db.internal_teams.find_one({"_id": oid}))

    @router.delete("/internal-teams/{team_id}")
    async def delete_team(team_id: str, request: Request):
        user = await require_role("admin")(request)
        oid = _oid(team_id)
        existing = await db.internal_teams.find_one({"_id": oid})
        if not existing:
            raise HTTPException(status_code=404, detail="Team not found")
        live = await db.projects.count_documents({"team_ids": team_id, "status": {"$nin": ["completed", "rejected"]}, "deleted_at": {"$exists": False}})
        if live:
            raise HTTPException(status_code=409, detail=f"This team has {live} open project{'s' if live != 1 else ''}. Give them to another team first, or make this one inactive.")
        await db.internal_teams.delete_one({"_id": oid})
        await db.projects.update_many({"team_ids": team_id}, {"$pull": {"team_ids": team_id}})
        await create_audit_log(user["id"], user["name"], "team_deleted", "internal_team", team_id, old_data=_clean(existing))
        return {"message": "Team deleted"}

    # ── Project ↔ teams (a project can be handled by several teams) ──
    @router.get("/projects/{project_id}/teams")
    async def get_project_teams(project_id: str, request: Request):
        await get_current_user(request)
        p = await db.projects.find_one({"_id": _oid(project_id)}, {"team_ids": 1, "team_notes": 1})
        if not p:
            raise HTTPException(status_code=404, detail="Project not found")
        ids = [ObjectId(i) for i in (p.get("team_ids") or []) if ObjectId.is_valid(i)]
        teams = await db.internal_teams.find({"_id": {"$in": ids}}).to_list(100) if ids else []
        return {"team_ids": p.get("team_ids") or [], "notes": p.get("team_notes", ""),
                "teams": [{"id": str(t["_id"]), "name": t["name"], "status": t.get("status"), "lead_user_id": t.get("lead_user_id"),
                           "member_count": len(t.get("member_user_ids") or [])} for t in teams]}

    @router.put("/projects/{project_id}/teams")
    async def set_project_teams(project_id: str, payload: ProjectTeams, request: Request):
        user = await require_role("admin", "manager")(request)
        oid = _oid(project_id)
        p = await db.projects.find_one({"_id": oid}, {"team_ids": 1})
        if not p:
            raise HTTPException(status_code=404, detail="Project not found")
        wanted = list(dict.fromkeys(payload.team_ids))
        valid = [ObjectId(i) for i in wanted if ObjectId.is_valid(i)]
        found = await db.internal_teams.find({"_id": {"$in": valid}}).to_list(100) if valid else []
        if len(found) != len(wanted):
            raise HTTPException(status_code=400, detail="A team you chose isn't there any more. Reload the page.")
        inactive = [t["name"] for t in found if t.get("status") == "inactive" and str(t["_id"]) not in (p.get("team_ids") or [])]          # one already on it may stay
        if inactive:
            raise HTTPException(status_code=400, detail=f"{', '.join(inactive)} isn't used any more, so it can't take new projects")
        await db.projects.update_one({"_id": oid}, {"$set": {"team_ids": wanted, "team_notes": payload.notes, "teams_updated_at": _now()}})
        await create_audit_log(user["id"], user["name"], "project_teams_set", "project", project_id,
                               old_data={"team_ids": p.get("team_ids") or []}, new_data={"team_ids": wanted})
        return await get_project_teams(project_id, request)

    return router
