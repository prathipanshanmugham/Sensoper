"""Settings → Permissions."""

from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request

import access_policy
from core import _PERM_CACHE, create_audit_log, db, get_current_user, get_permissions, require_role

router = APIRouter()


# ================== PERMISSIONS MANAGEMENT ==================

@router.get("/permissions")
async def get_all_permissions(request: Request):
    await require_role("admin")(request)
    return {role: await get_permissions(role) for role in ("admin", "manager", "staff")}


@router.get("/permissions/catalog")
async def permissions_catalog(request: Request):
    """Every page and option, grouped like the menu — the Permissions page is drawn from this."""
    await get_current_user(request)
    return access_policy.catalog()


@router.get("/permissions/me")
async def my_permissions(request: Request):
    """The caller's switches, with each option already off when its page is off (what the screens should follow)."""
    user = await get_current_user(request)
    perms = dict(await get_permissions(user["role"]))
    if user["role"] != "admin":
        for key, opt in access_policy.OPTIONS.items():
            perms[key] = bool(perms.get(key)) and bool((perms.get(opt["page"]) or {}).get("view"))
    return {"role": user["role"], "permissions": perms}


@router.get("/permissions/{role_name}")
async def get_role_permissions(role_name: str, request: Request):
    user = await get_current_user(request)
    if role_name != user["role"] and user["role"] != "admin":
        raise HTTPException(status_code=403, detail="You can only read your own role’s permissions")
    return {"role": role_name, "permissions": await get_permissions(role_name)}


@router.put("/permissions/{role_name}")
async def update_role_permissions(role_name: str, request: Request):
    user = await require_role("admin")(request)
    if role_name not in ("manager", "staff"):
        raise HTTPException(status_code=400, detail="Admins always have every permission. Only Manager and Staff can be changed")
    body = await request.json()
    before = await get_permissions(role_name)
    permissions = access_policy.sanitize(role_name, body.get("permissions") or {}, before)
    await db.role_permissions.update_one(
        {"role_name": role_name},
        {"$set": {"role_name": role_name, "permissions": permissions, "policy_version": access_policy.POLICY_VERSION,
                  "updated_at": datetime.now(timezone.utc).isoformat(), "updated_by": user["name"]}},
        upsert=True
    )
    _PERM_CACHE.clear()
    changed = sorted(k for k in permissions if permissions.get(k) != before.get(k))
    await create_audit_log(user["id"], user["name"], "update", "permissions", role_name, None, None,
                           details=f"{role_name}: changed {', '.join(changed) or 'nothing'}")
    return {"message": f"Permissions for {role_name} updated", "permissions": permissions}
