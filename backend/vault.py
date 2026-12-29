"""Iter 54 — Credential Vault: the company's OWN logins to external services (Google Workspace, hosting, domains…).

Entirely separate from this app's user accounts. Highest-sensitivity data in the application:
  * password encrypted at rest with Fernet (AES-128-CBC + HMAC-SHA256) under VAULT_MASTER_KEY from the environment —
    the key is never stored in MongoDB. Limitation vs a dedicated vault product: no envelope encryption / key rotation / HSM.
  * admin-only at the API layer; every reveal (view) is appended to the record's access_log AND the global audit log.
  * list/detail responses never include the password; it is only returned by the explicit /reveal action.
"""
from __future__ import annotations
import re
import logging
import os
import pathlib
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from bson import ObjectId
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from guard import client_ip

CATEGORIES = ["email", "hosting", "domain", "financial", "software", "other"]
TWO_FA_METHODS = ["authenticator_app", "sms", "backup_codes", "none"]
DEFAULT_ROTATION_DAYS = 90


logger = logging.getLogger("vault")
_master = {"key": "", "source": None}


def key_file() -> pathlib.Path:
    """Where an auto-generated master key lives when VAULT_MASTER_KEY isn't set: next to the uploads
    (STORAGE_ROOT/.keys/vault_master.key, mode 600) — on the server's disk, never in MongoDB or git."""
    custom = os.environ.get("VAULT_KEY_FILE")
    if custom:
        return pathlib.Path(custom)
    return pathlib.Path(os.environ.get("STORAGE_ROOT", "/root/Sensoper/storage")) / ".keys" / "vault_master.key"


def master_key() -> tuple:
    """(key, source). VAULT_MASTER_KEY from the environment wins. Without it, the key file is used — and created
    once (a fresh Fernet key) the first time it's needed, so Settings can store secrets with no server editing."""
    env = (os.environ.get("VAULT_MASTER_KEY") or "").strip()
    if env:
        return env, "env"
    if _master["key"]:
        return _master["key"], _master["source"]
    path = key_file()
    try:
        if path.exists():
            key = path.read_text().strip()
        else:
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            key = Fernet.generate_key().decode()
            try:
                fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w") as f:
                    f.write(key + "\n")
                logger.warning("VAULT_MASTER_KEY is not set. Generated a new master key at %s. Back this file up: "
                               "without it, secrets saved in Settings and Company logins can't be read.", path)
            except FileExistsError:            # another worker created it first
                key = path.read_text().strip()
    except OSError as e:
        logger.error("Could not read or create the vault key file %s: %s", path, e)
        return "", None
    _master.update(key=key, source="file")
    return key, "file"


def _fernet() -> Fernet:
    key, _ = master_key()
    if not key:
        raise HTTPException(status_code=503, detail="Credential Vault is not configured: add VAULT_MASTER_KEY to the backend environment (.env) and restart. "
                                                    "Generate one with: python3 -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\"")
    try:
        return Fernet(key.encode())
    except (ValueError, TypeError):
        raise HTTPException(status_code=503, detail="VAULT_MASTER_KEY is not a valid Fernet key")


def encrypt_secret(plain: str) -> str:
    return _fernet().encrypt(plain.encode()).decode()


def decrypt_secret(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        raise HTTPException(status_code=500, detail="Stored secret cannot be decrypted with the current VAULT_MASTER_KEY")


class VaultCreate(BaseModel):
    service_name: str
    account_identifier: str
    password: str
    associated_phone: Optional[str] = ""
    two_fa_enabled: bool = False
    two_fa_method: str = "none"
    notes: Optional[str] = ""
    category: str = "other"
    owner: Optional[str] = ""
    url: Optional[str] = ""
    rotation_days: Optional[int] = None   # Iter 56 — per-service interval; None → company default


class VaultUpdate(BaseModel):
    service_name: Optional[str] = None
    account_identifier: Optional[str] = None
    password: Optional[str] = None
    associated_phone: Optional[str] = None
    two_fa_enabled: Optional[bool] = None
    two_fa_method: Optional[str] = None
    notes: Optional[str] = None
    category: Optional[str] = None
    owner: Optional[str] = None
    url: Optional[str] = None
    rotation_days: Optional[int] = None


def web_link(v: Optional[str]) -> str:
    """Only a web address can be opened from the list (a "javascript:" link would have run)."""
    v = (v or "").strip()
    return v if not v or re.match(r"^https?://", v, re.I) else f"https://{v}" if re.match(r"^[\w-]+(\.[\w-]+)+([/?#:].*)?$", v) else ""


class VaultConfigIn(BaseModel):
    rotation_days: int


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def rotation_state(doc: Dict[str, Any], default_days: int, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Pure: per-service interval (or default) vs last_rotated → stale flag, age and days overdue."""
    now = now or datetime.now(timezone.utc)
    days = int(doc.get("rotation_days") or default_days)
    last_rot = doc.get("last_rotated")
    try:
        age = (now - datetime.fromisoformat(last_rot)).days if last_rot else None
    except ValueError:
        age = None
    overdue = (age - days) if age is not None else None
    return {"rotation_days": days, "rotation_source": "service" if doc.get("rotation_days") else "default", "days_since_rotation": age,
            "days_overdue": max(overdue, 0) if overdue is not None else None, "rotation_stale": age is None or overdue > 0}


def _public(doc: Dict[str, Any], rotation_days: int) -> Dict[str, Any]:
    last_rot = doc.get("last_rotated")
    rs = rotation_state(doc, rotation_days)
    stale = rs["rotation_stale"]
    return {
        **rs,
        "id": str(doc["_id"]),
        "service_name": doc.get("service_name"),
        "account_identifier": doc.get("account_identifier"),
        "associated_phone": doc.get("associated_phone", ""),
        "two_fa_enabled": bool(doc.get("two_fa_enabled")),
        "two_fa_method": doc.get("two_fa_method", "none"),
        "notes": doc.get("notes", ""),
        "category": doc.get("category", "other"),
        "owner": doc.get("owner", ""),
        "url": doc.get("url", ""),
        "last_updated": doc.get("last_updated"),
        "last_rotated": last_rot,
        "rotation_stale": stale,
        "view_count": sum(1 for a in doc.get("access_log", []) if a.get("action") == "reveal"),
        "last_viewed": next((a.get("timestamp") for a in reversed(doc.get("access_log", [])) if a.get("action") == "reveal"), None),
    }


def create_router(db, require_role, create_audit_log):
    router = APIRouter()

    async def _rotation_days() -> int:
        doc = await db.vault_config.find_one({"key": "defaults"}) or {}
        return int(doc.get("rotation_days", DEFAULT_ROTATION_DAYS))

    async def _get(vault_id: str) -> Dict[str, Any]:
        if not ObjectId.is_valid(vault_id):
            raise HTTPException(status_code=400, detail="Invalid credential id")
        doc = await db.credential_vault.find_one({"_id": ObjectId(vault_id)})
        if not doc:
            raise HTTPException(status_code=404, detail="Credential not found")
        return doc

    async def _audit(user: Dict[str, Any], action: str, entity_id: str, details: Dict[str, Any] | None):
        await create_audit_log(user["id"], user.get("name", ""), f"vault_{action}", "credential_vault", entity_id, None, details or {}, f"Credential vault {action}")

    async def _log(doc_id: ObjectId, user: Dict[str, Any], action: str, request: Request, details: Dict[str, Any] | None = None):
        entry = {"user_id": user["id"], "user_name": user.get("name"), "action": action, "timestamp": _now(),
                 "ip": client_ip(request)}
        await db.credential_vault.update_one({"_id": doc_id}, {"$push": {"access_log": {"$each": [entry], "$slice": -500}}})
        await _audit(user, action, str(doc_id), details)

    async def sync_rotation_alerts() -> int:
        """Iter 56: overdue rotations become in-app notifications for every admin (one per service per week),
        so they surface in the header bell without anyone visiting this page. Rotating the password resolves them."""
        days = await _rotation_days()
        now = datetime.now(timezone.utc)
        week = now.strftime("%G-W%V")
        admins = [u async for u in db.users.find({"role": "admin", "active": {"$ne": False}}, {"_id": 1})]
        created = 0
        async for doc in db.credential_vault.find({}):
            rs = rotation_state(doc, days, now)
            vid = str(doc["_id"])
            if not rs["rotation_stale"]:
                await db.notifications.update_many({"kind": "vault_rotation", "vault_id": vid, "status": "pending"}, {"$set": {"status": "resolved", "resolved_at": now.isoformat()}})
                continue
            for a in admins:
                uid = str(a["_id"])
                if await db.notifications.find_one({"kind": "vault_rotation", "vault_id": vid, "user_id": uid, "week": week}):
                    continue
                await db.notifications.insert_one({"kind": "vault_rotation", "vault_id": vid, "user_id": uid, "week": week, "channel": "in_app", "audience": "admin",
                                                   "status": "pending", "notify_at": now.isoformat(), "created_at": now.isoformat(), "created_by": "system",
                                                   "link": "/dashboard/vault",
                                                   "title": f"Password rotation overdue: {doc.get('service_name')}",
                                                   "message": (f"{doc.get('account_identifier')}, {rs['days_overdue']} day(s) past its {rs['rotation_days']}-day interval" if rs["days_overdue"] is not None
                                                               else f"{doc.get('account_identifier')}, never rotated (interval {rs['rotation_days']} days)")})
                created += 1
        return created

    router.sync_rotation_alerts = sync_rotation_alerts

    @router.get("/vault")
    async def list_vault(request: Request, category: Optional[str] = None, search: Optional[str] = None):
        await require_role("admin")(request)
        await sync_rotation_alerts()
        q: Dict[str, Any] = {}
        if category and category != "all":
            q["category"] = category
        if search:
            q["$or"] = [{"service_name": {"$regex": re.escape(search), "$options": "i"}}, {"account_identifier": {"$regex": re.escape(search), "$options": "i"}}]
        days = await _rotation_days()
        return [_public(d, days) async for d in db.credential_vault.find(q).sort("service_name", 1)]

    @router.get("/vault/dashboard")
    async def vault_dashboard(request: Request):
        await require_role("admin")(request)
        await sync_rotation_alerts()
        days = await _rotation_days()
        items = [_public(d, days) async for d in db.credential_vault.find({})]
        return {
            "total": len(items),
            "rotation_days": days,
            "two_fa_disabled": [i for i in items if not i["two_fa_enabled"]],
            "rotation_overdue": sorted([i for i in items if i["rotation_stale"]], key=lambda i: -(i["days_overdue"] if i["days_overdue"] is not None else 10**6)),
            "rotation_upcoming": sorted([i for i in items if not i["rotation_stale"] and i["days_since_rotation"] is not None and i["rotation_days"] - i["days_since_rotation"] <= 14],
                                        key=lambda i: i["rotation_days"] - i["days_since_rotation"]),
            "by_category": {c: sum(1 for i in items if i["category"] == c) for c in CATEGORIES},
            "encryption": {"scheme": "Fernet (AES-128-CBC + HMAC-SHA256)",
                           "key_source": {"env": "VAULT_MASTER_KEY env", "file": f"key file {key_file()}"}.get(master_key()[1], "not set"),
                           "configured": bool(master_key()[0]),
                           "limitations": "No envelope encryption, no automatic key rotation, no HSM. Rotate VAULT_MASTER_KEY manually by re-encrypting all records."},
        }

    @router.put("/vault/config")
    async def update_config(payload: VaultConfigIn, request: Request):
        user = await require_role("admin")(request)
        if payload.rotation_days < 1:
            raise HTTPException(status_code=400, detail="rotation_days must be at least 1")
        await db.vault_config.update_one({"key": "defaults"}, {"$set": {"rotation_days": payload.rotation_days, "updated_by": user["id"], "updated_at": _now()}}, upsert=True)
        return {"rotation_days": payload.rotation_days}

    @router.post("/vault")
    async def create_credential(payload: VaultCreate, request: Request):
        user = await require_role("admin")(request)
        if payload.category not in CATEGORIES:
            raise HTTPException(status_code=400, detail=f"category must be one of {CATEGORIES}")
        if payload.two_fa_method not in TWO_FA_METHODS:
            raise HTTPException(status_code=400, detail=f"two_fa_method must be one of {TWO_FA_METHODS}")
        if not payload.service_name.strip() or not payload.account_identifier.strip() or not payload.password:
            raise HTTPException(status_code=400, detail="service_name, account_identifier and password are required")
        if payload.rotation_days is not None and payload.rotation_days < 1:
            raise HTTPException(status_code=400, detail="rotation_days must be at least 1")
        doc = {**payload.dict(), "url": web_link(payload.url)}
        doc["password_encrypted"] = encrypt_secret(doc.pop("password"))
        doc.update({"created_by": user["id"], "created_at": _now(), "last_updated": _now(), "last_rotated": _now(), "access_log": []})
        res = await db.credential_vault.insert_one(doc)
        await _log(res.inserted_id, user, "create", request, {"service_name": payload.service_name})
        return _public(await _get(str(res.inserted_id)), await _rotation_days())

    @router.put("/vault/{vault_id}")
    async def update_credential(vault_id: str, payload: VaultUpdate, request: Request):
        user = await require_role("admin")(request)
        doc = await _get(vault_id)
        changes = {k: v for k, v in payload.dict().items() if v is not None}
        if "category" in changes and changes["category"] not in CATEGORIES:
            raise HTTPException(status_code=400, detail=f"category must be one of {CATEGORIES}")
        if "two_fa_method" in changes and changes["two_fa_method"] not in TWO_FA_METHODS:
            raise HTTPException(status_code=400, detail=f"two_fa_method must be one of {TWO_FA_METHODS}")
        if "url" in changes:
            changes["url"] = web_link(changes["url"])
        unset: Dict[str, str] = {}
        if "rotation_days" in changes:
            if changes["rotation_days"] == 0:      # 0 = "use company default"
                changes.pop("rotation_days"); unset["rotation_days"] = ""
            elif changes["rotation_days"] < 1:
                raise HTTPException(status_code=400, detail="rotation_days must be at least 1")
        rotated = False
        if "password" in changes:
            pw = changes.pop("password")
            if pw:
                changes["password_encrypted"] = encrypt_secret(pw)
                changes["last_rotated"] = _now()
                rotated = True
        changes["last_updated"] = _now()
        await db.credential_vault.update_one({"_id": doc["_id"]}, {"$set": changes, **({"$unset": unset} if unset else {})})
        if rotated:
            await db.notifications.update_many({"kind": "vault_rotation", "vault_id": vault_id, "status": "pending"}, {"$set": {"status": "resolved", "resolved_at": _now()}})
        await _log(doc["_id"], user, "rotate" if rotated else "update", request, {"fields": [k for k in changes if k != "password_encrypted"]})
        return _public(await _get(vault_id), await _rotation_days())

    @router.delete("/vault/{vault_id}")
    async def delete_credential(vault_id: str, request: Request):
        user = await require_role("admin")(request)
        doc = await _get(vault_id)
        await _audit(user, "delete", vault_id, {"service_name": doc.get("service_name"), "account_identifier": doc.get("account_identifier")})
        await db.credential_vault.delete_one({"_id": doc["_id"]})
        await db.notifications.update_many({"kind": "vault_rotation", "vault_id": vault_id, "status": "pending"}, {"$set": {"status": "resolved", "resolved_at": _now()}})
        return {"message": "Credential deleted"}

    @router.post("/vault/{vault_id}/reveal")
    async def reveal_credential(vault_id: str, request: Request):
        user = await require_role("admin")(request)
        doc = await _get(vault_id)
        plain = decrypt_secret(doc["password_encrypted"])
        await _log(doc["_id"], user, "reveal", request, {"service_name": doc.get("service_name")})
        return {"id": vault_id, "password": plain, "revealed_at": _now()}

    @router.get("/vault/{vault_id}/access-log")
    async def access_log(vault_id: str, request: Request):
        await require_role("admin")(request)
        doc = await _get(vault_id)
        return list(reversed(doc.get("access_log", [])))[:200]

    return router
