"""What every part of the ERP shares: settings, the database, file storage, passwords and sessions, who may do what,
branches, and the activity log. Route modules import from here; nothing here imports a route module."""

from dotenv import load_dotenv

load_dotenv()   # first: the modules below read the environment when they are imported

import json  # noqa: E402
import logging  # noqa: E402
import os  # noqa: E402
import pathlib  # noqa: E402
from datetime import datetime, timedelta, timezone  # noqa: E402
from types import SimpleNamespace  # noqa: E402
from typing import Any, Dict, Optional  # noqa: E402

import bcrypt  # noqa: E402
import jwt  # noqa: E402
from bson import ObjectId  # noqa: E402
from fastapi import HTTPException, Request  # noqa: E402
from motor.motor_asyncio import AsyncIOMotorClient  # noqa: E402

import access_policy  # noqa: E402
import agents as _agents  # noqa: E402
from locations import home_branch, location_allowed  # noqa: E402

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# MongoDB connection
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

# JWT Configuration — fail fast if the secret isn't provisioned so we never
# fall back to an ephemeral secret that would invalidate every existing session
# on service restart.
JWT_SECRET = os.environ.get("JWT_SECRET")
if not JWT_SECRET or not JWT_SECRET.strip():
    raise RuntimeError(
        "JWT_SECRET environment variable is not set. Add JWT_SECRET to backend/.env "
        "(a long random string, e.g. output of `python -c 'import secrets; print(secrets.token_hex(32))'`). "
        "Refusing to start with an auto-generated secret. That would log out every user on every restart."
    )
JWT_ALGORITHM = "HS256"
APP_NAME = "sensoper-solar"
STORAGE_ROOT = pathlib.Path(os.environ.get("STORAGE_ROOT", "/root/Sensoper/storage"))


def _storage_path(path: str) -> pathlib.Path:
    full_path = (STORAGE_ROOT / path).resolve()
    if STORAGE_ROOT.resolve() not in full_path.parents:
        raise ValueError(f"Invalid object path: {path}")
    return full_path


def init_storage():
    STORAGE_ROOT.mkdir(parents=True, exist_ok=True)
    return str(STORAGE_ROOT)


def _delete_stored_file(path: str) -> None:
    """Remove an uploaded file (and its content-type note) from local storage, if it is there."""
    full_path = _storage_path(path)
    for p in (full_path, full_path.with_suffix(full_path.suffix + ".meta")):
        if p.is_file():
            p.unlink()


def put_object(path: str, data: bytes, content_type: str) -> dict:
    full_path = _storage_path(path)
    full_path.parent.mkdir(parents=True, exist_ok=True)
    full_path.write_bytes(data)
    full_path.with_suffix(full_path.suffix + ".meta").write_text(content_type)
    return {"path": path, "size": len(data)}


def get_object(path: str):
    full_path = _storage_path(path)
    if not full_path.exists():
        raise FileNotFoundError(f"Object not found: {path}")
    meta_path = full_path.with_suffix(full_path.suffix + ".meta")
    content_type = meta_path.read_text() if meta_path.exists() else "application/octet-stream"
    return full_path.read_bytes(), content_type


# Feature modules (HR, payroll, Odoo, the AI connector …) build their own routers in server.py and are set here, so a
# route module can use one without importing the app.
features = SimpleNamespace()


# ================== HELPER FUNCTIONS ==================

def hash_password(password: str) -> str:
    salt = bcrypt.gensalt()
    hashed = bcrypt.hashpw(password.encode("utf-8"), salt)
    return hashed.decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))


def create_access_token(user_id: str, email: str, role: str, session: int = 0) -> str:
    payload = {
        "sv": session,
        "sub": user_id,
        "email": email,
        "role": role,
        "exp": datetime.now(timezone.utc) + timedelta(minutes=60),
        "type": "access"
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def create_refresh_token(user_id: str, session: int = 0) -> str:
    payload = {
        "sv": session,
        "sub": user_id,
        "exp": datetime.now(timezone.utc) + timedelta(days=7),
        "type": "refresh"
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def session_of(user: dict) -> int:
    """Goes up with every new password, which ends the sessions opened with the old one (they went on for a week)."""
    return int(user.get("session_version") or 0)


def check_session(payload: dict, user: dict) -> None:
    if int(payload.get("sv") or 0) != session_of(user):
        raise HTTPException(status_code=401, detail="The password was changed. Sign in again.")


def _user_out(user: dict) -> dict:
    """The signed-in user as the API sees it (a person, or an AI agent working as that person)."""
    return {
        "id": str(user["_id"]),
        "email": user["email"],
        "name": user["name"],
        "role": user["role"],
        "phone": user.get("phone"),
        "created_at": user["created_at"],
        "location_ids": user.get("location_ids", []),
        "default_location_id": user.get("default_location_id"),
        "must_reset_password": bool(user.get("must_reset_password")),
        "totp_enabled": bool(user.get("totp_enabled")),
        "daily_report_required": daily_report_required(user),
    }


async def get_current_user(request: Request) -> dict:
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer " + _agents.PREFIX):
        # An AI agent (Settings → AI agents): works as its chosen login, within the access the admin gave it.
        out = await features.agents.authenticate(request, auth[7:].strip())
        out["branch_id"] = await home_branch(db, out)
        await _policy_gate(request, out)
        return out
    token = request.cookies.get("access_token")
    if not token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:]
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        if payload.get("type") != "access":
            raise HTTPException(status_code=401, detail="Invalid token type")
        user = await db.users.find_one({"_id": ObjectId(payload["sub"])})
        if not user or user.get("active") is False:
            raise HTTPException(status_code=401, detail="User not found")
        if user.get("access_until") and _today_ist() > str(user["access_until"])[:10]:
            raise HTTPException(status_code=401, detail="Your last working day has passed, so this login is closed")
        check_session(payload, user)
        out = {**_user_out(user), "branch_id": await home_branch(db, user)}
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")
    await _policy_gate(request, out)
    return out


def _today_ist() -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).date().isoformat()


def daily_report_required(user: dict) -> bool:
    """Admins choose per person who must send a daily report; by default everyone except admins."""
    v = user.get("daily_report_required")
    return bool(v) if v is not None else user.get("role") != "admin"


_PERM_CACHE = access_policy.PermCache()

# Deletes that a role without the delete switch may still send: the route itself then files an approval request for
# an admin instead of deleting (Approvals inbox). Refusing them here made those requests impossible to raise.
_DELETE_OR_REQUEST = {
    "/api/sales/{sale_id}": "module_direct_sales",
    "/api/deliveries/{delivery_id}": "module_delivery_outbound",
    "/api/purchase-orders/{po_id}/inbound": "module_purchase_inbound",
    "/api/assets/{asset_id}": "module_assets",
    "/api/returns/{return_id}": "module_returns",
}


async def _policy_gate(request: Request, user: dict) -> None:
    """Apply the Permissions page to this request: refuse what the role's matrix switches off, and remember
    when it switches on something the route's own role list wouldn't allow (see require_role / role_ok)."""
    if user.get("role") == "admin":
        request.state.policy_grant = True
        return
    route = request.scope.get("route")
    path = getattr(route, "path", None) or request.url.path
    if user.get("role") not in ("manager", "staff"):
        raise HTTPException(status_code=403, detail="This login has no access")
    perms = await get_permissions(user["role"])
    ok, reason, grantable = access_policy.decide(perms, request.method, path)
    page_key = _DELETE_OR_REQUEST.get(path) if request.method == "DELETE" else None
    if ok is False and page_key and (perms.get(page_key) or {}).get("view"):
        ok, grantable = True, False   # no delete switch: the route asks an admin instead (it checks the switch itself)
    if ok is False:
        raise HTTPException(status_code=403, detail=reason)
    request.state.policy_grant = bool(ok and grantable)
    await _branch_gate(request, user)


# Records that belong to a branch (location_id) and are opened by id in the URL. The lists were already filtered by
# branch, but an id from another branch still opened, changed or deleted that record. (path param, paths it means
# this kind of record on — None = every path, collection, what to call it)
_BRANCH_RECORDS = [
    ("project_id", None, "projects", "Project"),
    ("item_id", ("/api/inventory/items/", "/api/pricelist/items/", "/api/ecommerce/products/", "/api/brands/"), "inventory_items", "Item"),
    ("delivery_id", None, "deliveries", "Delivery"),
    ("po_id", None, "purchase_orders", "Purchase order"),
    ("sale_id", None, "sales", "Sale"),
    ("credit_id", None, "customer_credits", "Credit"),
    ("asset_id", None, "assets", "Asset"),
    ("contract_id", None, "amc_contracts", "AMC contract"),
    ("pr_id", None, "purchase_requests", "Purchase request"),
    ("ticket_id", ("/api/support/",), "support_tickets", "Ticket"),
]


async def _branch_gate(request: Request, user: dict) -> None:
    """A login tied to branches can't reach another branch's record by its id — it reads as not found, like a
    record that doesn't exist. Admins and logins with no branch (all branches) aren't limited; records with no
    branch are shared."""
    if user.get("role") == "admin" or not (user.get("location_ids") or []):
        return
    params, path = request.path_params or {}, request.url.path
    for name, prefixes, coll, label in _BRANCH_RECORDS:
        rid = params.get(name)
        if not rid or not ObjectId.is_valid(str(rid)) or (prefixes and not path.startswith(prefixes)):
            continue
        doc = await db[coll].find_one({"_id": ObjectId(str(rid))}, {"location_id": 1})
        if doc and not location_allowed(user, doc.get("location_id")):
            raise HTTPException(status_code=404, detail=f"{label} not found")


async def project_in_scope(user: dict, project_id: Optional[str]) -> Optional[dict]:
    """The project named in a request body, if this login's branch may use it (404 otherwise)."""
    if not project_id:
        return None
    project = await db.projects.find_one({"_id": ObjectId(str(project_id))}) if ObjectId.is_valid(str(project_id)) else None
    if not project or not location_allowed(user, project.get("location_id")):
        raise HTTPException(status_code=404, detail="Project not found")
    return project


def role_ok(request: Request, user: dict, *roles) -> bool:
    """A role check that also honours the Permissions page (an admin can give a page or option to another role)."""
    return user["role"] in roles or bool(getattr(request.state, "policy_grant", False))


def require_role(*roles):
    async def role_checker(request: Request):
        user = await get_current_user(request)
        if not role_ok(request, user, *roles):
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        return user
    return role_checker


def serialize_for_json(obj):
    """Helper to serialize objects for JSON, handling ObjectId"""
    if obj is None:
        return None
    if isinstance(obj, ObjectId):
        return str(obj)
    if isinstance(obj, dict):
        return {k: serialize_for_json(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [serialize_for_json(item) for item in obj]
    return obj


async def create_audit_log(user_id: str, user_name: str, action_type: str, entity_type: str, entity_id: str, old_data: Any = None, new_data: Any = None, details: str = None):
    """Create an audit log entry"""
    log_entry = {
        "user_id": user_id,
        "user_name": user_name,
        "action_type": action_type,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "old_data": json.dumps(serialize_for_json(old_data)) if old_data else None,
        "new_data": json.dumps(serialize_for_json(new_data)) if new_data else None,
        "details": details,
        "timestamp": datetime.now(timezone.utc).isoformat()
    }
    await db.audit_logs.insert_one(log_entry)


# ================== DYNAMIC PERMISSIONS ==================

# The role matrix now lives in access_policy.py (one map for the Permissions page, the menu and the API).
DEFAULT_PERMISSIONS = {r: access_policy.default_permissions(r) for r in ("admin", "manager", "staff")}


async def get_permissions(role: str) -> dict:
    """A role's matrix from the DB, with anything missing filled from the recommended defaults (cached briefly)."""
    if role not in ("admin", "manager", "staff"):
        return {}
    hit = _PERM_CACHE.get(role)
    if hit is not None:
        return hit
    perm = await db.role_permissions.find_one({"role_name": role})
    perms = access_policy.merge_with_defaults(role, (perm or {}).get("permissions"))
    _PERM_CACHE.put(role, perms)
    return perms


async def check_permission(user: dict, permission: str) -> bool:
    """Check if a user has a specific permission"""
    if user["role"] == "admin":
        admin_perms = await get_permissions("admin")
        return admin_perms.get(permission, True)
    perms = await get_permissions(user["role"])
    return perms.get(permission, False)


async def has_option(user: dict, key: str) -> bool:
    """An option switch on the Permissions page (and its page must be open for the role). Admins always."""
    if user.get("role") == "admin":
        return True
    perms = await get_permissions(user["role"])
    opt = access_policy.OPTIONS.get(key)
    page_ok = bool((perms.get(opt["page"]) or {}).get("view")) if opt else True
    return bool(perms.get(key)) and page_ok


async def require_permission(request: Request, permission: str) -> dict:
    """Middleware-like function to check permission"""
    user = await get_current_user(request)
    has_perm = await check_permission(user, permission)
    if not has_perm:
        raise HTTPException(status_code=403, detail=f"Permission denied: {permission}")
    return user


async def require_module(request: Request, module: str, action: str) -> dict:
    """Iter 52 permissions audit: gate a write endpoint on the dynamic module matrix (admins always pass)."""
    user = await get_current_user(request)
    if user["role"] == "admin":
        return user
    if not await check_module_permission(user, module, action):
        raise HTTPException(status_code=403, detail=f"Permission denied: {module}.{action}")
    return user


async def check_module_permission(user: dict, module: str, action: str) -> bool:
    """Read permission for a module.action from the dynamic role_permissions matrix."""
    perms = await get_permissions(user["role"])
    mod = perms.get(module, {})
    if isinstance(mod, dict):
        return bool(mod.get(action, False))
    return False


async def _get_active_company_profile(location_id: Optional[str] = None):
    from companies import company_of
    return await company_of(db, location_id)


def _round_v(x):
    try: return round(float(x), 2)
    except Exception: return 0


async def _get_calc_config() -> Dict[str, Any]:
    doc = await db.calc_config.find_one({"_id": "singleton"})
    if not doc:
        default = {
            "_id": "singleton",
            "default_specific_yield": 4.4,
            "cost_per_kwp": {"on-grid": 55000, "hybrid": 75000, "off-grid": 95000, "solar-pump": 65000},
            "battery_unit_kwh": 5,
            "system_life_years": 25,
            "panel_degradation_pct_per_year": 0.7,
            "pm_surya_ghar": {
                "cap": 78000,
                "slabs": [
                    {"upto_kw": 1, "amount": 30000},
                    {"upto_kw": 2, "amount": 60000},
                    {"upto_kw": 3, "amount": 78000},
                ],
            },
            "pm_kusum": {"benchmark_per_kw": 40000},
            "diesel_price_per_liter": 95,
            "diesel_lph_per_kw": 0.3,
            "default_tariff_per_unit": 8,
            "battery_benchmark_per_kwh": 20000,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        await db.calc_config.insert_one(default)
        return default
    return doc
