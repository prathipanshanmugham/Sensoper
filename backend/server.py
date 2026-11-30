from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI, APIRouter, HTTPException, Depends, Request, Response, UploadFile, File, Form
from fastapi.responses import JSONResponse, HTMLResponse
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
from bson import ObjectId
from pymongo import ReturnDocument
import os
import re
import asyncio
import logging
from pathlib import Path
from pydantic import BaseModel, Field, EmailStr
from typing import List, Optional, Literal, Any, Dict
import uuid
from datetime import datetime, timezone, timedelta
import bcrypt
import jwt
import secrets
import json
import base64
import requests as http_requests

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
        "Refusing to start with an auto-generated secret — that would log out every user on every restart."
    )
JWT_ALGORITHM = "HS256"

import access_policy  # noqa: E402  — who may do what (Permissions page ↔ menu ↔ API)
from cash_book import cash_book, cash_summary_card, PAID_BY, CASH_OUT_TYPES  # noqa: E402  — cash in hand that keeps itself up to date

# Object Storage Configuration — local filesystem (Emergent's hosted object store is not
# provisioned for this deployment; store files on local disk instead).
import pathlib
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

# Create the main app
app = FastAPI(title="Sensoper Solar Estimator API")


from bson.errors import InvalidId as _InvalidId


@app.exception_handler(_InvalidId)
async def _bad_record_id(request: Request, exc: _InvalidId):
    """A link to a record that can't exist (a mistyped or cut-off id) is "not found", not a server error."""
    return JSONResponse(status_code=404, content={"detail": "Not found — that record doesn't exist or the link is incomplete."})


@app.exception_handler(json.JSONDecodeError)
async def _bad_json_body(request: Request, exc: json.JSONDecodeError):
    """Routes that read `await request.json()` themselves got a server error on an empty or broken body."""
    return JSONResponse(status_code=400, content={"detail": "The request needs a JSON body — send the fields as a JSON object."})


@app.exception_handler(AttributeError)
async def _wrong_body_shape(request: Request, exc: AttributeError):
    """A list or a bare value where a route expects a JSON object (`body.get(...)`) is the caller's mistake, not a
    server error. Any other AttributeError is a real bug: logged, and still a 500."""
    if re.match(r"'(list|str|int|float|bool)' object has no attribute '(get|items|keys)'", str(exc)):
        return JSONResponse(status_code=400, content={"detail": "Send the fields as a JSON object."})
    logging.getLogger(__name__).error("Unhandled error on %s %s", request.method, request.url.path, exc_info=exc)
    return JSONResponse(status_code=500, content={"detail": "Internal Server Error"})

# Create a router with the /api prefix
api_router = APIRouter(prefix="/api")

# ================== MODELS ==================

class UserBase(BaseModel):
    email: EmailStr
    name: str
    role: Literal["admin", "manager", "staff"] = "staff"
    phone: Optional[str] = None

class UserCreate(BaseModel):
    email: EmailStr
    password: str
    name: str
    role: Literal["admin", "manager", "staff"] = "staff"
    phone: Optional[str] = None
    daily_report_required: Optional[bool] = None

class UserLogin(BaseModel):
    email: EmailStr
    password: str

class UserResponse(BaseModel):
    id: str
    email: str
    name: str
    role: str
    phone: Optional[str] = None
    created_at: str

class CustomerDetails(BaseModel):
    name: str
    phone: str
    address: str
    email: Optional[str] = None

class LocationDetails(BaseModel):
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    address: Optional[str] = None
    site_location_words: Optional[str] = None   # legacy What3words address (no longer collected or shown)
    pincode: Optional[str] = None
    district: Optional[str] = None
    state: Optional[str] = None
    discom_id: Optional[str] = None

class ElectricalDetails(BaseModel):
    sanction_load_kw: float
    connected_load_kw: float
    monthly_consumption_units: float
    eb_tariff: float
    service_type: Optional[str] = None
    connection_phase: Optional[str] = None       # Iter 41 Change 1 — Single/Three Phase
    _prefilled: Optional[dict] = None             # {eb_tariff: bool, service_type: bool}

    model_config = {"extra": "allow"}             # forward-compat for future fields

class SolarSystemInputs(BaseModel):
    system_type: str = "on-grid"
    inverter_model: Optional[str] = None
    panel_wattage: Optional[int] = 540
    battery_required: bool = False
    battery_capacity_ah: Optional[int] = None

class MountingStructure(BaseModel):
    roof_type: str  # Free text field (e.g., "RCC Flat Roof", "Metal Sheet", "Terrace with slope")
    tilt_angle: int
    structure_type: str

class AdditionalInputs(BaseModel):
    cable_length_meters: float
    inverter_to_panel_distance: float
    installation_complexity: str = "simple"
    shadow_analysis_notes: Optional[str] = None
    cable_length_unit: Optional[str] = "m"          # Iter 41 Change 1 — user-facing unit
    inverter_to_panel_unit: Optional[str] = "m"

    model_config = {"extra": "allow"}

class SelectedItem(BaseModel):
    inventory_item_id: Optional[str] = None
    name: str
    category: str
    unit_price: float
    gst_percentage: Optional[float] = None   # Iter 52: no blanket default — must be set per item
    quantity: int = 1
    margin_percentage: Optional[float] = None
    # Iter 55 — ad-hoc (not-yet-in-inventory) lines carry their own details until promoted
    line_id: Optional[str] = None
    is_adhoc: bool = False
    description: Optional[str] = None
    specification: Optional[str] = None
    hsn_code: Optional[str] = None
    supplier_hint: Optional[str] = None
    promoted: bool = False
    promoted_inventory_item_id: Optional[str] = None
    sku_code: Optional[str] = None

class ManualCost(BaseModel):
    description: str
    amount: float
    gst_pct: Optional[float] = None
    margin_pct: Optional[float] = None

class ProjectCreate(BaseModel):
    customer: CustomerDetails
    location: LocationDetails
    electrical: ElectricalDetails
    solar_system: SolarSystemInputs
    mounting: MountingStructure
    additional: AdditionalInputs
    selected_items: List[SelectedItem] = []
    manual_costs: List[ManualCost] = []
    site_images: List[str] = []
    drive_folder_name: Optional[str] = None
    drive_folder_link: Optional[str] = None
    drive_folder_id: Optional[str] = None
    site_photos: Optional[Dict[str, List[Any]]] = None   # checklist slot → photos (see site_photos.py)
    project_date: Optional[str] = None   # YYYY-MM-DD — the day the project was taken up (defaults to today, IST)
    site_measurements: Optional[dict] = None
    custom_fields: Optional[dict] = None
    solar_report: Optional[dict] = None
    calculation_snapshot: Optional[dict] = None
    terms_id: Optional[str] = None
    invoice_terms_id: Optional[str] = None   # Iter 53: per-project invoice T&C template
    notes: Optional[str] = None
    reference_project_id: Optional[str] = None
    installation_date: Optional[str] = None
    commissioning_date: Optional[str] = None

class ProjectUpdate(BaseModel):
    customer: Optional[CustomerDetails] = None
    location: Optional[LocationDetails] = None
    electrical: Optional[ElectricalDetails] = None
    solar_system: Optional[SolarSystemInputs] = None
    mounting: Optional[MountingStructure] = None
    additional: Optional[AdditionalInputs] = None
    selected_items: Optional[List[SelectedItem]] = None
    manual_costs: Optional[List[ManualCost]] = None
    site_images: Optional[List[str]] = None
    drive_folder_name: Optional[str] = None
    drive_folder_link: Optional[str] = None
    drive_folder_id: Optional[str] = None
    site_photos: Optional[Dict[str, List[Any]]] = None   # checklist slot → photos (see site_photos.py)
    project_date: Optional[str] = None   # YYYY-MM-DD — the day the project was taken up (defaults to today, IST)
    site_measurements: Optional[dict] = None
    custom_fields: Optional[dict] = None
    solar_report: Optional[dict] = None
    calculation_snapshot: Optional[dict] = None
    terms_id: Optional[str] = None
    invoice_terms_id: Optional[str] = None   # Iter 53: per-project invoice T&C template
    notes: Optional[str] = None
    reference_project_id: Optional[str] = None
    installation_date: Optional[str] = None
    commissioning_date: Optional[str] = None
    status: Optional[Literal["draft", "submitted", "approved", "rejected", "completed", "deletion_requested"]] = None

class ProjectNoteAppend(BaseModel):
    text: str

# ================== NEW MODELS FOR ENTERPRISE FEATURES ==================

class TermsConditionsCreate(BaseModel):
    title: str
    content: str  # HTML content
    language: str = "en"
    category: str = "quotation"  # quotation | invoice | amc

class TermsConditionsUpdate(BaseModel):
    title: Optional[str] = None
    content: Optional[str] = None
    is_active: Optional[bool] = None
    language: Optional[str] = None
    category: Optional[str] = None

class InventoryItemCreate(BaseModel):
    name: str
    sku_code: str
    category: str
    zone: Optional[str] = None
    aisle: Optional[str] = None
    shelf: Optional[str] = None
    rack: Optional[str] = None
    bin_location: Optional[str] = None
    quantity: int
    unit_price: float
    supplier: Optional[str] = None
    gst_percentage: Optional[float] = None   # Iter 52: no blanket default — must be set per item
    hsn_code: Optional[str] = None
    reorder_level: int = 10
    image_url: Optional[str] = None
    margin_pct: Optional[float] = None   # Iter 52: None = missing (flagged), never defaulted
    active: bool = True
    qc_checklist: list = []
    procurement_date: Optional[str] = None
    addon_group: Optional[str] = None                # Iter 44 Change 3 — links to addon_groups collection
    location_id: Optional[str] = None
    specs: Dict[str, Any] = {}                        # Iter 45 — electrical specs (wattage_w, voc, rated_kw, ...) for calculator use
    photos: List[str] = []                            # uploaded pictures (storage paths); the first is the main one
    brand_id: Optional[str] = None                    # Brands page (own / dealership / distribution brand)

class InventoryItemUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    zone: Optional[str] = None
    aisle: Optional[str] = None
    shelf: Optional[str] = None
    rack: Optional[str] = None
    bin_location: Optional[str] = None
    quantity: Optional[int] = None
    unit_price: Optional[float] = None
    supplier: Optional[str] = None
    gst_percentage: Optional[float] = None
    hsn_code: Optional[str] = None
    reorder_level: Optional[int] = None
    image_url: Optional[str] = None
    margin_pct: Optional[float] = None
    active: Optional[bool] = None
    qc_checklist: Optional[list] = None
    procurement_date: Optional[str] = None
    addon_group: Optional[str] = None                # Iter 44 Change 3
    location_id: Optional[str] = None
    specs: Optional[Dict[str, Any]] = None            # Iter 45
    photos: Optional[List[str]] = None
    brand_id: Optional[str] = None                    # "" removes the brand

class InventoryCategoryCreate(BaseModel):
    name: str
    slug: str
    description: Optional[str] = None

class DeletionRequestCreate(BaseModel):
    reason: str

# ================== MATERIAL KIT MODELS ==================

class MaterialKitLine(BaseModel):
    inventory_item_id: Optional[str] = None
    name: str
    category: Optional[str] = None
    quantity: float = 1
    qty_formula: Optional[str] = None   # e.g. "1 per kW", "1 fixed"
    notes: Optional[str] = None

class MaterialKitCreate(BaseModel):
    name: str
    category: Optional[str] = None          # Iter 58 — kit_categories slug (legacy kits: same as system_type)
    system_type: Optional[str] = None       # only for calculator-driven categories (on-grid/off-grid/hybrid/solar-pump)
    capacity_kw: float = 0
    capacity_min_kw: Optional[float] = None
    capacity_max_kw: Optional[float] = None
    size_value: Optional[float] = None       # Iter 59 — size on the category's slab axis for product kits (e.g. 4 cameras)
    description: Optional[str] = None
    lines: List[MaterialKitLine] = []
    active: bool = True

class MaterialKitUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    system_type: Optional[str] = None
    capacity_kw: Optional[float] = None
    capacity_min_kw: Optional[float] = None
    capacity_max_kw: Optional[float] = None
    size_value: Optional[float] = None
    description: Optional[str] = None
    lines: Optional[List[MaterialKitLine]] = None
    active: Optional[bool] = None

# ================== COMPANY PROFILE MODELS ==================

class BankDetails(BaseModel):
    account_name: Optional[str] = None
    account_number: Optional[str] = None
    ifsc_code: Optional[str] = None
    bank_name: Optional[str] = None
    branch: Optional[str] = None
    upi_id: Optional[str] = None

class FinancingOption(BaseModel):
    title: str
    description: Optional[str] = None

class CompanyProfileCreate(BaseModel):
    company_name: str
    tagline: Optional[str] = None
    logo_url: Optional[str] = None
    primary_color: str = "#4ADE40"
    secondary_color: str = "#2D9BF0"
    address: str
    phone: str
    email: EmailStr
    website: Optional[str] = None
    gst_number: Optional[str] = None
    pan_number: Optional[str] = None
    state: Optional[str] = None
    location_id: Optional[str] = None
    bank_details: Optional[BankDetails] = None
    authorized_signatory: Optional[str] = None
    designation: Optional[str] = None
    founded_year: Optional[int] = None
    certifications: List[str] = []
    warranty_headline: Optional[str] = None
    financing_options: List[FinancingOption] = []
    sales_contact_phone: Optional[str] = None

class CompanyProfileUpdate(BaseModel):
    company_name: Optional[str] = None
    tagline: Optional[str] = None
    logo_url: Optional[str] = None
    primary_color: Optional[str] = None
    secondary_color: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[EmailStr] = None
    website: Optional[str] = None
    gst_number: Optional[str] = None
    pan_number: Optional[str] = None
    state: Optional[str] = None
    location_id: Optional[str] = None
    bank_details: Optional[BankDetails] = None
    authorized_signatory: Optional[str] = None
    designation: Optional[str] = None
    is_active: Optional[bool] = None
    founded_year: Optional[int] = None
    certifications: Optional[List[str]] = None
    warranty_headline: Optional[str] = None
    financing_options: Optional[List[FinancingOption]] = None
    sales_contact_phone: Optional[str] = None

# ================== FORM TABS (Dynamic Form Engine) MODELS ==================

class FormFieldDefinition(BaseModel):
    name: str
    label: str
    type: str  # text, number, select, textarea, checkbox, date
    required: bool = False
    placeholder: str = ""
    options: List[str] = []

class FormTabCreate(BaseModel):
    name: str
    fields: List[FormFieldDefinition]
    roles_visible: List[str] = ["admin", "manager", "staff"]

class FormTabUpdate(BaseModel):
    name: Optional[str] = None
    fields: Optional[List[FormFieldDefinition]] = None
    roles_visible: Optional[List[str]] = None
    active: Optional[bool] = None

# ================== DAILY UPDATE & PAYMENT MODELS ==================

class DailyUpdateCreate(BaseModel):
    project_id: str
    update_type: str  # progress, material, payment, installation, om
    data: dict

class DailyUpdateUpdate(BaseModel):
    data: Optional[dict] = None
    update_type: Optional[str] = None

class PaymentCreate(BaseModel):
    project_id: str
    amount: float
    payment_method: str  # cash, cheque, upi, bank_transfer, emi
    notes: str = ""

class MaterialUsageCreate(BaseModel):
    project_id: str
    item_name: str
    estimated_qty: float
    actual_qty: float
    wastage: float = 0
    notes: str = ""

# ================== ALERT & THRESHOLD MODELS ==================

class ThresholdUpdate(BaseModel):
    min_margin_pct: Optional[float] = None
    max_material_variance_pct: Optional[float] = None
    payment_delay_days: Optional[int] = None
    max_project_duration_days: Optional[int] = None
    underpriced_margin_pct: Optional[float] = None

# ================== OPERATIONAL MODULE MODELS ==================

class CustomerCreditCreate(BaseModel):
    customer_name: str
    customer_phone: str = ""
    invoice_ref: str = ""
    total_amount: float             # checked in create_credit (above 0), with a clear message
    due_date: str = ""
    notes: str = ""

class CreditPaymentCreate(BaseModel):
    credit_id: str
    amount: float                   # checked in record_credit_payment (above 0, not more than due)
    payment_method: str = "cash"
    notes: str = ""

class PurchaseOrderCreate(BaseModel):
    supplier_name: str = ""         # filled from the chosen vendor (vendor_id); an exact vendor name still works for older callers
    supplier_contact: str = ""
    items: list  # [{name, qty, unit_price, inventory_item_id?, sku_code?}]
    expected_delivery: str = ""
    notes: str = ""
    location_id: Optional[str] = None
    po_number: Optional[str] = None   # Iter 58 — manual override; blank = auto-generated
    vendor_id: Optional[str] = None
    skip_reason: Optional[str] = None  # why an admin buys without comparing vendor quotes

class InboundEditLine(BaseModel):
    inventory_item_id: str
    qty_received: float
    notes: Optional[str] = None

class InboundEditRequest(BaseModel):
    lines: List[InboundEditLine] = Field(..., min_items=1)
    storage_location: Optional[str] = None

class DeliveryOutboundCreate(BaseModel):
    project_id: str = ""
    customer_name: str
    customer_address: str = ""
    customer_contact: str = ""
    items: list  # [{name, qty}]
    transporter_name: str = ""
    vehicle_number: str = ""
    driver_contact: str = ""
    dispatch_date: str = ""
    delivery_date: str = ""
    distance_km: float = 0
    notes: str = ""

class DeliveryOutboundEdit(BaseModel):
    items: Optional[list] = None
    transporter_name: Optional[str] = None
    vehicle_number: Optional[str] = None
    driver_contact: Optional[str] = None
    dispatch_date: Optional[str] = None
    delivery_date: Optional[str] = None
    notes: Optional[str] = None
    confirm_reconciliation_impact: bool = False
    admin_reason: Optional[str] = None

class BrandReturnCreate(BaseModel):
    project_id: str = ""
    supplier_name: str = ""
    item_name: str
    quantity: float
    reason: str  # damage, excess, defect
    notes: str = ""

class AuditCreate(BaseModel):
    title: str
    project_id: str = ""
    auditor_name: str
    deadline: str = ""
    checklist: list  # [{item, status, notes}]
    notes: str = ""

# ================== HELPER FUNCTIONS ==================

def hash_password(password: str) -> str:
    salt = bcrypt.gensalt()
    hashed = bcrypt.hashpw(password.encode("utf-8"), salt)
    return hashed.decode("utf-8")

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))

def create_access_token(user_id: str, email: str, role: str) -> str:
    payload = {
        "sub": user_id,
        "email": email,
        "role": role,
        "exp": datetime.now(timezone.utc) + timedelta(minutes=60),
        "type": "access"
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

def create_refresh_token(user_id: str) -> str:
    payload = {
        "sub": user_id,
        "exp": datetime.now(timezone.utc) + timedelta(days=7),
        "type": "refresh"
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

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
        out = await _agents_router.authenticate(request, auth[7:].strip())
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
            raise HTTPException(status_code=401, detail="Your last working day has passed — this login is closed")
        out = _user_out(user)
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


def _system_from_custom_fields(custom_fields: Optional[dict]) -> dict:
    """Base system (panels + inverter + battery + structure/cabling/installation) as computed by the step-4 calculator."""
    ps = ((custom_fields or {}).get("proposed_solution") or {})
    def _f(v):
        try:
            return float(v or 0)
        except (TypeError, ValueError):
            return 0.0
    quick = ps.get("_quick") or {}
    issues = list(quick.get("pricing_issues") or [])
    lines = quick.get("lines")
    # Quotes saved before the calculator checked its inputs can carry an amount typed into a margin % box (e.g. 24900%).
    for key, ln in (lines.items() if isinstance(lines, dict) else []):
        m = _f((ln or {}).get("margin_pct")) if isinstance(ln, dict) else 0.0
        if m > 300:
            msg = f"{str(key).capitalize()}: margin {m:g}% isn't a sensible percentage — open the calculator, enter it as a %, and save again."
            if msg not in issues:
                issues.append(msg)
    return {"system_cost": _f(ps.get("total_cost")), "subsidy": _f(ps.get("subsidy")), "system_size_kw": _f(ps.get("system_size_kw")),
            "lines": lines, "system_gst": quick.get("total_gst"), "pricing_issues": issues}


def _pct_or_none(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _with_line_id(si: dict) -> dict:
    """Iter 55: every quotation line gets a stable id so ad-hoc lines can be promoted/linked later."""
    if not si.get("line_id"):
        si["line_id"] = uuid.uuid4().hex[:12]
    if si.get("is_adhoc") and not si.get("inventory_item_id"):
        si["promoted"] = bool(si.get("promoted"))
    return si


def calculate_cost_estimation(selected_items: list, manual_costs: list, custom_fields: Optional[dict] = None,
                              rounding: Optional[dict] = None) -> dict:
    """Grand total = base system (calculator, per-line GST) + add-ons/manual (each with its own GST & margin) − subsidy.
    Iter 52: NO blanket GST/margin defaults — every priced line carries its own; anything missing is listed in
    `pricing_issues`. One cash-rounding rule (step 1/10/100 × nearest/up/down) is applied to the grand total only."""
    from quick_calc import round_cash
    system = _system_from_custom_fields(custom_fields)
    pricing_issues = list(system["pricing_issues"])
    items_breakdown = []
    total_items_cost = 0
    total_gst = 0
    total_margin = 0

    for item in selected_items:
        item_cost = item["unit_price"] * item["quantity"]
        gst_pct = _pct_or_none(item.get("gst_percentage"))
        margin_pct = _pct_or_none(item.get("margin_percentage"))
        bad_margin = margin_pct is not None and not (0 <= margin_pct <= 300)
        if bad_margin:
            pricing_issues.append(f"Add-on '{item['name']}': margin {margin_pct:g}% isn't a sensible percentage — enter it as a % (0–300).")
            margin_pct = None
        if gst_pct is None:
            pricing_issues.append(f"Add-on '{item['name']}': GST% missing.")
        if margin_pct is None and not bad_margin:
            pricing_issues.append(f"Add-on '{item['name']}': margin% missing.")
        item_margin = item_cost * ((margin_pct or 0) / 100)
        # GST is charged on what the customer pays for the line — cost + margin (same rule as other charges and
        # the calculator's lines). It used to be worked out on cost only, so the invoice's GST didn't match its taxable value.
        item_gst = (item_cost + item_margin) * ((gst_pct or 0) / 100)
        total_items_cost += item_cost
        total_gst += item_gst
        total_margin += item_margin
        items_breakdown.append({
            "name": item["name"],
            "category": item["category"],
            "inventory_item_id": item.get("inventory_item_id"),
            "unit_price": item["unit_price"],
            "quantity": item["quantity"],
            "gst_percentage": gst_pct,
            "margin_percentage": margin_pct,
            "amount": round(item_cost, 2),
            "gst_amount": round(item_gst, 2),
            "margin_amount": round(item_margin, 2),
            "sell_unit_price": round(item["unit_price"] * (1 + (margin_pct or 0) / 100), 2),
            "sell_amount": round(item_cost + item_margin, 2),
            # Iter 55 — ad-hoc provenance travels with the breakdown (internal only; PDFs ignore these flags)
            "line_id": item.get("line_id"),
            "is_adhoc": bool(item.get("is_adhoc")),
            "hsn_code": item.get("hsn_code"),
            "sku_code": item.get("sku_code"),
            "specification": item.get("specification"),
            "promoted": bool(item.get("promoted")),
            "promoted_inventory_item_id": item.get("promoted_inventory_item_id"),
        })

    manual_rows = []
    manual_total = 0.0
    for c in manual_costs:
        amt = float(c.get("amount") or 0)
        gst_pct = _pct_or_none(c.get("gst_pct"))
        margin_pct = _pct_or_none(c.get("margin_pct"))
        if gst_pct is None:
            pricing_issues.append(f"Line '{c.get('description')}': GST% missing.")
        if margin_pct is None:
            pricing_issues.append(f"Line '{c.get('description')}': margin% missing.")
        m_amt = amt * ((margin_pct or 0) / 100)
        g_amt = (amt + m_amt) * ((gst_pct or 0) / 100)
        manual_total += amt
        total_margin += m_amt
        total_gst += g_amt
        manual_rows.append({"description": c.get("description"), "amount": round(amt, 2), "gst_pct": gst_pct, "margin_pct": margin_pct,
                            "margin_amount": round(m_amt, 2), "gst_amount": round(g_amt, 2), "line_total": round(amt + m_amt + g_amt, 2)})

    addons_total = total_items_cost + manual_total + total_margin + total_gst
    system_cost = system["system_cost"]
    if system_cost > 0 and system["system_gst"] is None:
        pricing_issues.append("Base system: per-line GST not available — re-run the Solar Calculator so panels, inverter, structure, cabling and installation carry their own GST%.")
    system_gst = float(system["system_gst"] or 0)
    subsidy = min(system["subsidy"], system_cost + system_gst) if system_cost > 0 else 0.0
    subtotal = system_cost + total_items_cost + manual_total            # ex-GST, ex-margin
    total_exact = system_cost + system_gst + addons_total - subsidy     # what the customer pays, before cash rounding
    total_cost = round_cash(total_exact, rounding or {})
    from project_numbers import system_margin as _system_margin
    sys_margin = _system_margin({"system_lines": system["lines"], "system_cost": system_cost})

    return {
        "items_breakdown": items_breakdown,
        "manual_costs": manual_rows,
        "system_cost": round(system_cost, 2),
        "system_gst": round(system_gst, 2),
        "system_size_kw": system["system_size_kw"],
        "system_lines": system["lines"],
        "system_total": round(system_cost + system_gst, 2),
        "items_subtotal": round(total_items_cost, 2),
        "manual_subtotal": round(manual_total, 2),
        "addons_total": round(addons_total, 2),
        "subtotal": round(subtotal, 2),
        "total_margin": round(total_margin, 2),
        "total_gst": round(total_gst + system_gst, 2),
        "addons_gst": round(total_gst, 2),
        "subsidy": round(subsidy, 2),
        "gross_total": round(system_cost + system_gst + addons_total, 2),
        "total_exact": round(total_exact, 2),
        "rounding": {"step": (rounding or {}).get("rounding_step", 1), "mode": (rounding or {}).get("rounding_mode", "nearest"),
                     "adjustment": round(total_cost - total_exact, 2)},
        "total_cost": round(total_cost, 2),
        "pricing_issues": pricing_issues,
        # one set of numbers for every screen (see project_numbers.py)
        "taxable_total": round(system_cost + total_items_cost + manual_total + total_margin, 2),   # price before GST
        "system_margin": sys_margin,
        "margin_total": round(total_margin + sys_margin, 2),
    }


async def build_cost_estimation(selected_items: list, manual_costs: list, custom_fields: Optional[dict]) -> dict:
    cfg = await db.pricing_config.find_one({"key": "defaults"}) or {}
    return calculate_cost_estimation(selected_items, manual_costs, custom_fields,
                                     {"rounding_step": cfg.get("rounding_step", 1), "rounding_mode": cfg.get("rounding_mode", "nearest")})

# ================== AUTH ENDPOINTS ==================

@api_router.post("/auth/register")
async def register(user_data: UserCreate, response: Response, request: Request):
    """Iter 52 permissions audit: self-registration is only open for the very first (bootstrap) account,
    which is always an admin. Afterwards only an authenticated admin can create users and choose their role."""
    email = user_data.email.lower()
    if await db.users.count_documents({}, limit=1):
        caller = await get_current_user(request)
        if caller["role"] != "admin":
            raise HTTPException(status_code=403, detail="Only an admin can create user accounts")
    else:
        user_data.role = "admin"
    if user_data.role not in DEFAULT_PERMISSIONS:
        raise HTTPException(status_code=400, detail=f"Unknown role '{user_data.role}'")
    existing = await db.users.find_one({"email": email})
    if existing or await db.investors.find_one({"email": email}):
        raise HTTPException(status_code=400, detail="Email already registered")
    
    hashed = hash_password(user_data.password)
    user_doc = {
        "email": email,
        "password_hash": hashed,
        "name": user_data.name,
        "role": user_data.role,
        "phone": user_data.phone,
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    if user_data.daily_report_required is not None:
        user_doc["daily_report_required"] = bool(user_data.daily_report_required)
    
    result = await db.users.insert_one(user_doc)
    user_id = str(result.inserted_id)

    if not request.cookies.get("access_token") and not request.headers.get("Authorization"):
        # bootstrap account: sign the new admin in. Admin-created users must log in themselves.
        access_token = create_access_token(user_id, email, user_data.role)
        refresh_token = create_refresh_token(user_id)
        response.set_cookie(key="access_token", value=access_token, httponly=True, secure=False, samesite="lax", max_age=3600, path="/")
        response.set_cookie(key="refresh_token", value=refresh_token, httponly=True, secure=False, samesite="lax", max_age=604800, path="/")
    
    return {
        "id": user_id,
        "email": email,
        "name": user_data.name,
        "role": user_data.role,
        "phone": user_data.phone,
        "created_at": user_doc["created_at"]
    }

@api_router.post("/auth/login")
async def login(credentials: UserLogin, response: Response, request: Request):
    email = credentials.email.lower()
    
    # Brute force protection
    identifier = f"{request.client.host}:{email}"
    attempt = await db.login_attempts.find_one({"identifier": identifier})
    if attempt and attempt.get("count", 0) >= 5:
        lockout_time = attempt.get("locked_until")
        if lockout_time and datetime.fromisoformat(lockout_time) > datetime.now(timezone.utc):
            raise HTTPException(status_code=429, detail="Too many failed attempts. Try again later.")
        else:
            await db.login_attempts.delete_one({"identifier": identifier})
    
    user = await db.users.find_one({"email": email})
    if not user and await db.investors.find_one({"email": email}, {"_id": 1}):
        # an investor signing in on the shared page — the app then tries /api/investor/auth/login (which counts its own tries)
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if not user or not verify_password(credentials.password, user["password_hash"]):
        # Increment failed attempts
        await db.login_attempts.update_one(
            {"identifier": identifier},
            {
                "$inc": {"count": 1},
                "$set": {"locked_until": (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()}
            },
            upsert=True
        )
        raise HTTPException(status_code=401, detail="Invalid email or password")
    
    # Clear failed attempts on success
    await db.login_attempts.delete_one({"identifier": identifier})
    if user.get("active") is False:
        raise HTTPException(status_code=401, detail="This login is switched off — ask your admin")
    if user.get("access_until") and _today_ist() > str(user["access_until"])[:10]:
        try:
            await _hr_router.close_due_exits()
        except Exception:
            pass
        raise HTTPException(status_code=401, detail="Your last working day has passed — this login is closed")
    if user.get("totp_enabled"):
        # Iter 53: second factor required — no session until the authenticator code is verified
        return await _start_preauth(db, response, user)
    return _issue_session(response, user)


def _issue_session(response: Response, user: dict) -> dict:
    """Set the access/refresh cookies for a fully authenticated user and return the login payload."""
    user_id = str(user["_id"])
    access_token = create_access_token(user_id, user["email"], user["role"])
    refresh_token = create_refresh_token(user_id)
    response.set_cookie(key="access_token", value=access_token, httponly=True, secure=False, samesite="lax", max_age=3600, path="/")
    response.set_cookie(key="refresh_token", value=refresh_token, httponly=True, secure=False, samesite="lax", max_age=604800, path="/")
    asyncio.ensure_future(db.users.update_one({"_id": user["_id"]}, {"$set": {"last_login_at": datetime.now(timezone.utc).isoformat()}}))
    return {
        "id": user_id,
        "email": user["email"],
        "name": user["name"],
        "role": user["role"],
        "phone": user.get("phone"),
        "created_at": user["created_at"],
        "must_reset_password": bool(user.get("must_reset_password")),
        "totp_enabled": bool(user.get("totp_enabled")),
    }

@api_router.post("/auth/logout")
async def logout(response: Response):
    response.delete_cookie("access_token", path="/")
    response.delete_cookie("refresh_token", path="/")
    return {"message": "Logged out successfully"}

@api_router.get("/auth/me")
async def get_me(request: Request):
    user = await get_current_user(request)
    return user

@api_router.post("/auth/refresh")
async def refresh_token(request: Request, response: Response):
    token = request.cookies.get("refresh_token")
    if not token:
        raise HTTPException(status_code=401, detail="No refresh token")
    
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        if payload.get("type") != "refresh":
            raise HTTPException(status_code=401, detail="Invalid token type")
        
        user = await db.users.find_one({"_id": ObjectId(payload["sub"])})
        if not user:
            raise HTTPException(status_code=401, detail="User not found")
        
        user_id = str(user["_id"])
        access_token = create_access_token(user_id, user["email"], user["role"])
        
        response.set_cookie(key="access_token", value=access_token, httponly=True, secure=False, samesite="lax", max_age=3600, path="/")
        
        return {"message": "Token refreshed"}
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Refresh token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid refresh token")

# ================== USER MANAGEMENT (Admin Only) ==================

@api_router.get("/users/directory")
async def users_directory(request: Request):
    """Names, roles and departments of active staff — for pickers (team members, technicians, auditors,
    help-desk handlers). Open to every staff login; no contact details."""
    await require_role("admin", "manager", "staff")(request)
    rows = await db.users.find({"active": {"$ne": False}, "role": {"$in": ["admin", "manager", "staff"]}},
                               {"name": 1, "role": 1, "department": 1, "designation": 1}).sort("name", 1).to_list(2000)
    return [{"id": str(u["_id"]), "name": u.get("name") or "", "role": u.get("role"), "department": u.get("department"),
             "designation": u.get("designation"), "active": True} for u in rows]


@api_router.get("/users")
async def get_users(request: Request):
    user = await require_role("admin")(request)
    users = await db.users.find({}, {"password_hash": 0}).to_list(1000)
    return [
        {
            "id": str(u["_id"]),
            "email": u["email"],
            "name": u["name"],
            "role": u["role"],
            "phone": u.get("phone"),
            "created_at": u["created_at"],
            "location_ids": u.get("location_ids", []),
            "default_location_id": u.get("default_location_id"),
            "daily_report_required": daily_report_required(u),
            "active": u.get("active", True),
        }
        for u in users
    ]

@api_router.post("/users")
async def create_user(user_data: UserCreate, request: Request):
    current_user = await require_role("admin")(request)
    
    email = user_data.email.lower()
    existing = await db.users.find_one({"email": email})
    if existing or await db.investors.find_one({"email": email}):
        raise HTTPException(status_code=400, detail="Email already registered")
    
    hashed = hash_password(user_data.password)
    user_doc = {
        "email": email,
        "password_hash": hashed,
        "name": user_data.name,
        "role": user_data.role,
        "phone": user_data.phone,
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    if user_data.daily_report_required is not None:
        user_doc["daily_report_required"] = bool(user_data.daily_report_required)
    
    result = await db.users.insert_one(user_doc)
    
    await create_audit_log(
        current_user["id"], current_user["name"], "create", "user", 
        str(result.inserted_id), None, {"email": email, "role": user_data.role}
    )
    
    return {
        "id": str(result.inserted_id),
        "email": email,
        "name": user_data.name,
        "role": user_data.role,
        "phone": user_data.phone,
        "created_at": user_doc["created_at"]
    }

@api_router.put("/users/{user_id}")
async def update_user(user_id: str, request: Request):
    current_user = await require_role("admin")(request)
    
    body = await request.json()
    update_data = {}
    
    if "name" in body:
        update_data["name"] = body["name"]
    target = await db.users.find_one({"_id": ObjectId(user_id)}, {"role": 1}) if ObjectId.is_valid(user_id) else None
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if "role" in body and body["role"] != target.get("role"):
        if body["role"] not in ("admin", "manager", "staff"):
            raise HTTPException(status_code=400, detail="Role must be admin, manager or staff")
        update_data["role"] = body["role"]
    if "phone" in body:
        update_data["phone"] = body["phone"]
    if "daily_report_required" in body:
        update_data["daily_report_required"] = bool(body["daily_report_required"])
    if "password" in body and body["password"]:
        update_data["password_hash"] = hash_password(body["password"])
        update_data["password_changed_at"] = datetime.now(timezone.utc).isoformat()
        update_data["must_reset_password"] = False
    if "location_ids" in body:
        update_data["location_ids"] = body["location_ids"]
    if "default_location_id" in body:
        update_data["default_location_id"] = body["default_location_id"]
    
    if not update_data:
        raise HTTPException(status_code=400, detail="No fields to update")
    
    result = await db.users.update_one(
        {"_id": ObjectId(user_id)},
        {"$set": update_data}
    )
    
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="User not found")
    
    await create_audit_log(
        current_user["id"], current_user["name"], "update", "user",
        user_id, None, {k: v for k, v in update_data.items() if k != "password_hash"} | ({"password": "changed"} if "password_hash" in update_data else {})
    )
    
    return {"message": "User updated successfully"}

@api_router.delete("/users/{user_id}")
async def delete_user(user_id: str, request: Request):
    current_user = await require_role("admin")(request)
    
    if current_user["id"] == user_id:
        raise HTTPException(status_code=400, detail="Cannot delete yourself")
    
    result = await db.users.delete_one({"_id": ObjectId(user_id)})
    
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="User not found")
    
    await create_audit_log(
        current_user["id"], current_user["name"], "delete", "user", user_id
    )
    
    return {"message": "User deleted successfully"}

# ================== COMPANY PROFILE ==================

@api_router.get("/company")
async def get_company_profiles(request: Request):
    """Get all company profiles"""
    await get_current_user(request)
    
    profiles = await db.company_profiles.find().to_list(100)
    return [
        {
            "id": str(p["_id"]),
            "company_name": p["company_name"],
            "tagline": p.get("tagline"),
            "logo_url": p.get("logo_url"),
            "primary_color": p.get("primary_color", "#4ADE40"),
            "secondary_color": p.get("secondary_color", "#2D9BF0"),
            "address": p["address"],
            "phone": p["phone"],
            "email": p["email"],
            "website": p.get("website"),
            "gst_number": p.get("gst_number"),
            "pan_number": p.get("pan_number"),
            "state": p.get("state"),
            "location_id": p.get("location_id"),
            "bank_details": p.get("bank_details"),
            "authorized_signatory": p.get("authorized_signatory"),
            "designation": p.get("designation"),
            "founded_year": p.get("founded_year"),
            "certifications": p.get("certifications", []),
            "warranty_headline": p.get("warranty_headline"),
            "financing_options": p.get("financing_options", []),
            "sales_contact_phone": p.get("sales_contact_phone"),
            "is_active": p.get("is_active", False),
            "created_at": p["created_at"]
        }
        for p in profiles
    ]

@api_router.get("/company/active")
async def get_active_company():
    """Get the active company profile (for PDF generation, public access)"""
    profile = await db.company_profiles.find_one({"is_active": True}) or await db.company_profiles.find_one({}, sort=[("created_at", 1)])
    
    if not profile:
        # Return default profile if none exists
        return {
            "id": None,
            "company_name": "Sensoper Controls & Renewables",
            "tagline": "Solar Solutions Provider",
            "logo_url": "https://customer-assets.emergentagent.com/job_8c20414a-b147-464e-9c68-aaa2fa40fdbf/artifacts/q52gayft_snspr.png",
            "primary_color": "#4ADE40",
            "secondary_color": "#2D9BF0",
            "address": "Tamil Nadu, India",
            "phone": "+91 XXXXX XXXXX",
            "email": "info@sensoper.in",
            "website": "www.sensoper.in",
            "gst_number": None,
            "pan_number": None,
            "state": "Tamil Nadu",
            "location_id": None,
            "bank_details": None,
            "authorized_signatory": None,
            "designation": None
        }
    
    return {
        "id": str(profile["_id"]),
        "company_name": profile["company_name"],
        "tagline": profile.get("tagline"),
        "logo_url": profile.get("logo_url"),
        "primary_color": profile.get("primary_color", "#4ADE40"),
        "secondary_color": profile.get("secondary_color", "#2D9BF0"),
        "address": profile["address"],
        "phone": profile["phone"],
        "email": profile["email"],
        "website": profile.get("website"),
        "gst_number": profile.get("gst_number"),
        "pan_number": profile.get("pan_number"),
        "state": profile.get("state"),
        "location_id": profile.get("location_id"),
        "bank_details": profile.get("bank_details"),
        "authorized_signatory": profile.get("authorized_signatory"),
        "designation": profile.get("designation"),
        "founded_year": profile.get("founded_year"),
        "certifications": profile.get("certifications", []),
        "warranty_headline": profile.get("warranty_headline"),
        "financing_options": profile.get("financing_options", []),
        "sales_contact_phone": profile.get("sales_contact_phone"),
    }

@api_router.post("/company")
async def create_company_profile(profile: CompanyProfileCreate, request: Request):
    """Create a new company profile"""
    current_user = await require_role("admin")(request)
    
    profile_doc = {
        "company_name": profile.company_name,
        "tagline": profile.tagline,
        "logo_url": profile.logo_url,
        "primary_color": profile.primary_color,
        "secondary_color": profile.secondary_color,
        "address": profile.address,
        "phone": profile.phone,
        "email": profile.email,
        "website": profile.website,
        "gst_number": profile.gst_number,
        "pan_number": profile.pan_number,
        "state": profile.state,
        "location_id": profile.location_id,
        "bank_details": profile.bank_details.model_dump() if profile.bank_details else None,
        "authorized_signatory": profile.authorized_signatory,
        "designation": profile.designation,
        "is_active": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat()
    }
    
    result = await db.company_profiles.insert_one(profile_doc)
    
    await create_audit_log(
        current_user["id"], current_user["name"], "create", "company_profile",
        str(result.inserted_id), None, {"company_name": profile.company_name}
    )
    
    return {"id": str(result.inserted_id), "message": "Company profile created successfully"}

@api_router.put("/company/{profile_id}")
async def update_company_profile(profile_id: str, updates: CompanyProfileUpdate, request: Request):
    """Update a company profile"""
    current_user = await require_role("admin")(request)
    
    profile = await db.company_profiles.find_one({"_id": ObjectId(profile_id)})
    if not profile:
        raise HTTPException(status_code=404, detail="Company profile not found")
    
    update_data = {"updated_at": datetime.now(timezone.utc).isoformat()}
    
    if updates.company_name is not None:
        update_data["company_name"] = updates.company_name
    if updates.tagline is not None:
        update_data["tagline"] = updates.tagline
    if updates.logo_url is not None:
        update_data["logo_url"] = updates.logo_url
    if updates.primary_color is not None:
        update_data["primary_color"] = updates.primary_color
    if updates.secondary_color is not None:
        update_data["secondary_color"] = updates.secondary_color
    if updates.address is not None:
        update_data["address"] = updates.address
    if updates.phone is not None:
        update_data["phone"] = updates.phone
    if updates.email is not None:
        update_data["email"] = updates.email
    if updates.website is not None:
        update_data["website"] = updates.website
    if updates.gst_number is not None:
        update_data["gst_number"] = updates.gst_number
    if updates.pan_number is not None:
        update_data["pan_number"] = updates.pan_number
    if updates.state is not None:
        update_data["state"] = updates.state
    if updates.location_id is not None:
        update_data["location_id"] = updates.location_id
    if updates.bank_details is not None:
        update_data["bank_details"] = updates.bank_details.model_dump()
    if updates.authorized_signatory is not None:
        update_data["authorized_signatory"] = updates.authorized_signatory
    if updates.designation is not None:
        update_data["designation"] = updates.designation
    for _f in ("founded_year", "certifications", "warranty_headline", "sales_contact_phone"):
        if getattr(updates, _f) is not None:
            update_data[_f] = getattr(updates, _f)
    if updates.financing_options is not None:
        update_data["financing_options"] = [o.model_dump() for o in updates.financing_options]
    
    # Handle activation
    if updates.is_active is True:
        # Deactivate all other profiles
        await db.company_profiles.update_many(
            {"_id": {"$ne": ObjectId(profile_id)}},
            {"$set": {"is_active": False}}
        )
        update_data["is_active"] = True
    elif updates.is_active is False:
        update_data["is_active"] = False
    
    await db.company_profiles.update_one(
        {"_id": ObjectId(profile_id)},
        {"$set": update_data}
    )
    
    await create_audit_log(
        current_user["id"], current_user["name"], "update", "company_profile",
        profile_id, None, update_data
    )
    
    return {"message": "Company profile updated successfully"}

@api_router.delete("/company/{profile_id}")
async def delete_company_profile(profile_id: str, request: Request):
    """Delete a company profile"""
    current_user = await require_role("admin")(request)
    
    profile = await db.company_profiles.find_one({"_id": ObjectId(profile_id)})
    if not profile:
        raise HTTPException(status_code=404, detail="Company profile not found")
    
    if profile.get("is_active"):
        raise HTTPException(status_code=400, detail="Cannot delete active profile")
    
    await db.company_profiles.delete_one({"_id": ObjectId(profile_id)})
    await db.amc_settings.update_one({"key": "defaults", "brand_company_id": profile_id}, {"$set": {"brand_company_id": None}})   # AMC docs fall back to the main company
    
    await create_audit_log(
        current_user["id"], current_user["name"], "delete", "company_profile", profile_id
    )
    
    return {"message": "Company profile deleted successfully"}

@api_router.post("/company/upload-logo")
async def upload_company_logo(request: Request, file: UploadFile = File(...)):
    """Upload a logo image and return a base64 data URL"""
    current_user = await require_role("admin")(request)
    
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="Only image files are allowed")
    
    contents = await file.read()
    if len(contents) > 2 * 1024 * 1024:  # 2MB limit
        raise HTTPException(status_code=400, detail="File size must be under 2MB")
    
    import base64
    b64 = base64.b64encode(contents).decode("utf-8")
    data_url = f"data:{file.content_type};base64,{b64}"
    
    return {"logo_url": data_url}

# ================== TERMS & CONDITIONS ==================

@api_router.get("/terms")
async def get_all_terms(request: Request, category: Optional[str] = None):
    await get_current_user(request)
    
    query: Dict[str, Any] = {}
    if category:
        # Iter 54: templates created before the category field existed are quotation templates
        query = {"$or": [{"category": category}, {"category": {"$in": [None, ""]}}, {"category": {"$exists": False}}]} if category == "quotation" else {"category": category}
    terms = await db.terms_conditions.find(query).sort("version", -1).to_list(100)
    return [
        {
            "id": str(t["_id"]),
            "title": t["title"],
            "content": t["content"],
            "version": t["version"],
            "is_active": t.get("is_active", False),
            "language": t.get("language", "en"),
            "category": t.get("category", "quotation"),
            "created_by": t.get("created_by"),
            "created_by_name": t.get("created_by_name"),
            "created_at": t["created_at"],
            "updated_at": t.get("updated_at")
        }
        for t in terms
    ]

@api_router.get("/terms/active")
async def get_active_terms(language: str = "en", category: str = "quotation"):
    """Get the active terms & conditions for PDF generation"""
    terms = await db.terms_conditions.find_one({"is_active": True, "language": language, "category": category})
    if not terms:
        # Return default terms if none set
        return {
            "id": None,
            "title": "Standard Terms & Conditions",
            "content": """<ol>
<li>This quotation is valid for 30 days from the date of issue.</li>
<li>50% advance payment required to confirm the order.</li>
<li>Balance payment due upon installation completion.</li>
<li>Installation timeline: 7-14 working days after material delivery.</li>
<li>5-year warranty on installation workmanship.</li>
<li>Panel warranty as per manufacturer terms (typically 25 years).</li>
<li>Inverter warranty as per manufacturer terms.</li>
<li>All prices are subject to change without prior notice.</li>
</ol>""",
            "version": 0,
            "category": category,
            "language": language
        }
    return {
        "id": str(terms["_id"]),
        "title": terms["title"],
        "content": terms["content"],
        "version": terms["version"],
        "category": terms.get("category", "quotation"),
        "language": terms.get("language", "en")
    }

@api_router.get("/terms/{terms_id}")
async def get_terms_by_id(terms_id: str, request: Request):
    """Get a specific terms & conditions by ID — used when a project has a selected terms_id."""
    await get_current_user(request)
    try:
        oid = ObjectId(terms_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid terms id")
    terms = await db.terms_conditions.find_one({"_id": oid})
    if not terms:
        raise HTTPException(status_code=404, detail="Terms not found")
    return {
        "id": str(terms["_id"]),
        "title": terms["title"],
        "content": terms["content"],
        "version": terms["version"],
        "language": terms.get("language", "en"),
        "category": terms.get("category", "quotation")
    }

@api_router.post("/terms")
async def create_terms(terms_data: TermsConditionsCreate, request: Request):
    current_user = await require_role("admin", "manager")(request)
    
    # Get the next version number (scoped per language + category)
    latest = await db.terms_conditions.find_one(
        {"language": terms_data.language, "category": terms_data.category},
        sort=[("version", -1)]
    )
    next_version = (latest["version"] + 1) if latest else 1
    
    terms_doc = {
        "title": terms_data.title,
        "content": terms_data.content,
        "version": next_version,
        "is_active": False,
        "language": terms_data.language,
        "category": terms_data.category,
        "created_by": current_user["id"],
        "created_by_name": current_user["name"],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat()
    }
    
    result = await db.terms_conditions.insert_one(terms_doc)
    
    await create_audit_log(
        current_user["id"], current_user["name"], "create", "terms_conditions",
        str(result.inserted_id), None, {"title": terms_data.title, "version": next_version}
    )
    
    return {
        "id": str(result.inserted_id),
        "version": next_version,
        "message": "Terms created successfully"
    }

@api_router.put("/terms/{terms_id}")
async def update_terms(terms_id: str, updates: TermsConditionsUpdate, request: Request):
    current_user = await require_role("admin", "manager")(request)
    
    terms = await db.terms_conditions.find_one({"_id": ObjectId(terms_id)})
    if not terms:
        raise HTTPException(status_code=404, detail="Terms not found")
    
    update_data = {"updated_at": datetime.now(timezone.utc).isoformat()}
    
    if updates.title is not None:
        update_data["title"] = updates.title
    if updates.content is not None:
        update_data["content"] = updates.content
    if updates.language is not None:
        update_data["language"] = updates.language
    if updates.category is not None:
        update_data["category"] = updates.category
    
    # Handle activation
    if updates.is_active is True:
        # Deactivate all other terms for this language + category
        lang = updates.language or terms.get("language", "en")
        cat = updates.category or terms.get("category", "quotation")
        await db.terms_conditions.update_many(
            {"language": lang, "category": cat, "_id": {"$ne": ObjectId(terms_id)}},
            {"$set": {"is_active": False}}
        )
        update_data["is_active"] = True
    elif updates.is_active is False:
        update_data["is_active"] = False
    
    await db.terms_conditions.update_one(
        {"_id": ObjectId(terms_id)},
        {"$set": update_data}
    )
    
    await create_audit_log(
        current_user["id"], current_user["name"], "update", "terms_conditions",
        terms_id, {"is_active": terms.get("is_active")}, update_data
    )
    
    return {"message": "Terms updated successfully"}

@api_router.delete("/terms/{terms_id}")
async def delete_terms(terms_id: str, request: Request):
    current_user = await require_role("admin")(request)
    
    terms = await db.terms_conditions.find_one({"_id": ObjectId(terms_id)})
    if not terms:
        raise HTTPException(status_code=404, detail="Terms not found")
    
    await db.terms_conditions.delete_one({"_id": ObjectId(terms_id)})
    
    await create_audit_log(
        current_user["id"], current_user["name"], "delete", "terms_conditions", terms_id
    )
    
    return {"message": "Terms deleted successfully"}

# ================== GOOGLE DRIVE SETTINGS ==================

@api_router.get("/drive/settings")
async def get_drive_settings(request: Request):
    await get_current_user(request)
    settings = await db.drive_settings.find_one({}, {"_id": 0})
    if not settings:
        return {"folder_name": "", "folder_link": ""}
    return {"folder_name": settings.get("folder_name", ""), "folder_link": settings.get("folder_link", "")}

@api_router.put("/drive/settings")
async def update_drive_settings(request: Request):
    await require_role("admin", "manager")(request)
    body = await request.json()
    folder_name = body.get("folder_name", "").strip()
    folder_link = body.get("folder_link", "").strip()
    await db.drive_settings.update_one(
        {},
        {"$set": {"folder_name": folder_name, "folder_link": folder_link, "updated_at": datetime.now(timezone.utc).isoformat()}},
        upsert=True
    )
    return {"folder_name": folder_name, "folder_link": folder_link}

@api_router.post("/upload/site-image")
async def upload_site_image(request: Request, file: UploadFile = File(...)):
    await get_current_user(request)
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="Only image files are allowed")
    contents = await file.read()
    if len(contents) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File size must be under 10MB")
    ext = file.filename.split(".")[-1] if "." in file.filename else "png"
    path = f"{APP_NAME}/site-images/{uuid.uuid4()}.{ext}"
    try:
        result = put_object(path, contents, file.content_type or "image/png")
        return {"storage_path": result["path"], "filename": file.filename, "size": result.get("size", len(contents))}
    except Exception as e:
        logger.error(f"Site image upload failed: {e}")
        raise HTTPException(status_code=500, detail="Image upload failed")

# ================== INVENTORY CATEGORIES ==================

@api_router.get("/inventory/categories")
async def get_inventory_categories(request: Request):
    await get_current_user(request)
    categories = await db.inventory_categories.find().to_list(100)
    return [
        {"id": str(c["_id"]), "name": c["name"], "slug": c["slug"], "description": c.get("description", "")}
        for c in categories
    ]

@api_router.post("/inventory/categories")
async def create_inventory_category(cat: InventoryCategoryCreate, request: Request):
    current_user = await require_role("admin", "manager")(request)
    existing = await db.inventory_categories.find_one({"slug": cat.slug})
    if existing:
        raise HTTPException(status_code=400, detail="Category slug already exists")
    result = await db.inventory_categories.insert_one({
        "name": cat.name, "slug": cat.slug, "description": cat.description or "",
        "created_at": datetime.now(timezone.utc).isoformat()
    })
    return {"id": str(result.inserted_id), "message": "Category created"}

@api_router.delete("/inventory/categories/{cat_id}")
async def delete_inventory_category(cat_id: str, request: Request):
    current_user = await require_role("admin")(request)
    cat = await db.inventory_categories.find_one({"_id": ObjectId(cat_id)})
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found")
    items_count = await db.inventory_items.count_documents({"category": cat["slug"]})
    if items_count > 0:
        raise HTTPException(status_code=400, detail=f"Cannot delete category with {items_count} items")
    await db.inventory_categories.delete_one({"_id": ObjectId(cat_id)})
    return {"message": "Category deleted"}

# ================== FILE UPLOAD ==================

_PHOTO_PATH = re.compile(rf"^{re.escape(APP_NAME)}/images/[\w\-]+\.(png|jpe?g|webp|gif|heic|heif)$", re.I)


def _clean_photo_paths(paths) -> list:
    """Only pictures uploaded through /upload/image, at most 8, no duplicates."""
    out = []
    for p in paths or []:
        if isinstance(p, str) and _PHOTO_PATH.match(p) and p not in out:
            out.append(p)
    return out[:8]

@api_router.post("/upload/image")
async def upload_image(request: Request, file: UploadFile = File(...)):
    current_user = await get_current_user(request)
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="Only image files are allowed")
    contents = await file.read()
    if len(contents) > 5 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File size must be under 5MB")
    ext = file.filename.split(".")[-1] if "." in file.filename else "png"
    path = f"{APP_NAME}/images/{uuid.uuid4()}.{ext}"
    try:
        result = put_object(path, contents, file.content_type or "image/png")
        return {"storage_path": result["path"], "size": result.get("size", len(contents))}
    except Exception as e:
        logger.error(f"Upload failed: {e}")
        raise HTTPException(status_code=500, detail="Image upload failed")

@api_router.post("/upload/media")
async def upload_media(request: Request, file: UploadFile = File(...)):
    """Upload photos or videos for project completion"""
    current_user = await get_current_user(request)
    allowed_prefixes = ["image/", "video/"]
    if not file.content_type or not any(file.content_type.startswith(t) for t in allowed_prefixes):
        raise HTTPException(status_code=400, detail="Only image and video files are allowed")
    contents = await file.read()
    if len(contents) > 50 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File size must be under 50MB")
    ext = file.filename.split(".")[-1] if "." in file.filename else "bin"
    media_type = "images" if file.content_type.startswith("image/") else "videos"
    path = f"{APP_NAME}/completion/{media_type}/{uuid.uuid4()}.{ext}"
    try:
        result = put_object(path, contents, file.content_type)
        return {
            "storage_path": result["path"],
            "media_type": media_type,
            "filename": file.filename,
            "content_type": file.content_type,
            "size": result.get("size", len(contents))
        }
    except Exception as e:
        logger.error(f"Media upload failed: {e}")
        raise HTTPException(status_code=500, detail="Media upload failed")

DOC_TYPES = {"application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg", "image/webp": "webp",
             "application/msword": "doc", "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx"}

@api_router.post("/upload/document")
async def upload_document(request: Request, file: UploadFile = File(...)):
    """PDF, Word or a picture (quotes from vendors, resumes, trademark certificates, loan papers) — up to 10 MB."""
    await get_current_user(request)
    ext = DOC_TYPES.get((file.content_type or "").split(";")[0].strip().lower())
    if not ext:
        raise HTTPException(status_code=400, detail="Attach a PDF, a Word file or a picture")
    contents = await file.read()
    if len(contents) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File size must be under 10MB")
    path = f"{APP_NAME}/documents/{uuid.uuid4()}.{ext}"
    try:
        result = put_object(path, contents, file.content_type)
        return {"storage_path": result["path"], "filename": file.filename, "content_type": file.content_type, "size": len(contents)}
    except Exception as e:
        logger.error(f"Document upload failed: {e}")
        raise HTTPException(status_code=500, detail="Upload failed")

def _publicly_servable(path: str) -> bool:
    """/files is open (photos in the public gallery and QR links use it), so it must never hand out what is kept next
    to the uploads: hidden folders such as .keys (the vault master key), the .meta content-type notes, and the
    audit-log archives (downloaded through their own admin/manager route)."""
    parts = [p for p in str(path or "").replace("\\", "/").split("/") if p]
    if not parts or any(p.startswith(".") for p in parts) or parts[-1].endswith(".meta"):
        return False
    return "log-archives" not in parts


@api_router.get("/files/{path:path}")
async def serve_file(path: str, request: Request):
    if not _publicly_servable(path):
        raise HTTPException(status_code=404, detail="File not found")
    try:
        data, content_type = get_object(path)
        return Response(content=data, media_type=content_type)
    except Exception:
        raise HTTPException(status_code=404, detail="File not found")

# ================== MARGIN UPDATE ==================

@api_router.put("/projects/{project_id}/margin")
async def update_project_margin(project_id: str, request: Request):
    current_user = await require_role("admin", "manager")(request)
    body = await request.json()
    item_margins = body.get("item_margins", [])
    
    if not item_margins:
        raise HTTPException(status_code=400, detail="No margin updates provided")
    
    project = await db.projects.find_one({"_id": ObjectId(project_id)})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    selected_items = project.get("selected_items", [])
    
    for margin_update in item_margins:
        idx = margin_update.get("index")
        pct = margin_update.get("margin_percentage", 0)
        if idx is not None and 0 <= idx < len(selected_items):
            selected_items[idx]["margin_percentage"] = float(pct)
    
    manual_costs = project.get("manual_costs", [])
    new_estimation = await build_cost_estimation(selected_items, manual_costs, project.get("custom_fields"))
    
    await db.projects.update_one(
        {"_id": ObjectId(project_id)},
        {"$set": {
            "selected_items": selected_items,
            "cost_estimation": new_estimation,
            "margin_added_by": current_user["name"],
            "updated_at": datetime.now(timezone.utc).isoformat()
        }}
    )
    
    await create_audit_log(
        current_user["id"], current_user["name"], "update", "project_margin",
        project_id, None, {"item_margins": item_margins}
    )
    
    return {"message": "Margins updated", "cost_estimation": new_estimation, "selected_items": selected_items}

# ================== INVENTORY MANAGEMENT ==================

@api_router.get("/inventory/items")
async def get_inventory_items(
    request: Request, 
    category: Optional[str] = None,
    low_stock: bool = False,
    location_id: Optional[str] = None
):
    user = await get_current_user(request)
    
    query = {}
    if category:
        query["category"] = category
    loc_filter = location_scope_filter(user, location_id)
    if loc_filter:
        query.update(loc_filter)
    
    items = await db.inventory_items.find(query).to_list(500)
    
    result = []
    for item in items:
        item_data = {
            "id": str(item["_id"]),
            "name": item["name"],
            "sku_code": item["sku_code"],
            "category": item["category"],
            "location_id": item.get("location_id"),
            "addon_group": item.get("addon_group"),
            "specs": item.get("specs", {}),
            "zone": item.get("zone", ""),
            "aisle": item.get("aisle", ""),
            "shelf": item.get("shelf", ""),
            "rack": item.get("rack", ""),
            "bin_location": item.get("bin_location", ""),
            "quantity": item["quantity"],
            "unit_price": item["unit_price"],
            "supplier": item.get("supplier"),
            "gst_percentage": item.get("gst_percentage"),
            "hsn_code": item.get("hsn_code"),
            "reorder_level": item.get("reorder_level", 10),
            "image_url": item.get("image_url"),
            "photos": item.get("photos") or [],
            "margin_pct": item.get("margin_pct"),
            "active": item.get("active", True),
            "qc_checklist": item.get("qc_checklist", []),
            "procurement_date": item.get("procurement_date"),
            "created_at": item["created_at"],
            "updated_at": item.get("updated_at")
        }
        
        if item["quantity"] <= item.get("reorder_level", 10):
            item_data["low_stock_alert"] = True
        
        if low_stock and not item_data.get("low_stock_alert"):
            continue
            
        result.append(item_data)
    
    return result

@api_router.get("/inventory/items/{item_id}")
async def get_inventory_item(item_id: str, request: Request):
    await get_current_user(request)
    
    item = await db.inventory_items.find_one({"_id": ObjectId(item_id)})
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    
    # Get transaction history
    transactions = await db.inventory_transactions.find(
        {"item_id": item_id}
    ).sort("timestamp", -1).limit(50).to_list(50)
    
    return {
        "id": str(item["_id"]),
        "name": item.get("name") or "",
        "sku_code": item.get("sku_code"),
        "category": item.get("category") or "other",
        "location_id": item.get("location_id"),
        "addon_group": item.get("addon_group"),
        "specs": item.get("specs", {}),
        "zone": item.get("zone", ""),
        "aisle": item.get("aisle", ""),
        "shelf": item.get("shelf", ""),
        "rack": item.get("rack", ""),
        "bin_location": item.get("bin_location", ""),
        "quantity": item.get("quantity", 0),
        "unit_price": item.get("unit_price", 0),
        "supplier": item.get("supplier"),
        "gst_percentage": item.get("gst_percentage"),
        "hsn_code": item.get("hsn_code"),
        "reorder_level": item.get("reorder_level", 10),
        "image_url": item.get("image_url"),
        "photos": item.get("photos") or [],
        "margin_pct": item.get("margin_pct"),
        "active": item.get("active", True),
        "qc_checklist": item.get("qc_checklist", []),
        "procurement_date": item.get("procurement_date"),
        "created_at": item.get("created_at"),
        "updated_at": item.get("updated_at"),
        "transactions": [
            {
                "id": str(t["_id"]),
                # bulk imports used to save transaction_type / performed_by_name — read both shapes
                "type": t.get("type") or t.get("transaction_type") or "adjustment",
                "quantity": t.get("quantity", 0),
                "project_id": t.get("project_id"),
                "notes": t.get("notes"),
                "user_name": t.get("user_name") or t.get("performed_by_name"),
                "timestamp": t.get("timestamp") or t.get("created_at")
            }
            for t in transactions
        ]
    }

async def _valid_brand_id(brand_id: Optional[str]) -> Optional[str]:
    """'' / None → no brand; otherwise the brand must exist."""
    if not brand_id:
        return None
    if not ObjectId.is_valid(brand_id) or not await db.brands.find_one({"_id": ObjectId(brand_id)}, {"_id": 1}):
        raise HTTPException(status_code=400, detail="Brand not found")
    return brand_id

@api_router.post("/inventory/items")
async def create_inventory_item(item: InventoryItemCreate, request: Request):
    current_user = await require_role("admin", "manager")(request)
    
    existing = await db.inventory_items.find_one({"sku_code": item.sku_code})
    if existing:
        raise HTTPException(status_code=400, detail="SKU code already exists")
    
    item_doc = {
        "name": item.name,
        "sku_code": item.sku_code,
        "category": item.category,
        "zone": item.zone or "",
        "aisle": item.aisle or "",
        "shelf": item.shelf or "",
        "rack": item.rack or "",
        "bin_location": item.bin_location or "",
        "quantity": item.quantity,
        "unit_price": item.unit_price,
        "supplier": item.supplier,
        "gst_percentage": item.gst_percentage,
        "hsn_code": item.hsn_code,
        "reorder_level": item.reorder_level,
        "image_url": item.image_url,
        "photos": _clean_photo_paths(item.photos),
        "margin_pct": item.margin_pct,
        "active": item.active,
        "qc_checklist": item.qc_checklist,
        "procurement_date": item.procurement_date,
        "location_id": item.location_id or None,
        "addon_group": item.addon_group,
        "specs": item.specs or {},
        "brand_id": await _valid_brand_id(item.brand_id),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat()
    }
    
    result = await db.inventory_items.insert_one(item_doc)
    
    # Create initial stock transaction
    await db.inventory_transactions.insert_one({
        "item_id": str(result.inserted_id),
        "type": "initial_stock",
        "quantity": item.quantity,
        "user_id": current_user["id"],
        "user_name": current_user["name"],
        "notes": "Initial stock entry",
        "timestamp": datetime.now(timezone.utc).isoformat()
    })
    
    await create_audit_log(
        current_user["id"], current_user["name"], "create", "inventory_item",
        str(result.inserted_id), None, item_doc
    )
    
    return {"id": str(result.inserted_id), "message": "Item created successfully"}

@api_router.put("/inventory/items/{item_id}")
async def update_inventory_item(item_id: str, updates: InventoryItemUpdate, request: Request):
    current_user = await require_role("admin", "manager")(request)
    
    item = await db.inventory_items.find_one({"_id": ObjectId(item_id)})
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    
    old_data = {k: item.get(k) for k in ["quantity", "unit_price"]}
    update_data = {"updated_at": datetime.now(timezone.utc).isoformat()}
    
    if updates.name is not None:
        update_data["name"] = updates.name
    if updates.zone is not None:
        update_data["zone"] = updates.zone
    if updates.aisle is not None:
        update_data["aisle"] = updates.aisle
    if updates.shelf is not None:
        update_data["shelf"] = updates.shelf
    if updates.rack is not None:
        update_data["rack"] = updates.rack
    if updates.bin_location is not None:
        update_data["bin_location"] = updates.bin_location
    if updates.image_url is not None:
        update_data["image_url"] = updates.image_url
    if updates.photos is not None:
        update_data["photos"] = _clean_photo_paths(updates.photos)
    if updates.category is not None:
        update_data["category"] = updates.category
    if updates.location_id is not None:
        update_data["location_id"] = updates.location_id or None
    if updates.addon_group is not None:
        update_data["addon_group"] = updates.addon_group
    if updates.specs is not None:
        update_data["specs"] = updates.specs
    if updates.brand_id is not None:
        update_data["brand_id"] = await _valid_brand_id(updates.brand_id)
    if updates.unit_price is not None:
        update_data["unit_price"] = updates.unit_price
    if updates.supplier is not None:
        update_data["supplier"] = updates.supplier
    if updates.gst_percentage is not None:
        update_data["gst_percentage"] = updates.gst_percentage
    if updates.hsn_code is not None:
        update_data["hsn_code"] = updates.hsn_code or None
    if updates.reorder_level is not None:
        update_data["reorder_level"] = updates.reorder_level
    if updates.margin_pct is not None:
        update_data["margin_pct"] = updates.margin_pct
    if updates.active is not None:
        update_data["active"] = updates.active
    if updates.qc_checklist is not None:
        update_data["qc_checklist"] = updates.qc_checklist
    if updates.procurement_date is not None:
        update_data["procurement_date"] = updates.procurement_date
    
    # Handle quantity adjustment
    if updates.quantity is not None and updates.quantity != item["quantity"]:
        quantity_diff = updates.quantity - item["quantity"]
        update_data["quantity"] = updates.quantity
        
        # Record transaction
        await db.inventory_transactions.insert_one({
            "item_id": item_id,
            "type": "adjustment",
            "quantity": quantity_diff,
            "user_id": current_user["id"],
            "user_name": current_user["name"],
            "notes": "Manual stock adjustment",
            "timestamp": datetime.now(timezone.utc).isoformat()
        })
    
    await db.inventory_items.update_one(
        {"_id": ObjectId(item_id)},
        {"$set": update_data}
    )
    
    await create_audit_log(
        current_user["id"], current_user["name"], "update", "inventory_item",
        item_id, old_data, update_data
    )
    
    updated = await db.inventory_items.find_one({"_id": ObjectId(item_id)})
    updated["id"] = str(updated.pop("_id"))
    return {"message": "Item updated successfully", **updated}

@api_router.delete("/inventory/items/{item_id}")
async def delete_inventory_item(item_id: str, request: Request):
    current_user = await require_role("admin")(request)
    
    item = await db.inventory_items.find_one({"_id": ObjectId(item_id)})
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    
    await db.inventory_items.delete_one({"_id": ObjectId(item_id)})
    await db.inventory_transactions.delete_many({"item_id": item_id})
    
    await create_audit_log(
        current_user["id"], current_user["name"], "delete", "inventory_item", item_id
    )
    
    return {"message": "Item deleted successfully"}

# ===================== INVENTORY: IMPORT / EXPORT =====================

INVENTORY_EXPORT_COLUMNS = [
    "name", "sku_code", "category", "quantity", "unit_price", "reorder_level",
    "supplier", "gst_percentage", "hsn_code", "margin_pct", "zone", "aisle", "shelf", "rack",
    "bin_location", "procurement_date", "active",
]

@api_router.get("/inventory/template")
async def inventory_import_template(request: Request):
    """Download a blank XLSX template with the required columns."""
    await require_role("admin", "manager")(request)
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from io import BytesIO

    wb = Workbook(); ws = wb.active; ws.title = "Inventory Template"
    headers = INVENTORY_EXPORT_COLUMNS
    ws.append(headers)
    header_fill = PatternFill("solid", fgColor="10B981")
    bold_white = Font(bold=True, color="FFFFFF")
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = bold_white; cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.append([
        "Solar Panel 540W Mono", "SP-540-MONO", "Panels", 50, 11500, 5,
        "ABC Solar Co", 18.0, "85414011", 12.5, "A", "1", "S2", "R3", "B4",
        "2026-01-15", True
    ])
    ws.append([])
    ws.append(["NOTE:", "sku_code must be unique. quantity/unit_price/reorder_level/gst_percentage/margin_pct are numeric. active is TRUE/FALSE. procurement_date is YYYY-MM-DD."])
    for col in ws.columns:
        max_len = max((len(str(c.value)) for c in col if c.value), default=12)
        ws.column_dimensions[col[0].column_letter].width = min(max(max_len + 2, 12), 35)
    buf = BytesIO(); wb.save(buf); buf.seek(0)
    return StreamingResponse(buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="inventory_import_template.xlsx"'})


from inventory_import import (
    build_column_mapping, read_spreadsheet, validate_rows, REQUIRED_CANONICAL,
)


async def _load_import_file(file: UploadFile, column_map_json: Optional[str]):
    """Shared by preview + commit. Returns either a 'needs_mapping' dict or (df, mapping, clean_rows, error_rows)."""
    if not file.filename:
        raise HTTPException(status_code=400, detail="No file uploaded")
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="This file could not be read. Save it as .xlsx or .csv and try again.")
    if len(raw) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File too large (max 10MB)")
    if not file.filename.lower().endswith((".csv", ".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="This file could not be read. Save it as .xlsx or .csv and try again.")
    try:
        df, raw_columns = read_spreadsheet(raw, file.filename)
    except Exception:
        raise HTTPException(status_code=400, detail="This file could not be read. Save it as .xlsx or .csv and try again.")
    if df.empty:
        raise HTTPException(status_code=400, detail="File has no rows")

    overrides = json.loads(column_map_json) if column_map_json else None
    mapping = build_column_mapping(raw_columns, overrides)
    unmapped_required = [c for c in REQUIRED_CANONICAL if not mapping.get(c)]
    if unmapped_required:
        return {
            "status": "needs_mapping",
            "detected_columns": raw_columns,
            "column_mapping": mapping,
            "unmapped_required": unmapped_required,
            "sample_rows": df.head(5).fillna("").astype(str).to_dict(orient="records"),
            "total_rows": int(len(df)),
        }
    clean_rows, error_rows = validate_rows(df, mapping)
    return df, mapping, clean_rows, error_rows


@api_router.post("/inventory/import/preview")
async def inventory_import_preview(request: Request, file: UploadFile = File(...), column_map: Optional[str] = Form(None)):
    """Parse + validate only — never writes to the database. Shows the first 20 rows with a per-row status."""
    await require_role("admin", "manager")(request)
    result = await _load_import_file(file, column_map)
    if isinstance(result, dict):
        return result
    df, mapping, clean_rows, error_rows = result

    existing_skus = set()
    if clean_rows:
        docs = await db.inventory_items.find({"sku_code": {"$in": [r["sku_code"] for r in clean_rows]}}, {"sku_code": 1}).to_list(5000)
        existing_skus = {d["sku_code"] for d in docs}

    preview_rows = []
    for r in clean_rows[:20]:
        will_update = r["sku_code"] in existing_skus
        preview_rows.append({**r, "status": "will_update" if will_update else "will_create", "reason": None})
    for e in error_rows[:20 - len(preview_rows)] if len(preview_rows) < 20 else []:
        preview_rows.append({"row": e["row"], "status": "will_skip", "reason": e["error"]})

    will_create = sum(1 for r in clean_rows if r["sku_code"] not in existing_skus)
    will_update = sum(1 for r in clean_rows if r["sku_code"] in existing_skus)
    return {
        "status": "ready",
        "column_mapping": mapping,
        "total_rows": int(len(df)),
        "preview_rows": preview_rows,
        "summary": {"will_create": will_create, "will_update": will_update, "will_skip": len(error_rows)},
        "errors": error_rows,
    }


@api_router.post("/inventory/import")
async def inventory_import(request: Request, file: UploadFile = File(...),
                            dry_run: Optional[str] = Form(None), column_map: Optional[str] = Form(None)):
    """Bulk import inventory items from XLSX/CSV. Existing SKUs are updated; new SKUs are created."""
    current_user = await require_role("admin", "manager")(request)
    result = await _load_import_file(file, column_map)
    if isinstance(result, dict):
        return result
    df, mapping, clean_rows, error_rows = result
    is_dry_run = str(dry_run).strip().lower() in ("true", "1", "yes")

    created, updated = 0, 0
    now_iso = datetime.now(timezone.utc).isoformat()
    for r in clean_rows:
        sku = r["sku_code"]
        doc = {k: v for k, v in r.items() if k != "row"}
        doc["updated_at"] = now_iso
        if is_dry_run:
            existing = await db.inventory_items.find_one({"sku_code": sku}, {"_id": 1})
            updated += 1 if existing else 0
            created += 0 if existing else 1
            continue
        existing = await db.inventory_items.find_one({"sku_code": sku})
        if existing:
            await db.inventory_items.update_one({"_id": existing["_id"]}, {"$set": doc})
            updated += 1
        else:
            doc["created_at"] = now_iso
            doc["qc_checklist"] = []
            res = await db.inventory_items.insert_one(doc)
            await db.inventory_transactions.insert_one({
                "item_id": str(res.inserted_id),
                "type": "initial_stock",
                "quantity": doc["quantity"],
                "previous_quantity": 0,
                "new_quantity": doc["quantity"],
                "user_id": current_user["id"],
                "user_name": current_user["name"],
                "notes": "Bulk import",
                "timestamp": now_iso,
            })
            created += 1

    if not is_dry_run:
        await create_audit_log(current_user["id"], current_user["name"], "import", "inventory_item",
                               f"created={created} updated={updated} errors={len(error_rows)}")
    verb = "Would import" if is_dry_run else "Imported"
    return {"status": "done", "dry_run": is_dry_run, "created": created, "updated": updated, "errors": error_rows,
            "total_rows": int(len(df)),
            "message": f"{verb} {created} new and {'would update' if is_dry_run else 'updated'} {updated} existing item(s)"
                        + (f" — {len(error_rows)} row(s) skipped" if error_rows else "")}


@api_router.get("/inventory/export")
async def inventory_export(request: Request, format: str = "xlsx"):
    """Export full inventory as XLSX or PDF."""
    await require_role("admin", "manager", "staff")(request)
    items = await db.inventory_items.find({}).to_list(5000)

    fmt = (format or "xlsx").lower()
    from io import BytesIO

    if fmt == "xlsx":
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment
        wb = Workbook(); ws = wb.active; ws.title = "Inventory"
        headers = INVENTORY_EXPORT_COLUMNS
        ws.append(headers)
        header_fill = PatternFill("solid", fgColor="10B981")
        bold_white = Font(bold=True, color="FFFFFF")
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.font = bold_white; cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center", vertical="center")
        for item in items:
            row_vals = []
            for c in headers:
                v = item.get(c, "")
                if isinstance(v, bool):
                    row_vals.append("TRUE" if v else "FALSE")
                else:
                    row_vals.append(v)
            ws.append(row_vals)
        for col in ws.columns:
            max_len = max((len(str(c.value)) for c in col if c.value is not None), default=10)
            ws.column_dimensions[col[0].column_letter].width = min(max(max_len + 2, 10), 35)
        buf = BytesIO(); wb.save(buf); buf.seek(0)
        return StreamingResponse(buf,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="inventory_{datetime.now(timezone.utc).date()}.xlsx"'})

    if fmt == "pdf":
        try:
            from reportlab.lib.pagesizes import A4, landscape
            from reportlab.lib import colors
            from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
            from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
        except ImportError:
            raise HTTPException(status_code=500, detail="reportlab not installed on backend")

        buf = BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=12, rightMargin=12, topMargin=14, bottomMargin=14)
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle('title', parent=styles['Heading1'], fontSize=14, textColor=colors.HexColor('#0F172A'))
        sub_style = ParagraphStyle('sub', parent=styles['Normal'], fontSize=8, textColor=colors.HexColor('#64748B'))
        story = [
            Paragraph("Sensoper - Inventory Export", title_style),
            Paragraph(f"Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} - {len(items)} items", sub_style),
            Spacer(1, 6),
        ]
        cols = ["SKU", "Name", "Category", "Qty", "Unit Price", "Reorder", "Supplier", "Zone", "Active"]
        data = [cols]
        for it in items:
            data.append([
                str(it.get("sku_code", ""))[:24],
                str(it.get("name", ""))[:38],
                str(it.get("category", ""))[:18],
                str(it.get("quantity", "")),
                f'Rs.{it.get("unit_price", 0):,.0f}',
                str(it.get("reorder_level", "")),
                str(it.get("supplier", ""))[:18],
                str(it.get("zone", ""))[:8],
                "Yes" if it.get("active") else "No",
            ])
        tbl = Table(data, repeatRows=1)
        tbl.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#10B981')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 9),
            ('FONT', (0, 1), (-1, -1), 'Helvetica', 8),
            ('GRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#CBD5E1')),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')]),
            ('ALIGN', (3, 1), (5, -1), 'RIGHT'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), 4),
            ('RIGHTPADDING', (0, 0), (-1, -1), 4),
        ]))
        story.append(tbl)
        doc.build(story); buf.seek(0)
        return StreamingResponse(buf, media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="inventory_{datetime.now(timezone.utc).date()}.pdf"'})

    raise HTTPException(status_code=400, detail="format must be 'xlsx' or 'pdf'")


@api_router.get("/inventory/alerts")
async def get_inventory_alerts(request: Request, location_id: Optional[str] = None):
    """Get all low stock alerts"""
    user = await get_current_user(request)
    
    # Use aggregation to find items below reorder level
    match_stage = {"$expr": {"$lte": ["$quantity", "$reorder_level"]}}
    loc_filter = location_scope_filter(user, location_id)
    if loc_filter:
        match_stage = {"$and": [match_stage, loc_filter]}
    pipeline = [{"$match": match_stage}]
    
    items = await db.inventory_items.aggregate(pipeline).to_list(100)
    
    return [
        {
            "id": str(item["_id"]),
            "name": item["name"],
            "sku_code": item["sku_code"],
            "category": item["category"],
            "zone": item.get("zone", ""),
            "location_id": item.get("location_id"),
            "quantity": item["quantity"],
            "reorder_level": item.get("reorder_level", 10)
        }
        for item in items
    ]

# ================== MATERIAL KITS (Solution Kits) ==================

def _serialize_kit(k):
    return {
        "id": str(k["_id"]),
        "name": k.get("name"),
        "category": k.get("category") or k.get("system_type"),
        "system_type": k.get("system_type"),
        "capacity_kw": k.get("capacity_kw", 0),
        "capacity_min_kw": k.get("capacity_min_kw"),
        "capacity_max_kw": k.get("capacity_max_kw"),
        "size_value": k.get("size_value"),
        "description": k.get("description"),
        "lines": k.get("lines", []),
        "active": k.get("active", True),
        "created_at": k.get("created_at"),
        "updated_at": k.get("updated_at"),
    }

async def _attach_kit_slab_prices(kits: list) -> list:
    """Iter 59 — package price from pricing_slabs: system kits by capacity_kw, product kits by size_value."""
    from pricing_slabs import price_for  # noqa: E402
    cats = {k.get("category") for k in kits if k.get("category")}
    docs = {d["category"]: d async for d in db.pricing_slabs.find({"category": {"$in": list(cats)}, "active": {"$ne": False}})} if cats else {}
    for k in kits:
        size = k.get("size_value") if k.get("size_value") not in (None, 0) else k.get("capacity_kw")
        k["slab_price"] = price_for(docs.get(k.get("category")), float(size or 0))
    return kits

@api_router.get("/material-kits")
async def list_material_kits(request: Request, system_type: Optional[str] = None, capacity_kw: Optional[float] = None, category: Optional[str] = None):
    await get_current_user(request)
    query = {"active": True}
    if system_type:
        query["system_type"] = system_type
    if category:
        query["category"] = category
    kits = await db.material_kits.find(query).sort("capacity_kw", 1).to_list(500)
    result = await _attach_kit_slab_prices([_serialize_kit(k) for k in kits])
    # If a capacity_kw is specified, order by proximity so first item is best-match
    if capacity_kw is not None:
        result.sort(key=lambda r: abs(float(r.get("capacity_kw") or 0) - float(capacity_kw)))
    return result

@api_router.get("/material-kits/match")
async def match_material_kit(request: Request, system_type: str, capacity_kw: float):
    """Return the best-matching kit for a given system_type + capacity.
    Preference: capacity within [min,max], else closest capacity_kw."""
    await get_current_user(request)
    kits = await db.material_kits.find({"system_type": system_type, "active": True}).to_list(500)
    if not kits:
        return {"match": None, "candidates": []}
    # Range match first
    within = [k for k in kits
              if (k.get("capacity_min_kw") is not None and k.get("capacity_max_kw") is not None
                  and float(k["capacity_min_kw"]) <= capacity_kw <= float(k["capacity_max_kw"]))]
    if within:
        best = min(within, key=lambda k: abs(float(k.get("capacity_kw") or 0) - capacity_kw))
    else:
        best = min(kits, key=lambda k: abs(float(k.get("capacity_kw") or 0) - capacity_kw))
    return {"match": _serialize_kit(best), "candidates": [_serialize_kit(k) for k in kits]}

@api_router.get("/material-kits/{kit_id}")
async def get_material_kit(kit_id: str, request: Request):
    await get_current_user(request)
    kit = await db.material_kits.find_one({"_id": ObjectId(kit_id)})
    if not kit:
        raise HTTPException(status_code=404, detail="Kit not found")
    return (await _attach_kit_slab_prices([_serialize_kit(kit)]))[0]

@api_router.post("/material-kits")
async def create_material_kit(kit: MaterialKitCreate, request: Request):
    current_user = await require_role("admin", "manager")(request)
    doc = kit.model_dump()
    doc["category"], doc["system_type"] = await _resolve_kit_category(db, kit.category, kit.system_type)
    doc["created_at"] = datetime.now(timezone.utc).isoformat()
    doc["updated_at"] = doc["created_at"]
    doc["created_by"] = current_user["id"]
    result = await db.material_kits.insert_one(doc)
    return {"id": str(result.inserted_id), "message": "Kit created"}

@api_router.put("/material-kits/{kit_id}")
async def update_material_kit(kit_id: str, updates: MaterialKitUpdate, request: Request):
    await require_role("admin", "manager")(request)
    kit = await db.material_kits.find_one({"_id": ObjectId(kit_id)})
    if not kit:
        raise HTTPException(status_code=404, detail="Kit not found")
    upd = {k: v for k, v in updates.model_dump(exclude_unset=True).items() if v is not None}
    if "category" in upd or "system_type" in upd:
        upd["category"], upd["system_type"] = await _resolve_kit_category(db, upd.get("category"), upd.get("system_type") or (kit.get("system_type") if "category" not in upd else None))
    upd["updated_at"] = datetime.now(timezone.utc).isoformat()
    await db.material_kits.update_one({"_id": ObjectId(kit_id)}, {"$set": upd})
    return {"message": "Kit updated"}

@api_router.delete("/material-kits/{kit_id}")
async def delete_material_kit(kit_id: str, request: Request):
    await require_role("admin", "manager")(request)
    res = await db.material_kits.delete_one({"_id": ObjectId(kit_id)})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Kit not found")
    return {"message": "Kit deleted"}

# ================== SOLAR CALCULATION ENGINE ==================

from calculators import (
    calculate_solution as _calc_solution,
    lookup_pincode as _lookup_pincode,
    compute_bill_from_slabs as _compute_bill,
    back_solve_units as _back_solve,
)
from calculators.seed_data import get_default_discoms, get_default_pincodes

# ═══════════ DIRECT SALES ROUTER (Iter 39 Change 1) ═══════════
from sales import create_router as _create_sales_router


async def _get_active_company_profile(location_id: Optional[str] = None):
    """Iter 43 Change 3b — a location-scoped profile (own GST/state) wins over the global active one."""
    if location_id:
        loc_profile = await db.company_profiles.find_one({"location_id": location_id, "is_active": True})
        if loc_profile:
            return loc_profile
    return await db.company_profiles.find_one({"is_active": True}) or {}


_sales_router = _create_sales_router(
    db=db, get_current_user=get_current_user, require_role=require_role,
    company_profile_fn=_get_active_company_profile, check_module_permission=check_module_permission,
)
api_router.include_router(_sales_router)

# ═══════════ EXCESS MATERIAL RECONCILIATION (Iter 42 Change 4) ═══════════
from reconciliation import create_router as _create_reconciliation_router
_reconciliation_router = _create_reconciliation_router(
    db=db, get_current_user=get_current_user, require_role=require_role,
    create_audit_log=create_audit_log,
)
api_router.include_router(_reconciliation_router)

# ═══════════ ASSETS & TOOLS (Iter 42 Change 6) ═══════════
from assets import create_router as _create_assets_router
_assets_router = _create_assets_router(
    db=db, get_current_user=get_current_user, require_role=require_role,
    create_audit_log=create_audit_log, check_module_permission=check_module_permission, put_object=put_object,
)
api_router.include_router(_assets_router)

# ═══════════ AMC — RECURRING REVENUE (Iter 42 Change 5) ═══════════
from amc import create_router as _create_amc_router
_amc_router = _create_amc_router(
    db=db, get_current_user=get_current_user, require_role=require_role,
    create_audit_log=create_audit_log, check_module_permission=check_module_permission,
)
api_router.include_router(_amc_router)
from amc_ops import create_router as _create_amc_ops_router  # noqa: E402
api_router.include_router(_create_amc_ops_router(db=db, get_current_user=get_current_user, require_role=require_role, create_audit_log=create_audit_log))
from amc_sales import create_router as _create_amc_sales_router, remove_joint_venture as _remove_joint_venture  # noqa: E402
_amc_sales_router = _create_amc_sales_router(db=db, get_current_user=get_current_user, require_role=require_role, create_audit_log=create_audit_log,
                                             role_ok=role_ok)
api_router.include_router(_amc_sales_router)
from live_sync import create_router as _create_live_sync_router  # noqa: E402
api_router.include_router(_create_live_sync_router(db, get_current_user))

# ═══════════ MULTI-LOCATION ACCESS CONTROL (Iter 42 Change 8) ═══════════
from locations import create_router as _create_locations_router, location_scope_filter, location_allowed
_locations_router = _create_locations_router(
    db=db, get_current_user=get_current_user, require_role=require_role,
    create_audit_log=create_audit_log,
)
api_router.include_router(_locations_router)

# ═══════════ CATALOGUE + FUEL MODEL (Iter 44 Phase 1 — Changes 6 & 7) ═══════════
from catalogue import attach as _attach_catalogue  # noqa: E402
_attach_catalogue(api_router, db, get_current_user)
from pricelist import create_router as _create_pricelist_router  # noqa: E402
api_router.include_router(_create_pricelist_router(db, get_current_user, require_role, create_audit_log))

# ═══════════ GST TAX INVOICE + PROFIT CALCULATOR (Iter 44 Batch A) ═══════════
from invoicing import create_router as _create_invoicing_router  # noqa: E402
_invoicing_router = _create_invoicing_router(db=db, get_current_user=get_current_user, create_audit_log=create_audit_log)
api_router.include_router(_invoicing_router)

# ═══════════ VENDORS / SUPPLIERS (Iter 44 Batch C) ═══════════
from vendors import create_router as _create_vendors_router  # noqa: E402
_vendors_router = _create_vendors_router(
    db=db, get_current_user=get_current_user, require_role=require_role, create_audit_log=create_audit_log,
)
api_router.include_router(_vendors_router)

# ═══════════ LABOUR & SUBCONTRACTOR / INTERNAL TEAMS (Iter 46 Change 1) ═══════════
from partners import create_router as _create_partners_router  # noqa: E402
_partners_router = _create_partners_router(
    db=db, get_current_user=get_current_user, require_role=require_role, create_audit_log=create_audit_log,
)
api_router.include_router(_partners_router)

# ═══════════ INTERNAL TEAMS (Iter 52 Task 5) ═══════════
from internal_teams import create_router as _create_teams_router  # noqa: E402
api_router.include_router(_create_teams_router(db=db, get_current_user=get_current_user, require_role=require_role, create_audit_log=create_audit_log))

# ═══════════ DAILY REPORTS + SITE DIARY ═══════════
from daily_reports import create_router as _create_daily_reports_router  # noqa: E402
from investors import create_router as _create_investors_router  # noqa: E402
api_router.include_router(_create_investors_router(db=db, get_current_user=get_current_user, require_role=require_role, create_audit_log=create_audit_log,
                                                   jwt_secret=JWT_SECRET, hash_password=hash_password, verify_password=verify_password))
api_router.include_router(_create_daily_reports_router(db=db, get_current_user=get_current_user, require_role=require_role, create_audit_log=create_audit_log,
                                                      has_option=has_option, report_required=daily_report_required))

# ================== SITE PHOTOS · GOOGLE DRIVE · SITE GPS ==================
from site_photos import create_router as _create_site_photos_router, normalise_for_save as _normalise_site_photos, summarise as _site_photos_summary  # noqa: E402
from google_drive import DriveSync as _DriveSync, create_router as _create_drive_router  # noqa: E402
from geo_location import create_router as _create_geo_location_router  # noqa: E402
_drive_sync = _DriveSync(db, get_object)
api_router.include_router(_create_site_photos_router(db, get_current_user, require_role, create_audit_log, put_object, APP_NAME, drive=_drive_sync))
api_router.include_router(_create_drive_router(db, get_current_user, require_role, create_audit_log, _drive_sync))
api_router.include_router(_create_geo_location_router(db, get_current_user, create_audit_log))

# ================== ATTENDANCE · ORG STRUCTURE · CUSTOMER DASHBOARD ==================
from attendance import create_router as _create_attendance_router  # noqa: E402
from org_structure import create_router as _create_org_router  # noqa: E402
from customer_portal import create_router as _create_portal_router  # noqa: E402
api_router.include_router(_create_attendance_router(db, get_current_user, require_role, create_audit_log))
api_router.include_router(_create_org_router(db, require_role))
# Oct 2026: brands & trademarks, purchase requests with vendor quotes, HR, loans, and the event calendar
from brands import create_router as _create_brands_router  # noqa: E402
from procurement import create_router as _create_procurement_router  # noqa: E402
from hr import create_router as _create_hr_router  # noqa: E402
from loans import create_router as _create_loans_router  # noqa: E402
from calendar_events import create_router as _create_calendar_router  # noqa: E402
_brands_router = _create_brands_router(db, get_current_user, require_role, create_audit_log, get_permissions)
_procurement_router = _create_procurement_router(db, get_current_user, require_role, create_audit_log, require_module, check_module_permission,
                                                 insert_purchase_order=lambda *a, **k: insert_purchase_order(*a, **k))
_hr_router = _create_hr_router(db, get_current_user, require_role, create_audit_log, hash_password, get_permissions, check_module_permission)
from ceo_report import create_router as _create_ceo_report_router  # noqa: E402
_ceo_report_router = _create_ceo_report_router(db, get_current_user, check_module_permission, lambda: _get_health_config())
_loans_router = _create_loans_router(db, get_current_user, require_role, create_audit_log, get_permissions, check_module_permission)
for _r in (_brands_router, _procurement_router, _hr_router, _loans_router, _ceo_report_router):
    api_router.include_router(_r)
# Nov 2026: payroll & benefits (salary, PF/ESI/PT/TDS, insurance, incentives, commission, payslips) and the staff help desk
from payroll import create_router as _create_payroll_router  # noqa: E402
from helpdesk import create_router as _create_helpdesk_router  # noqa: E402
_payroll_router = _create_payroll_router(db, get_current_user, create_audit_log, get_permissions, check_module_permission)
_helpdesk_router = _create_helpdesk_router(db, get_current_user, create_audit_log, check_module_permission)
api_router.include_router(_payroll_router)
api_router.include_router(_helpdesk_router)


async def _cal_amc(start, end, user):
    out = []
    async for v in db.amc_service_visits.find({"status": "scheduled", "scheduled_date": {"$gte": start.isoformat(), "$lte": end.isoformat()}}):
        c = await db.amc_contracts.find_one({"_id": ObjectId(v["contract_id"])}, {"customer_name": 1, "contract_number": 1}) if ObjectId.is_valid(v.get("contract_id") or "") else None
        out.append({"date": v["scheduled_date"][:10], "title": f"AMC visit: {(c or {}).get('customer_name', '')}", "detail": " · ".join(x for x in ((c or {}).get("contract_number"), v.get("technician_name")) if x),
                    "source": "amc", "link": "/dashboard/amc?tab=contracts", "id": f"amcv-{v['_id']}"})
    return out


async def _cal_projects(start, end, user):
    out = []
    async for p in db.projects.find({"deleted_at": {"$exists": False}, "status": {"$in": ["approved", "submitted", "draft"]},
                                     "installation_date": {"$gte": start.isoformat(), "$lte": end.isoformat() + "T23:59"}},
                                    {"installation_date": 1, "customer.name": 1, "reference_number": 1}):
        out.append({"date": str(p["installation_date"])[:10], "title": f"Installation: {(p.get('customer') or {}).get('name', '')}", "detail": p.get("reference_number"),
                    "source": "projects", "link": f"/dashboard/projects/{p['_id']}", "id": f"inst-{p['_id']}"})
    crews = {str(x["_id"]): x.get("name") async for x in db.partners.find({}, {"name": 1})}
    refs = {}
    async for a in db.partner_assignments.find({"status": {"$nin": ["completed", "cancelled"]}, "expected_completion": {"$gte": start.isoformat(), "$lte": end.isoformat()}}):
        pid = a.get("project_id")
        if pid and pid not in refs and ObjectId.is_valid(pid):
            pr = await db.projects.find_one({"_id": ObjectId(pid)}, {"reference_number": 1, "customer.name": 1})
            refs[pid] = " · ".join(x for x in ((pr or {}).get("reference_number"), ((pr or {}).get("customer") or {}).get("name")) if x)
        out.append({"date": str(a["expected_completion"])[:10], "title": f"Crew work due: {crews.get(a.get('partner_id')) or 'subcontractor'}", "detail": refs.get(pid),
                    "source": "projects", "link": f"/dashboard/partners/{a.get('partner_id')}", "id": f"asg-{a['_id']}"})
    return out


async def _cal_hr(start, end, user):
    sees_hr = user["role"] == "admin" or await check_module_permission(user, "module_hr", "view")
    sees_exits = user["role"] == "admin" or (sees_hr and bool((await get_permissions(user["role"])).get("can_manage_exits")))
    return await _hr_router.calendar_items(start, end, user, sees_hr, sees_exits)


_calendar_router = _create_calendar_router(db, get_current_user, create_audit_log, get_permissions, check_module_permission, providers=[
    ("module_amc", _cal_amc), ("module_projects", _cal_projects), ("module_purchase_inbound", lambda s, e, u: _procurement_router.calendar_items(s, e)),
    ("module_brands", lambda s, e, u: _brands_router.calendar_items(s, e)), ("module_loans", lambda s, e, u: _loans_router.calendar_items(s, e)),
    ("", _cal_hr),
])
api_router.include_router(_calendar_router)
# AI agents (Nov 2026): API keys, the MCP server at /api/mcp and OAuth for Claude / ChatGPT connectors
import agents as _agents  # noqa: E402
_agents_router = _agents.create_router(db, get_current_user, require_role, create_audit_log, _user_out, get_permissions, lambda: app)
api_router.include_router(_agents_router)
app.include_router(_agents_router.root_router)
api_router.include_router(_create_portal_router(db, get_current_user, require_role, create_audit_log, JWT_SECRET))
from website import create_router as _create_website_router  # noqa: E402
# Public website (sensoper.in / shop.sensoper.in): leads, shop, pop-ups, and customer logins staff make for customers
api_router.include_router(_create_website_router(db, get_current_user, require_role, create_audit_log, JWT_SECRET, hash_password, verify_password,
                                                 get_permissions, check_module_permission, app_name=APP_NAME, get_object=get_object,
                                                 storage_path=_storage_path))

# ═══════════ LEADS (CRM) AND MATERIAL QUOTATIONS (Nov 2026) ═══════════
from crm import create_router as _create_crm_router  # noqa: E402
from material_quotes import create_router as _create_material_quotes_router  # noqa: E402
api_router.include_router(_create_crm_router(db, get_current_user, get_permissions, check_module_permission, create_audit_log))
api_router.include_router(_create_material_quotes_router(db, get_current_user, get_permissions, check_module_permission, create_audit_log,
                                                         company_profile_fn=_get_active_company_profile))

# ═══════════ ODOO SYNC (one way, Odoo → Sensoper) ═══════════
from odoo_sync import create_router as _create_odoo_router  # noqa: E402
_odoo_router = _create_odoo_router(db, get_current_user, get_permissions, check_module_permission, create_audit_log)
api_router.include_router(_odoo_router)

# ═══════════ ECOMMERCE MARKETPLACES (Iter 46 Change 2) ═══════════
from ecommerce import create_router as _create_ecommerce_router  # noqa: E402
_ecommerce_router = _create_ecommerce_router(
    db=db, get_current_user=get_current_user, require_role=require_role, create_audit_log=create_audit_log,
)
api_router.include_router(_ecommerce_router)

# ═══════════ CUSTOMER SUPPORT TICKETS (Iter 47 Change 3) ═══════════
from support import create_router as _create_support_router  # noqa: E402
_support_router = _create_support_router(
    db=db, get_current_user=get_current_user, require_role=require_role, create_audit_log=create_audit_log,
)
api_router.include_router(_support_router)


# ═══════════ SUBSIDY TRACKING (Iter 39 Change 2c) ═══════════

class SubsidyTracking(BaseModel):
    project_id: str
    scheme: Optional[str] = "pm_surya_ghar"    # pm_surya_ghar|pm_kusum_b|pm_kusum_c|state_scheme|none
    eligible_amount: Optional[float] = 0
    claimed_amount: Optional[float] = 0
    approved_amount: Optional[float] = 0
    disbursed_amount: Optional[float] = 0
    status: Optional[str] = "eligible"          # eligible|application_pending|applied|under_review|approved|disbursed|rejected|not_applicable
    application_number: Optional[str] = None
    application_date: Optional[str] = None
    approval_date: Optional[str] = None
    disbursement_date: Optional[str] = None
    discom_inspection_date: Optional[str] = None
    inspection_status: Optional[str] = None
    net_meter_installation_date: Optional[str] = None
    rejection_reason: Optional[str] = None
    documents: Optional[List[str]] = []
    notes: Optional[str] = None


@api_router.get("/subsidy/tracking/{project_id}")
async def get_subsidy_tracking(project_id: str, request: Request):
    await get_current_user(request)
    doc = await db.subsidy_tracking.find_one({"project_id": project_id})
    if not doc: return {"project_id": project_id, "status": "not_started"}
    return {k: v for k, v in doc.items() if k != "_id"}


@api_router.post("/subsidy/tracking")
async def upsert_subsidy_tracking(payload: SubsidyTracking, request: Request):
    user = await get_current_user(request)
    # The subsidy card sits on the project page: changing it is changing the project (Permissions → Projects, edit),
    # on a project this login can see — its branch, and for staff their own projects, as on the project page
    if user["role"] != "admin" and not await check_module_permission(user, "module_projects", "edit"):
        raise HTTPException(status_code=403, detail="Your role can’t change projects. An admin can change this in Settings → Permissions.")
    if not payload.project_id:
        raise HTTPException(status_code=400, detail="Say which project this subsidy belongs to")
    project = await project_in_scope(user, payload.project_id)
    if user["role"] == "staff" and project.get("created_by") != user["id"]:
        raise HTTPException(status_code=403, detail="Access denied")
    body = payload.model_dump(exclude_unset=True)
    body["updated_at"] = datetime.now(timezone.utc).isoformat()
    body["updated_by"] = user.get("id")
    # Merge with existing so days_to_disburse can be computed on incremental updates
    existing = await db.subsidy_tracking.find_one({"project_id": payload.project_id}) or {}
    merged_app = body.get("application_date") or existing.get("application_date")
    merged_disb = body.get("disbursement_date") or existing.get("disbursement_date")
    if merged_app and merged_disb:
        try:
            d1 = datetime.fromisoformat(merged_app.replace("Z", "+00:00"))
            d2 = datetime.fromisoformat(merged_disb.replace("Z", "+00:00"))
            body["days_to_disburse"] = (d2 - d1).days
        except Exception: pass
    await db.subsidy_tracking.update_one(
        {"project_id": payload.project_id},
        {"$set": body, "$setOnInsert": {"created_at": body["updated_at"]}},
        upsert=True,
    )
    return {"message": "saved"}


@api_router.get("/subsidy/analytics")
async def subsidy_analytics(request: Request):
    user = await get_current_user(request)
    if not role_ok(request, user, "admin", "manager"):
        raise HTTPException(403, "Forbidden")
    docs = await db.subsidy_tracking.find({}).to_list(5000)
    total_eligible = sum(d.get("eligible_amount", 0) for d in docs)
    total_claimed = sum(d.get("claimed_amount", 0) for d in docs)
    total_approved = sum(d.get("approved_amount", 0) for d in docs)
    total_disbursed = sum(d.get("disbursed_amount", 0) for d in docs)
    by_scheme = {}
    by_status = {}
    stuck = []
    now = datetime.now(timezone.utc)
    threshold_days = 60
    for d in docs:
        s = d.get("scheme") or "unknown"
        by_scheme[s] = by_scheme.get(s, 0) + d.get("disbursed_amount", 0)
        st = d.get("status") or "eligible"
        by_status[st] = by_status.get(st, 0) + 1
        # Stuck detection
        if st in ("applied", "under_review") and d.get("application_date"):
            try:
                appd = datetime.fromisoformat(d["application_date"].replace("Z", "+00:00"))
                if (now - appd).days > threshold_days:
                    stuck.append({"project_id": d.get("project_id"), "status": st,
                                  "days": (now - appd).days,
                                  "amount": d.get("claimed_amount", 0)})
            except Exception: pass
    rejections = [d for d in docs if d.get("status") == "rejected"]
    days = [d["days_to_disburse"] for d in docs if d.get("days_to_disburse")]
    return {
        "total_eligible": _round_v(total_eligible), "total_claimed": _round_v(total_claimed),
        "total_approved": _round_v(total_approved), "total_disbursed": _round_v(total_disbursed),
        "by_scheme": by_scheme, "by_status": by_status,
        "stuck_applications": stuck[:50],
        "rejection_count": len(rejections),
        "rejection_reasons": [{"reason": r.get("rejection_reason", "?"), "count": 1} for r in rejections[:20]],
        "avg_days_to_disburse": round(sum(days) / len(days), 1) if days else None,
        "conversion_pct": round((total_disbursed / total_eligible * 100), 1) if total_eligible else 0,
        "count": len(docs),
    }


def _round_v(x):
    try: return round(float(x), 2)
    except Exception: return 0


# ═══════════ MARKETING SUMMARY + CAC REPORT (Iter 39 Change 3) ═══════════

@api_router.get("/accounts/marketing-summary")
async def marketing_summary(request: Request, start: Optional[str] = None, end: Optional[str] = None):
    await get_current_user(request)
    now = datetime.now(timezone.utc)
    if not start: start = (now - timedelta(days=90)).date().isoformat()
    if not end: end = now.date().isoformat()
    entries = await db.account_entries.find({
        "entry_type": "marketing_expense",
        "entry_date": {"$gte": start, "$lte": end}
    }).to_list(5000)
    total = sum(e.get("amount", 0) for e in entries)
    by_channel, by_campaign, by_district, by_month = {}, {}, {}, {}
    for e in entries:
        ch = e.get("marketing_channel", "other")
        by_channel[ch] = by_channel.get(ch, 0) + e.get("amount", 0)
        cp = e.get("campaign_name", "-")
        by_campaign[cp] = by_campaign.get(cp, 0) + e.get("amount", 0)
        dist = e.get("target_district", "-")
        by_district[dist] = by_district.get(dist, 0) + e.get("amount", 0)
        m = (e.get("entry_date") or "")[:7]
        by_month[m] = by_month.get(m, 0) + e.get("amount", 0)
    return {
        "period_start": start, "period_end": end,
        "total_spend": _round_v(total),
        "entry_count": len(entries),
        "by_channel": by_channel, "by_campaign": by_campaign,
        "by_district": by_district, "by_month": by_month,
    }


@api_router.get("/reports/cac")
async def cac_report(request: Request, start: Optional[str] = None, end: Optional[str] = None,
                     attribution_window_days: int = 90):
    user = await get_current_user(request)
    if not role_ok(request, user, "admin", "manager"):
        raise HTTPException(403, "Forbidden")
    now = datetime.now(timezone.utc)
    if not start: start = (now - timedelta(days=365)).date().isoformat()
    if not end: end = now.date().isoformat()

    # Total marketing spend
    m_entries = await db.account_entries.find({
        "entry_type": "marketing_expense",
        "entry_date": {"$gte": start, "$lte": end}
    }).to_list(5000)
    total_spend = sum(e.get("amount", 0) for e in m_entries)
    spend_by_channel = {}
    for e in m_entries:
        ch = e.get("marketing_channel", "other")
        spend_by_channel[ch] = spend_by_channel.get(ch, 0) + e.get("amount", 0)

    # New customers acquired (projects + direct sales)
    proj_query = {"created_at": {"$gte": start + "T00:00:00", "$lte": end + "T23:59:59"},
                  "status": {"$in": ["approved", "completed"]},
                  "deleted_at": {"$exists": False}}
    projects = await db.projects.find(proj_query).to_list(5000)
    sales = await db.sales.find({"sale_date": {"$gte": start, "$lte": end},
                                  "status": {"$ne": "cancelled"}}).to_list(5000)

    # Deduplicate by phone (unified customer)
    customers = {}
    unattributed = 0
    by_channel_customers = {}
    total_revenue = 0
    for p in projects:
        phone = (p.get("customer") or {}).get("phone", "?")
        src = (p.get("custom_fields", {}) or {}).get("lead_source") or p.get("lead_source") or "unattributed"
        rev = (p.get("cost_estimation") or {}).get("total_cost", 0)
        total_revenue += rev
        if phone not in customers:
            customers[phone] = {"channel": src, "revenue": rev, "type": "project"}
        else:
            customers[phone]["revenue"] += rev
    for s in sales:
        phone = (s.get("customer") or {}).get("phone", "?")
        src = s.get("lead_source") or "unattributed"
        rev = s.get("grand_total", 0)
        total_revenue += rev
        if phone not in customers:
            customers[phone] = {"channel": src, "revenue": rev, "type": "sale"}
        else:
            customers[phone]["revenue"] += rev

    for phone, c in customers.items():
        ch = c["channel"] or "unattributed"
        if ch == "unattributed":
            unattributed += 1
        by_channel_customers[ch] = by_channel_customers.get(ch, 0) + 1

    total_customers = len(customers)
    paid_customers = sum(v for k, v in by_channel_customers.items() if k != "unattributed" and k not in ("referral", "organic"))

    def _safe(a, b): return _round_v(a / b) if b else None

    blended_cac = _safe(total_spend, total_customers)
    paid_cac = _safe(total_spend, paid_customers)

    channel_perf = []
    for ch, spend in spend_by_channel.items():
        n = by_channel_customers.get(ch, 0)
        ch_rev = sum(c["revenue"] for c in customers.values() if c["channel"] == ch)
        channel_perf.append({
            "channel": ch,
            "spend": _round_v(spend),
            "customers": n,
            "revenue": _round_v(ch_rev),
            "cac": _safe(spend, n),
            "roi": _safe(ch_rev - spend, spend) if spend else None,
        })
    channel_perf.sort(key=lambda r: -(r["revenue"] or 0))

    # LTV = average revenue per customer (proxy)
    ltv = _round_v(total_revenue / total_customers) if total_customers else 0
    ltv_cac_ratio = _safe(ltv, blended_cac) if blended_cac else None

    return {
        "period_start": start, "period_end": end,
        "attribution_window_days": attribution_window_days,
        "total_spend": _round_v(total_spend),
        "total_customers": total_customers,
        "unattributed_customers": unattributed,
        "unattributed_pct": _round_v(unattributed / total_customers * 100) if total_customers else 0,
        "blended_cac": blended_cac,
        "paid_cac": paid_cac,
        "ltv": ltv,
        "ltv_cac_ratio": ltv_cac_ratio,
        "marketing_pct_of_revenue": _round_v(total_spend / total_revenue * 100) if total_revenue else 0,
        "channels": channel_perf,
        "by_channel_customers": by_channel_customers,
        "spend_by_channel": {k: _round_v(v) for k, v in spend_by_channel.items()},
        "total_revenue": _round_v(total_revenue),
    }



class CalculateSolutionRequest(BaseModel):
    system_type: str
    pincode: Optional[str] = None
    discom_id: Optional[str] = None
    inputs: Dict[str, Any] = {}
    overrides: Dict[str, Any] = {}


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


# ═══════════ AUDIT LOG QUARTERLY ARCHIVE & RETENTION (Iter 49 §5) ═══════════
from log_archive import create_router as _create_log_archive_router  # noqa: E402
_log_archive_router = _create_log_archive_router(db=db, get_current_user=get_current_user, require_role=require_role, create_audit_log=create_audit_log,
                                                 put_object=put_object, get_object=get_object, app_name=APP_NAME)
api_router.include_router(_log_archive_router)

# ═══════════ QUICK SOLAR CALCULATOR + SALES STATS (Iter 48) ═══════════
from quick_calc import create_router as _create_quick_calc_router  # noqa: E402
api_router.include_router(_create_quick_calc_router(db=db, get_current_user=get_current_user, get_calc_config=_get_calc_config))

# ═══════════ ITER 54: geo reference · credential vault ═══════════
from geo_reference import create_router as _create_geo_router  # noqa: E402
from vault import create_router as _create_vault_router  # noqa: E402
api_router.include_router(_create_geo_router(db=db, get_current_user=get_current_user, require_role=require_role, get_default_pincodes=get_default_pincodes))
_vault_router = _create_vault_router(db=db, require_role=require_role, create_audit_log=create_audit_log)
api_router.include_router(_vault_router)
from adhoc_promotion import create_router as _create_adhoc_router  # noqa: E402
api_router.include_router(_create_adhoc_router(db=db, get_current_user=get_current_user, require_role=require_role, create_audit_log=create_audit_log, build_cost_estimation=build_cost_estimation))
from kit_categories import create_router as _create_kit_cat_router, resolve_category as _resolve_kit_category, ensure_seed as _seed_kit_categories  # noqa: E402
api_router.include_router(_create_kit_cat_router(db=db, get_current_user=get_current_user, require_role=require_role, create_audit_log=create_audit_log))
from pricing_slabs import create_router as _create_pricing_slabs_router  # noqa: E402
api_router.include_router(_create_pricing_slabs_router(db=db, get_current_user=get_current_user, require_role=require_role, create_audit_log=create_audit_log))
from location_review import create_router as _create_location_review_router  # noqa: E402
_location_review_router = _create_location_review_router(db=db, get_current_user=get_current_user, require_role=require_role, create_audit_log=create_audit_log)
api_router.include_router(_location_review_router)



async def _get_pincode_and_discom(pincode: Optional[str], discom_id: Optional[str]):
    """Return (pin_dict_or_None, discom_dict_or_None)."""
    pin_doc = None
    discom_doc = None
    if pincode:
        pin_doc = await db.pincodes.find_one({"pincode": pincode})
    # DISCOM priority: explicit discom_id > pin's discom > FALLBACK
    if discom_id:
        discom_doc = await db.discoms.find_one({"$or": [{"id": discom_id}, {"short_code": discom_id}]})
    if not discom_doc and pin_doc and pin_doc.get("discom"):
        discom_doc = await db.discoms.find_one({"$or": [{"id": pin_doc["discom"]}, {"short_code": pin_doc["discom"]}]})
    if not discom_doc:
        discom_doc = await db.discoms.find_one({"id": "FALLBACK"})
    return pin_doc, discom_doc


@api_router.get("/calculate/lookup/{pincode}")
async def calc_lookup_pincode(pincode: str, request: Request):
    """Debounced endpoint — returns district/state/DISCOM/yield for a PIN."""
    await get_current_user(request)
    # Preload all discoms into a code-keyed map
    all_discoms = await db.discoms.find({}).to_list(500)
    discoms_by_code = {d["id"]: d for d in all_discoms}
    pin_doc = await db.pincodes.find_one({"pincode": pincode})
    pincodes_map = {pin_doc["pincode"]: pin_doc} if pin_doc else {}
    resolved = _lookup_pincode(pincode, pincodes_map, discoms_by_code)
    # Present only category names + fixed_charge in the light response
    if resolved.get("categories"):
        resolved["categories"] = [
            {"name": c.get("name"), "fixed_charge": c.get("fixed_charge", 0),
             "export_rate": c.get("export_rate", 0),
             "slab_count": len(c.get("slabs", []))}
            for c in resolved["categories"]
        ]
    return resolved


@api_router.post("/calculate/solution")
async def calc_solution(payload: CalculateSolutionRequest, request: Request):
    await get_current_user(request)
    config = await _get_calc_config()
    pin_doc, discom_doc = await _get_pincode_and_discom(payload.pincode, payload.discom_id)
    if pin_doc:
        pin_doc = {k: v for k, v in pin_doc.items() if k != "_id"}
    if discom_doc:
        discom_doc = {k: v for k, v in discom_doc.items() if k != "_id"}
    computed = _calc_solution(
        system_type=payload.system_type,
        pincode=payload.pincode,
        inputs=payload.inputs,
        overrides=payload.overrides,
        config=config,
        discom=discom_doc,
        pin=pin_doc,
    )
    # Snapshot the versioned constants used, so a project saving this can replay it later
    computed["snapshot"] = {
        "computed_at": datetime.now(timezone.utc).isoformat(),
        "config_version": config.get("updated_at"),
        "pincode": payload.pincode,
        "discom_id": (discom_doc or {}).get("id") or (discom_doc or {}).get("short_code"),
        "discom_effective_from": (discom_doc or {}).get("effective_from"),
        "specific_yield_used": computed["result"].get("specific_yield_used"),
        "cost_per_kwp_used": computed["result"].get("cost_per_kwp_used"),
    }
    # 4-stage guided-flow trace (Iter 44 Phase 2 — Change 1) — for Show Working UI
    try:
        from calculators.working import compile_stages_ongrid, compile_stages_pump, pump_roi
        st = (payload.system_type or "on-grid").lower()
        if st == "on-grid":
            computed["stages"] = compile_stages_ongrid(
                computed["result"], computed.get("breakdown", []), payload.inputs, config
            )
        elif st in ("solar-pump", "pump-dc", "pump-ac"):
            # Resolve ROI mode + fuel for pump
            mode = (payload.inputs.get("roi_mode") or "diesel").lower()
            fuel_doc = None
            fuel_id = payload.inputs.get("fuel_id")
            if fuel_id:
                try:
                    fuel_doc = await db.fuel_types.find_one({"_id": ObjectId(fuel_id)})
                except Exception:
                    fuel_doc = None
            if not fuel_doc:
                fuel_doc = await db.fuel_types.find_one({"name": "Diesel"})
            if fuel_doc:
                fuel_doc = {k: v for k, v in fuel_doc.items() if k != "_id"}
            roi_params = {
                "fuel_price": payload.inputs.get("fuel_price_per_unit"),
                "tariff_per_unit": payload.inputs.get("existing_ag_tariff"),
                "hours_per_year": payload.inputs.get("hire_hours_per_year"),
                "hire_rate": payload.inputs.get("hire_rate"),
                "crop_value_per_year": payload.inputs.get("crop_value_per_year"),
                "hours_gained_per_year": payload.inputs.get("hours_gained_per_year"),
            }
            roi = pump_roi(
                input_kw=computed["result"].get("input_power_kw", 0),
                operating_hours=payload.inputs.get("daily_operating_hours", 6),
                mode=mode, mode_params=roi_params, fuel=fuel_doc,
            )
            # Overwrite the legacy annual_saving/payback if ROI helper produced them
            if roi.get("annual_saving") and roi["annual_saving"] > 0:
                computed["result"]["annual_saving"] = roi["annual_saving"]
                if computed["result"].get("net_cost"):
                    computed["result"]["payback_years"] = round(computed["result"]["net_cost"] / roi["annual_saving"], 2)
            if roi.get("annual_co2_offset_kg"):
                computed["result"]["annual_co2_offset_kg"] = roi["annual_co2_offset_kg"]
            if roi.get("annual_fuel_units"):
                computed["result"]["fuel_offset_units_yearly"] = roi["annual_fuel_units"]
                computed["result"]["fuel_saved_units_yearly"] = roi["annual_fuel_units"]  # alias
                if fuel_doc:
                    computed["result"]["fuel_name"] = fuel_doc.get("name")
                    computed["result"]["fuel_unit"] = fuel_doc.get("unit")
            computed["roi_details"] = roi
            computed["stages"] = compile_stages_pump(
                computed["result"], computed.get("breakdown", []), payload.inputs, config, roi
            )
    except Exception as _stages_err:
        logger.warning(f"stages compilation failed: {_stages_err}")
        computed["stages"] = None
    return computed


@api_router.post("/calculate/pump/string-voltage")
async def validate_pump_string_voltage(payload: Dict[str, Any], request: Request):
    """Iter 45 — validates a pump string design against controller MPPT + absolute-max
    limits using per-DISCOM/pincode admin-configurable low-temp reference. Reads pump and
    panel specs from inventory_items.specs (catalogue collections were removed — this is
    now the single source of truth for both pricing and string-design specs)."""
    await get_current_user(request)
    from calculators.working import validate_string_voltage

    pump_item_id = payload.get("pump_item_id") or payload.get("pump_product_id")
    panel_item_id = payload.get("panel_item_id") or payload.get("panel_product_id")
    try:
        modules_in_series = int(payload.get("modules_in_series") or 0)
        strings_in_parallel = int(payload.get("strings_in_parallel") or 1)
    except (TypeError, ValueError):
        raise HTTPException(400, "Modules in series and strings in parallel must be whole numbers")
    if not (0 <= modules_in_series <= 100 and 1 <= strings_in_parallel <= 100):
        raise HTTPException(400, "Use 0–100 modules in series and 1–100 strings in parallel")
    pincode = payload.get("pincode")

    if not (pump_item_id and panel_item_id):
        raise HTTPException(400, "pump_item_id and panel_item_id are required")

    try:
        pump_item = await db.inventory_items.find_one({"_id": ObjectId(pump_item_id)})
        panel_item = await db.inventory_items.find_one({"_id": ObjectId(panel_item_id)})
    except Exception:
        raise HTTPException(400, "invalid item id(s)")
    if not (pump_item and panel_item):
        raise HTTPException(404, "pump or panel item not found in inventory")

    # Resolve low-temp reference: per-pincode override > global default (from pricing_config)
    site_tmin = None
    if pincode:
        pin_doc = await db.pincodes.find_one({"pincode": str(pincode)})
        if pin_doc and pin_doc.get("min_temp_c") is not None:
            site_tmin = float(pin_doc["min_temp_c"])
    if site_tmin is None:
        pc = await db.pricing_config.find_one({"key": "defaults"}) or {}
        site_tmin = float(pc.get("string_low_temp_default_c", -10))

    return validate_string_voltage(
        pump_product=pump_item.get("specs", {}), panel_product=panel_item.get("specs", {}),
        modules_in_series=modules_in_series, strings_in_parallel=strings_in_parallel,
        site_min_temp_c=site_tmin,
    )


@api_router.get("/calculate/config")
async def get_calc_config(request: Request):
    await get_current_user(request)
    cfg = await _get_calc_config()
    cfg.pop("_id", None)
    return cfg


@api_router.put("/calculate/config")
async def update_calc_config(payload: Dict[str, Any], request: Request):
    await require_role("admin")(request)
    payload["updated_at"] = datetime.now(timezone.utc).isoformat()
    payload.pop("_id", None)
    await db.calc_config.update_one({"_id": "singleton"}, {"$set": payload}, upsert=True)
    doc = await db.calc_config.find_one({"_id": "singleton"})
    doc.pop("_id", None)
    return doc


# ── DISCOMs ─────────────────────────────────────────────────────────────
@api_router.get("/calculate/discoms")
async def list_discoms(request: Request, state: Optional[str] = None, active_only: bool = True):
    await get_current_user(request)
    q = {}
    if state: q["state"] = state
    if active_only: q["active"] = True
    docs = await db.discoms.find(q).sort("name", 1).to_list(500)
    return [{k: v for k, v in d.items() if k != "_id"} for d in docs]


@api_router.get("/calculate/discoms/{discom_id}")
async def get_discom(discom_id: str, request: Request):
    await get_current_user(request)
    d = await db.discoms.find_one({"$or": [{"id": discom_id}, {"short_code": discom_id}]})
    if not d:
        raise HTTPException(status_code=404, detail="DISCOM not found")
    d.pop("_id", None)
    return d


@api_router.post("/calculate/discoms")
async def create_discom(payload: Dict[str, Any], request: Request):
    await require_role("admin")(request)
    if not payload.get("id"):
        raise HTTPException(status_code=400, detail="'id' is required")
    existing = await db.discoms.find_one({"id": payload["id"]})
    if existing:
        raise HTTPException(status_code=400, detail="DISCOM id already exists")
    payload["created_at"] = datetime.now(timezone.utc).isoformat()
    payload["active"] = payload.get("active", True)
    await db.discoms.insert_one(payload)
    return {"message": "DISCOM created", "id": payload["id"]}


@api_router.put("/calculate/discoms/{discom_id}")
async def update_discom(discom_id: str, payload: Dict[str, Any], request: Request):
    await require_role("admin")(request)
    payload.pop("_id", None)
    payload["updated_at"] = datetime.now(timezone.utc).isoformat()
    res = await db.discoms.update_one({"$or": [{"id": discom_id}, {"short_code": discom_id}]}, {"$set": payload})
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="DISCOM not found")
    return {"message": "DISCOM updated"}


@api_router.delete("/calculate/discoms/{discom_id}")
async def delete_discom(discom_id: str, request: Request):
    await require_role("admin")(request)
    if discom_id == "FALLBACK":
        raise HTTPException(status_code=400, detail="Cannot delete FALLBACK DISCOM")
    res = await db.discoms.delete_one({"id": discom_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="DISCOM not found")
    return {"message": "DISCOM deleted"}


# ── Pincodes ────────────────────────────────────────────────────────────
@api_router.get("/calculate/pincodes")
async def list_pincodes(request: Request, state: Optional[str] = None, q: Optional[str] = None, limit: int = 100):
    await get_current_user(request)
    query = {}
    if state: query["state"] = state
    if q:
        query["$or"] = [{"pincode": {"$regex": f"^{re.escape(q)}"}}, {"district": {"$regex": re.escape(q), "$options": "i"}}]
    docs = await db.pincodes.find(query).limit(limit).to_list(limit)
    return [{k: v for k, v in d.items() if k != "_id"} for d in docs]


@api_router.post("/calculate/pincodes")
async def create_pincode(payload: Dict[str, Any], request: Request):
    await require_role("admin", "manager")(request)
    if not payload.get("pincode") or len(payload["pincode"]) != 6:
        raise HTTPException(status_code=400, detail="pincode must be 6 digits")
    existing = await db.pincodes.find_one({"pincode": payload["pincode"]})
    if existing:
        raise HTTPException(status_code=400, detail="PIN already exists")
    payload["created_at"] = datetime.now(timezone.utc).isoformat()
    await db.pincodes.insert_one(payload)
    return {"message": "PIN created"}


@api_router.post("/calculate/pincodes/import")
async def import_pincodes_csv(request: Request, file: UploadFile = File(...)):
    """Bulk-import PINs from a CSV (up to 20 MB). Accepts the India-Post schema:
        Pincode, StateName, District, Region, Country, ... — or a compact
        schema: pincode, district, state, latitude, longitude, discom
    De-duplicates by `pincode`. Skips rows with invalid PINs. Returns
    { inserted, skipped_existing, skipped_invalid, total_after }.
    """
    import csv, io
    await require_role("admin")(request)
    content = await file.read()
    if len(content) > 20 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File exceeds 20 MB limit")
    try:
        text = content.decode("utf-8-sig", errors="replace")
    except Exception:
        raise HTTPException(status_code=400, detail="Could not decode CSV as UTF-8")

    reader = csv.DictReader(io.StringIO(text))
    # Normalise header aliases
    def _get(row, *names):
        for n in names:
            for k in row:
                if k and k.strip().lower() == n.lower():
                    return (row[k] or "").strip()
        return ""

    # Preload existing PINs to skip
    existing = await db.pincodes.find({}, {"pincode": 1}).to_list(200000)
    existing_set = {d["pincode"] for d in existing}

    # State → DISCOM fallback
    from calculators.geo import STATE_FALLBACK
    state_to_discom = {s: v["discom"] for s, v in STATE_FALLBACK.items()}
    state_to_yield = {s: v["yield"] for s, v in STATE_FALLBACK.items()}

    to_insert = []
    inserted = 0
    skipped_existing = 0
    skipped_invalid = 0
    now_iso = datetime.now(timezone.utc).isoformat()

    for row in reader:
        pin = _get(row, "Pincode", "pincode", "PIN Code", "PIN")
        if not pin or len(pin) != 6 or not pin.isdigit():
            skipped_invalid += 1
            continue
        if pin in existing_set:
            skipped_existing += 1
            continue
        existing_set.add(pin)

        district = _get(row, "District", "district", "Districtname", "DistrictName")
        state = _get(row, "StateName", "State", "state")
        # normalise state casing
        state_norm = state.strip().title() if state else ""
        # map common state name spellings
        state_lookup = {"Tamilnadu": "Tamil Nadu", "Andhrapradesh": "Andhra Pradesh"}
        state = state_lookup.get(state_norm.replace(" ", ""), state_norm)

        lat = _get(row, "Latitude", "latitude", "lat")
        lon = _get(row, "Longitude", "longitude", "lon", "lng")
        try: lat_f = float(lat) if lat else None
        except (ValueError, TypeError): lat_f = None
        try: lon_f = float(lon) if lon else None
        except (ValueError, TypeError): lon_f = None

        discom = _get(row, "discom", "DISCOM") or state_to_discom.get(state) or None
        sy = state_to_yield.get(state, 4.5)

        to_insert.append({
            "pincode": pin,
            "district": district or "Unknown",
            "state": state or "Unknown",
            "discom": discom,
            "latitude": lat_f, "longitude": lon_f,
            "specific_yield_kwh_per_kwp_day": sy,
            "peak_sun_hours": round(sy / 0.75, 2),
            "region_cost_factor": 1.0,
            "created_at": now_iso,
        })

        # Insert in chunks of 5000 for memory safety
        if len(to_insert) >= 5000:
            await db.pincodes.insert_many(to_insert, ordered=False)
            inserted += len(to_insert)
            to_insert = []

    if to_insert:
        await db.pincodes.insert_many(to_insert, ordered=False)
        inserted += len(to_insert)

    total = await db.pincodes.count_documents({})
    return {
        "inserted": inserted,
        "skipped_existing": skipped_existing,
        "skipped_invalid": skipped_invalid,
        "total_after": total,
        "file_size_kb": round(len(content) / 1024, 1),
    }


# ── Seed defaults (idempotent) ──────────────────────────────────────────
@api_router.post("/calculate/seed-defaults")
async def seed_calc_defaults(request: Request):
    await require_role("admin")(request)
    created_discoms = 0
    created_pins = 0
    for d in get_default_discoms():
        existing = await db.discoms.find_one({"id": d["id"]})
        if existing: continue
        payload = dict(d)
        payload["created_at"] = datetime.now(timezone.utc).isoformat()
        await db.discoms.insert_one(payload)
        created_discoms += 1
    for p in get_default_pincodes():
        existing = await db.pincodes.find_one({"pincode": p["pincode"]})
        if existing: continue
        payload = dict(p)
        payload["created_at"] = datetime.now(timezone.utc).isoformat()
        await db.pincodes.insert_one(payload)
        created_pins += 1
    return {
        "discoms_created": created_discoms,
        "pincodes_created": created_pins,
        "total_discoms": await db.discoms.count_documents({}),
        "total_pincodes": await db.pincodes.count_documents({}),
    }


# ── PIN backfill migration ─────────────────────────────────────────────
# Regex-based PIN detection from existing project addresses. When a PIN is
# not present, we fall back to a keyword scan for state names — safer than
# calling an external geocoder.
STATE_HINTS = [
    ("Tamil Nadu",       "TANGEDCO"),
    ("TamilNadu",        "TANGEDCO"),
    ("Kerala",           "KSEB"),
    ("Karnataka",        "BESCOM"),
    ("Bengaluru",        "BESCOM"), ("Bangalore", "BESCOM"),
    ("Chennai",          "TANGEDCO"),
    ("Coimbatore",       "TANGEDCO"),
    ("Kochi",            "KSEB"), ("Ernakulam", "KSEB"),
    ("Andhra Pradesh",   "APEPDCL"),
    ("Telangana",        "TSSPDCL"), ("Hyderabad", "TSSPDCL"),
    ("Maharashtra",      "MSEDCL"), ("Mumbai", "MSEDCL"), ("Pune", "MSEDCL"),
    ("Gujarat",          "MGVCL"),
    ("Rajasthan",        "JVVNL"),
    ("Delhi",            "BSES"),
]


class BackfillLocationsRequest(BaseModel):
    dry_run: bool = False
    only_missing: bool = True   # only touch projects without pincode/district


@api_router.post("/projects/backfill-locations")
async def backfill_project_locations(payload: BackfillLocationsRequest, request: Request):
    """One-shot admin migration: extract PIN codes from every project's stored
    addresses (customer.address / location.address / location.site_location_words)
    and autofill location.{pincode,district,state,discom_id} from db.pincodes
    where possible. Projects that only contain a state hint get partial fill.
    """
    import re
    user = await require_role("admin")(request)

    query = {"deleted_at": {"$exists": False}}
    if payload.only_missing:
        query["$or"] = [
            {"location.pincode": {"$in": [None, ""]}},
            {"location.pincode": {"$exists": False}},
        ]

    projects = await db.projects.find(query).to_list(10000)

    # Preload PIN + DISCOM lookups once
    pin_docs = await db.pincodes.find({}).to_list(10000)
    pincodes_map = {p["pincode"]: p for p in pin_docs}
    all_discoms = await db.discoms.find({}).to_list(500)
    discoms_by_code = {d["id"]: d for d in all_discoms}

    pin_regex = re.compile(r"\b[1-9]\d{5}\b")

    resolved = 0
    partial = 0
    unresolved = 0
    updated_ids = []
    unresolved_ids = []

    for p in projects:
        loc = p.get("location") or {}
        text_bits = " ".join([
            (p.get("customer") or {}).get("address") or "",
            loc.get("address") or "",
            loc.get("site_location_words") or "",
        ])
        update = {}

        # PIN extraction
        m = pin_regex.search(text_bits)
        if m:
            pin = m.group(0)
            update["location.pincode"] = pin
            rec = pincodes_map.get(pin)
            if rec:
                update["location.district"] = rec.get("district")
                update["location.state"] = rec.get("state")
                update["location.discom_id"] = rec.get("discom") or rec.get("discom_id")
                resolved += 1
            else:
                partial += 1

        if "location.state" not in update:
            # Fallback: state keyword hint
            lowered = text_bits.lower()
            for name, discom in STATE_HINTS:
                if name.lower() in lowered:
                    update["location.state"] = name if name not in ("TamilNadu", "Bengaluru", "Bangalore",
                                                                    "Chennai", "Coimbatore", "Kochi", "Ernakulam",
                                                                    "Hyderabad", "Mumbai", "Pune") else \
                        {"TamilNadu": "Tamil Nadu", "Bengaluru": "Karnataka", "Bangalore": "Karnataka",
                         "Chennai": "Tamil Nadu", "Coimbatore": "Tamil Nadu",
                         "Kochi": "Kerala", "Ernakulam": "Kerala",
                         "Hyderabad": "Telangana", "Mumbai": "Maharashtra", "Pune": "Maharashtra"}.get(name, name)
                    update["location.discom_id"] = discom
                    if "location.pincode" not in update:
                        partial += 1
                    break
            else:
                if "location.pincode" not in update:
                    unresolved += 1
                    unresolved_ids.append(str(p.get("_id")))

        if update and not payload.dry_run:
            update["updated_at"] = datetime.now(timezone.utc).isoformat()
            await db.projects.update_one({"_id": p["_id"]}, {"$set": update})
        if update:
            updated_ids.append(str(p.get("_id")))

    return {
        "scanned": len(projects),
        "resolved_full": resolved,
        "resolved_partial": partial,
        "unresolved": unresolved,
        "dry_run": payload.dry_run,
        "updated_project_ids": updated_ids[:200],
        "unresolved_sample": unresolved_ids[:20],
        "run_by": user["email"],
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }


class BillSavingsRequest(BaseModel):
    monthly_units_pre: float
    monthly_generation: float
    discom_id: Optional[str] = None
    category_name: Optional[str] = "Domestic"
    net_metering: bool = True


@api_router.post("/calculate/bill-savings")
async def calc_bill_savings(payload: BillSavingsRequest, request: Request):
    """Slab-aware pre-vs-post bill comparison. Standalone endpoint for the UI to
    show a clear 3-number savings breakdown without recomputing the full solution."""
    await get_current_user(request)
    from calculators.tariffs import compute_bill_savings as _cbs, pick_category as _pk
    _, discom_doc = await _get_pincode_and_discom(None, payload.discom_id)
    category = _pk(discom_doc, payload.category_name)
    return _cbs(payload.monthly_units_pre, payload.monthly_generation, category,
                net_metering=payload.net_metering)


# ================== PROJECTS ==================

IST = timezone(timedelta(hours=5, minutes=30))


def _project_date(value: Optional[str]) -> Optional[str]:
    """A valid YYYY-MM-DD (not in the future by more than a day) or None."""
    try:
        d = datetime.strptime(str(value or "")[:10], "%Y-%m-%d").date()
    except ValueError:
        return None
    if d > (datetime.now(IST) + timedelta(days=1)).date() or d.year < 2000:
        return None
    return d.isoformat()


def _project_date_of(p: dict) -> str:
    """Stored project date, or the IST day the project was created (older projects)."""
    if p.get("project_date"):
        return p["project_date"]
    try:
        return datetime.fromisoformat(str(p.get("created_at"))).astimezone(IST).date().isoformat()
    except (TypeError, ValueError):
        return str(p.get("created_at") or "")[:10]


@api_router.post("/projects")
async def create_project(project: ProjectCreate, request: Request):
    user = await get_current_user(request)
    
    # Build selected items list for cost calculation
    selected_items_data = [_with_line_id(si.model_dump()) for si in project.selected_items]
    manual_costs_data = [mc.model_dump() for mc in project.manual_costs]
    
    project_doc = {
        "customer": project.customer.model_dump(),
        "location": project.location.model_dump(),
        "electrical": project.electrical.model_dump(),
        "solar_system": project.solar_system.model_dump(),
        "mounting": project.mounting.model_dump(),
        "additional": project.additional.model_dump(),
        "selected_items": selected_items_data,
        "manual_costs": manual_costs_data,
        "site_images": project.site_images,
        "drive_folder_name": project.drive_folder_name or "",
        "drive_folder_link": project.drive_folder_link or "",
        "drive_folder_id": project.drive_folder_id or "",
        "site_measurements": project.site_measurements or {},
        "custom_fields": project.custom_fields or {},
        "solar_report": project.solar_report or None,
        "calculation_snapshot": project.calculation_snapshot or None,
        "terms_id": project.terms_id or None,
        "invoice_terms_id": project.invoice_terms_id or None,
        "reference_project_id": project.reference_project_id or None,
        "installation_date": project.installation_date or None,
        "commissioning_date": project.commissioning_date or None,
        "notes": project.notes or "",
        "notes_history": [],
        "project_date": _project_date(project.project_date) or datetime.now(IST).date().isoformat(),
        "status": "draft",
        "location_id": user.get("default_location_id"),
        "created_by": user["id"],
        "created_by_name": user["name"],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat()
    }
    
    if project.site_photos:
        project_doc["site_photos"], project_doc["site_photos_pending"] = await _normalise_site_photos(db, project.site_photos, None)

    # Calculate cost estimation from selected items
    project_doc["cost_estimation"] = await build_cost_estimation(selected_items_data, manual_costs_data, project_doc.get("custom_fields"))
    
    result = await db.projects.insert_one(project_doc)
    # Iter 60 — resolve district now, or land the project on the "Needs Location Review" queue (never a silent "Unknown")
    try:
        await _location_review_router.try_autoresolve(result.inserted_id)
    except Exception as _e:  # noqa: BLE001
        logging.getLogger("server").warning("location autoresolve failed for %s: %s", result.inserted_id, _e)
    
    # Auto-generate reference number
    ref_number = f"SCR-{str(result.inserted_id)[-6:].upper()}"
    await db.projects.update_one(
        {"_id": result.inserted_id},
        {"$set": {"reference_number": ref_number}}
    )
    
    await create_audit_log(
        user["id"], user["name"], "create", "project",
        str(result.inserted_id), None, {"customer": project.customer.name, "status": "draft"}
    )
    if project_doc.get("site_photos_pending"):
        _drive_sync.schedule(str(result.inserted_id))
    
    return {
        "id": str(result.inserted_id),
        "message": "Project created successfully"
    }

def _completed_on(p: dict) -> Optional[str]:
    """When the project was completed: the completion stamp, else its commissioning date; never a draft's edit time."""
    if p.get("status") != "completed":
        return None
    return p.get("completed_at") or p.get("commissioning_date") or p.get("updated_at")


def _reference_metrics(derived: dict, system_kw: Any, system_type: Any = None) -> dict:
    """Savings figures shown on reference sites, rounded — and dropped when they're physically impossible
    (quotes saved by an older calculator could add fuel savings to a grid system: ROI 2,900%, payback 0.8 years)."""
    d = dict(derived or {})
    def f(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None
    kw = f(system_kw) or 0.0
    payback, roi, monthly = f(d.get("payback_years")), f(d.get("roi_pct")), f(d.get("monthly_savings"))
    pump = "pump" in str(system_type or "").lower()   # a pump replacing diesel can genuinely pay back inside a year
    implausible = (roi is not None and roi > 1000) or (not pump and (
        (payback is not None and 0 < payback < 1) or
        (kw > 0 and monthly is not None and monthly > kw * 2500)))   # > ₹2,500 a month per kW isn't possible from grid savings alone
    if implausible:
        for k in ("monthly_savings", "annual_savings", "lifetime_savings", "roi_pct", "payback_years"):
            d[k] = None
        d["figures_need_refresh"] = True
    for k, v in list(d.items()):
        if isinstance(v, float):
            d[k] = round(v, 2) if abs(v) < 100 else round(v)
    return d


def compute_till_date_metrics(project: dict, derived: dict) -> dict:
    """Calculate live 'savings till date' metrics for a project based on its
    installation/commissioning date. Returns None if neither explicit date is set —
    we never use `updated_at` as a stand-in because that would attribute savings
    to projects that were never actually installed."""
    from datetime import datetime as _dt, timezone as _tz
    derived = derived or {}
    install_str = project.get("installation_date") or project.get("commissioning_date")
    if not install_str:
        return None
    try:
        # Accept ISO date or full timestamp
        s = str(install_str).replace("Z", "+00:00")
        if "T" in s:
            install_dt = _dt.fromisoformat(s)
        else:
            install_dt = _dt.fromisoformat(s + "T00:00:00+00:00")
        if install_dt.tzinfo is None:
            install_dt = install_dt.replace(tzinfo=_tz.utc)
    except Exception:
        return None
    now = _dt.now(_tz.utc)
    if install_dt > now:
        return {
            "installation_date": install_str,
            "months_elapsed": 0, "years_elapsed": 0.0,
            "savings_inr": 0, "units_generated": 0, "co2_kg": 0, "fuel_litres": 0,
        }
    days = (now - install_dt).total_seconds() / 86400.0
    months = days / 30.4375
    years = days / 365.25
    annual_savings = float(derived.get("annual_savings") or 0)
    annual_gen = float(derived.get("annual_generation_units") or 0)
    co2_year = float(derived.get("co2_kg_year") or 0)
    fuel_year = float(derived.get("diesel_petrol_saved_liters_yearly") or 0)
    return {
        "installation_date": install_str,
        "months_elapsed": round(months, 1),
        "years_elapsed": round(years, 2),
        "savings_inr": round(annual_savings * years),
        "units_generated": round(annual_gen * years),
        "co2_kg": round(co2_year * years),
        "fuel_litres": round(fuel_year * years),
    }

@api_router.get("/projects/reference-candidates")
async def get_reference_candidates(request: Request, q: Optional[str] = None):
    """Return completed projects suitable to attach as a reference to a new quotation.
    Lightweight summary — customer name, system size, location, key metrics.
    Used by the New Project wizard's 'Reference Site' dropdown."""
    await get_current_user(request)
    query = {"deleted_at": {"$exists": False}, "status": "completed"}
    projects = await db.projects.find(query).sort("updated_at", -1).limit(200).to_list(200)
    out = []
    for p in projects:
        cust = p.get("customer", {}) or {}
        loc = p.get("location", {}) or {}
        cf = p.get("custom_fields", {}) or {}
        ps = cf.get("proposed_solution", {}) or {}
        derived = ps.get("_derived", {}) or {}
        # Pull system size from proposed_solution or legacy solar_report
        sr = p.get("solar_report", {}) or {}
        system_size = ps.get("system_size_kw") or (sr.get("sizing") or {}).get("kwp_recommended") or None
        derived = _reference_metrics(derived, system_size, ps.get("system_type"))
        # Image preference: completion_media first, then site_images, then drive folder
        image_url = None
        for m in (p.get("completion_media") or []):
            if m.get("type") == "image" and m.get("url"):
                image_url = m["url"]; break
        if not image_url:
            for s in (p.get("site_images") or []):
                if s:
                    image_url = s; break
        till = compute_till_date_metrics(p, derived)
        item = {
            "id": str(p["_id"]),
            "reference_number": p.get("reference_number", f"SCR-{str(p['_id'])[-6:].upper()}"),
            "name": p.get("project_name") or cust.get("name", "Unnamed"),
            "customer_name": cust.get("name", ""),
            "phone": cust.get("phone", ""),
            "location": loc.get("address", ""),
            "system_size_kw": system_size,
            "image_url": image_url,
            "completed_at": _completed_on(p),
            "installation_date": p.get("installation_date"),
            "commissioning_date": p.get("commissioning_date"),
            "till_date": till,
            "metrics": {
                "monthly_savings": derived.get("monthly_savings"),
                "annual_savings": derived.get("annual_savings"),
                "lifetime_savings": derived.get("lifetime_savings"),
                "roi_pct": derived.get("roi_pct"),
                "payback_years": derived.get("payback_years"),
                "annual_generation_units": derived.get("annual_generation_units"),
                "co2_kg_year": derived.get("co2_kg_year"),
                "diesel_petrol_saved_liters_yearly": derived.get("diesel_petrol_saved_liters_yearly"),
            }
        }
        # Filter by q (search by customer/location/reference number)
        if q:
            qlow = q.lower()
            hay = " ".join([
                str(item.get("name") or ""),
                str(item.get("customer_name") or ""),
                str(item.get("location") or ""),
                str(item.get("reference_number") or ""),
            ]).lower()
            if qlow not in hay:
                continue
        out.append(item)
    return out

@api_router.get("/projects/{project_id}/reference-summary")
async def get_reference_summary(project_id: str, request: Request):
    """Full reference summary for a project — used to render the
    'Reference Project Performance' section in PDFs / preview modal."""
    await get_current_user(request)
    p = await db.projects.find_one({"_id": ObjectId(project_id), "deleted_at": {"$exists": False}})
    if not p:
        raise HTTPException(status_code=404, detail="Reference project not found")
    cust = p.get("customer", {}) or {}
    loc = p.get("location", {}) or {}
    cf = p.get("custom_fields", {}) or {}
    ps = cf.get("proposed_solution", {}) or {}
    derived = _reference_metrics(ps.get("_derived", {}) or {}, ps.get("system_size_kw") or ((p.get("solar_report") or {}).get("sizing") or {}).get("kwp_recommended"), ps.get("system_type"))
    image_url = None
    for m in (p.get("completion_media") or []):
        if m.get("type") == "image" and m.get("url"):
            image_url = m["url"]; break
    if not image_url:
        for s in (p.get("site_images") or []):
            if s:
                image_url = s; break
    return {
        "id": str(p["_id"]),
        "reference_number": p.get("reference_number", f"SCR-{str(p['_id'])[-6:].upper()}"),
        "customer_name": cust.get("name", ""),
        "phone": cust.get("phone", ""),
        "location": loc.get("address", ""),
        "system_size_kw": ps.get("system_size_kw") or (p.get("solar_report", {}) or {}).get("sizing", {}).get("kwp_recommended"),
        "panel_count": ps.get("panel_count"),
        "inverter_kw": ps.get("inverter_kw"),
        "total_cost": ps.get("total_cost"),
        "subsidy": ps.get("subsidy"),
        "completed_at": _completed_on(p),
        "installation_date": p.get("installation_date"),
        "commissioning_date": p.get("commissioning_date"),
        "till_date": compute_till_date_metrics(p, derived),
        "image_url": image_url,
        "metrics": derived,
        "notes": p.get("notes", ""),
    }

@api_router.get("/projects")
async def get_projects(request: Request, status: Optional[str] = None, location_id: Optional[str] = None):
    user = await get_current_user(request)
    
    query = {"deleted_at": {"$exists": False}}  # Exclude soft-deleted projects
    
    # Staff can only see their own projects
    if user["role"] == "staff":
        query["created_by"] = user["id"]
    
    if status:
        query["status"] = status

    loc_filter = location_scope_filter(user, location_id)
    if loc_filter:
        query.update(loc_filter)
    
    projects = await db.projects.find(query).sort("created_at", -1).to_list(1000)
    
    return [
        {
            "id": str(p["_id"]),
            "reference_number": p.get("reference_number", f"SCR-{str(p['_id'])[-6:].upper()}"),
            "customer": p["customer"],
            "location": p["location"],
            "status": p["status"],
            "cost_estimation": p.get("cost_estimation", {}),
            "created_by": p.get("created_by"),
            "created_by_name": p.get("created_by_name", "Unknown"),
            "created_at": p["created_at"],
            "updated_at": p["updated_at"],
            "location_id": p.get("location_id"),
            "system_size_kw": ((p.get("custom_fields") or {}).get("proposed_solution") or {}).get("system_size_kw"),
            "project_date": _project_date_of(p),
        }
        for p in projects
    ]

@api_router.get("/projects/{project_id}/inverter-password")
async def get_inverter_password(project_id: str, request: Request):
    """The customer's inverter-app password for this project — shown on request and recorded in the activity log."""
    user = await get_current_user(request)
    project = await db.projects.find_one({"_id": ObjectId(project_id), "deleted_at": {"$exists": False}}, {"created_by": 1, "inverter_login": 1, "reference_number": 1})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if user["role"] != "admin" and not await check_module_permission(user, "module_projects", "view"):
        raise HTTPException(status_code=403, detail="Your role can’t open projects. An admin can change this in Settings → Permissions.")
    if user["role"] == "staff" and project.get("created_by") != user["id"]:
        raise HTTPException(status_code=403, detail="Access denied")
    pwd = (project.get("inverter_login") or {}).get("password") or ""
    if not pwd:
        raise HTTPException(status_code=404, detail="No inverter password saved for this project")
    await create_audit_log(user["id"], user["name"], "inverter_password_viewed", "project", project_id, None, {"reference": project.get("reference_number")})
    return {"password": pwd}


@api_router.get("/projects/{project_id}")
async def get_project(project_id: str, request: Request):
    user = await get_current_user(request)
    
    project = await db.projects.find_one({"_id": ObjectId(project_id), "deleted_at": {"$exists": False}})
    
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    # Staff can only see their own projects
    if user["role"] == "staff" and project["created_by"] != user["id"]:
        raise HTTPException(status_code=403, detail="Access denied")
    
    # Get deletion request if exists
    deletion_request = None
    if project["status"] == "deletion_requested":
        dr = await db.deletion_requests.find_one({"project_id": project_id, "status": "pending"})
        if dr:
            deletion_request = {
                "id": str(dr["_id"]),
                "requested_by": dr["requested_by_name"],
                "reason": dr["reason"],
                "requested_at": dr["requested_at"]
            }
    
    return {
        "id": str(project["_id"]),
        "reference_number": project.get("reference_number", f"SCR-{str(project['_id'])[-6:].upper()}"),
        "customer": project.get("customer") or {},
        "location": project.get("location") or {},
        "electrical": project.get("electrical") or {},
        "solar_system": project.get("solar_system") or {},
        "mounting": project.get("mounting") or {},
        "additional": project.get("additional") or {},
        "selected_items": project.get("selected_items", []),
        "manual_costs": project.get("manual_costs", []),
        "site_images": project.get("site_images", []),
        "drive_folder_name": project.get("drive_folder_name", ""),
        "drive_folder_link": project.get("drive_folder_link", ""),
        "drive_folder_id": project.get("drive_folder_id", ""),
        "project_date": _project_date_of(project),
        "site_photos": project.get("site_photos") or {},
        "site_photos_drive": project.get("site_photos_drive") or {},
        "site_photos_summary": _site_photos_summary(project.get("site_photos")),
        "site_measurements": project.get("site_measurements", {}),
        "custom_fields": project.get("custom_fields", {}),
        "solar_report": project.get("solar_report"),
        "calculation_snapshot": project.get("calculation_snapshot"),
        "terms_id": project.get("terms_id"),
        "invoice_terms_id": project.get("invoice_terms_id"),
        "amc_interest": project.get("amc_interest"),
        "team_ids": project.get("team_ids", []),
        "reference_project_id": project.get("reference_project_id"),
        "installation_date": project.get("installation_date"),
        "commissioning_date": project.get("commissioning_date"),
        "notes": (project.get("notes") if project.get("notes") is not None else (project.get("additional", {}) or {}).get("shadow_analysis_notes") or ""),
        "notes_history": project.get("notes_history", []),
        "completion_media": project.get("completion_media", []),
        "completion_drive_link": project.get("completion_drive_link", ""),
        # the password itself is sent only on request (GET …/inverter-password), and every look is logged
        "inverter_login": {**{k: v for k, v in (project.get("inverter_login") or {}).items() if k != "password"},
                           "has_password": bool((project.get("inverter_login") or {}).get("password"))},
        "customer_feedback": project.get("customer_feedback"),
        "status": project.get("status") or "draft",
        "cost_estimation": project.get("cost_estimation", {}),
        "created_by": project["created_by"],
        "created_by_name": project.get("created_by_name", "Unknown"),
        "created_at": project.get("created_at"),
        "updated_at": project.get("updated_at") or project.get("created_at"),
        "approved_by": project.get("approved_by"),
        "approved_at": project.get("approved_at"),
        "rejection_reason": project.get("rejection_reason"),
        "margin_added_by": project.get("margin_added_by"),
        "deletion_request": deletion_request
    }

@api_router.put("/projects/{project_id}")
async def update_project(project_id: str, updates: ProjectUpdate, request: Request):
    user = await get_current_user(request)
    
    project = await db.projects.find_one({"_id": ObjectId(project_id), "deleted_at": {"$exists": False}})
    
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    editable_statuses = ["draft", "approved"]
    # Detect a notes-only update — those are allowed for any status (incl. completed/rejected)
    notes_only = (
        updates.notes is not None
        and all(getattr(updates, f) is None for f in [
            "customer", "location", "electrical", "solar_system", "mounting", "additional",
            "selected_items", "manual_costs", "site_images", "drive_folder_name", "drive_folder_link",
            "drive_folder_id", "site_photos", "site_measurements", "custom_fields", "solar_report", "terms_id", "invoice_terms_id",
            "reference_project_id", "installation_date", "commissioning_date", "project_date", "status"
        ])
    )
    
    # Iter 53 root cause of "T&C not settable": terms could only be changed while draft/approved. Choosing which
    # T&C template prints on the documents is a document-formatting choice, so a terms-only update is allowed
    # for admins/managers in any status (like notes).
    terms_only = (
        (updates.terms_id is not None or updates.invoice_terms_id is not None)
        and all(getattr(updates, f) is None for f in [
            "customer", "location", "electrical", "solar_system", "mounting", "additional",
            "selected_items", "manual_costs", "site_images", "drive_folder_name", "drive_folder_link",
            "drive_folder_id", "site_photos", "site_measurements", "custom_fields", "solar_report", "notes",
            "reference_project_id", "installation_date", "commissioning_date", "project_date", "status"
        ])
    )
    # Staff can only edit their own draft projects (notes are exception — see below)
    if user["role"] == "staff":
        if project["created_by"] != user["id"]:
            raise HTTPException(status_code=403, detail="Access denied")
        if project["status"] != "draft" and not notes_only:
            raise HTTPException(status_code=400, detail="Can only edit draft projects")
    elif user["role"] in ["admin", "manager"]:
        if project["status"] not in editable_statuses and not notes_only and not terms_only:
            raise HTTPException(status_code=400, detail=f"Can only edit projects in: {', '.join(editable_statuses)}")
    
    update_data = {"updated_at": datetime.now(timezone.utc).isoformat()}
    
    if updates.customer:
        update_data["customer"] = updates.customer.model_dump()
    if updates.location:
        update_data["location"] = updates.location.model_dump()
    if updates.electrical:
        update_data["electrical"] = updates.electrical.model_dump()
    if updates.solar_system:
        update_data["solar_system"] = updates.solar_system.model_dump()
    if updates.mounting:
        update_data["mounting"] = updates.mounting.model_dump()
    if updates.additional:
        update_data["additional"] = updates.additional.model_dump()
    if updates.site_images is not None:
        update_data["site_images"] = updates.site_images
    if updates.drive_folder_name is not None:
        update_data["drive_folder_name"] = updates.drive_folder_name
    if updates.drive_folder_link is not None:
        update_data["drive_folder_link"] = updates.drive_folder_link
    if updates.drive_folder_id is not None:
        update_data["drive_folder_id"] = updates.drive_folder_id
    if updates.site_photos is not None:
        # Keeps the stored record (incl. Drive copy state) for photos already on the project
        update_data["site_photos"], update_data["site_photos_pending"] = await _normalise_site_photos(db, updates.site_photos, project.get("site_photos"))
    if updates.site_measurements is not None:
        update_data["site_measurements"] = updates.site_measurements
    if updates.custom_fields is not None:
        update_data["custom_fields"] = updates.custom_fields
    if updates.solar_report is not None:
        update_data["solar_report"] = updates.solar_report
    if updates.terms_id is not None:
        update_data["terms_id"] = updates.terms_id or None
    if updates.invoice_terms_id is not None:
        update_data["invoice_terms_id"] = updates.invoice_terms_id or None
    if updates.reference_project_id is not None:
        update_data["reference_project_id"] = updates.reference_project_id or None
    if updates.installation_date is not None:
        update_data["installation_date"] = updates.installation_date or None
    if updates.commissioning_date is not None:
        update_data["commissioning_date"] = updates.commissioning_date or None
    if updates.project_date is not None and _project_date(updates.project_date):
        update_data["project_date"] = _project_date(updates.project_date)
    if updates.notes is not None:
        update_data["notes"] = updates.notes
    if updates.selected_items is not None:
        update_data["selected_items"] = [_with_line_id(si.model_dump()) for si in updates.selected_items]
    if updates.manual_costs is not None:
        update_data["manual_costs"] = [mc.model_dump() for mc in updates.manual_costs]
    if updates.status and user["role"] in ["admin", "manager"]:
        update_data["status"] = updates.status
    
    # If editing an approved project, revert to submitted for re-approval
    if project["status"] == "approved" and user["role"] in ["admin", "manager"]:
        has_content_changes = any(k in update_data for k in ["customer", "location", "electrical", "solar_system", "mounting", "additional", "site_images", "selected_items", "manual_costs"])
        if has_content_changes and "status" not in update_data:
            update_data["status"] = "submitted"
    
    # Recalculate cost if items changed
    if "selected_items" in update_data or "manual_costs" in update_data or "custom_fields" in update_data:
        sel_items = update_data.get("selected_items", project.get("selected_items", []))
        man_costs = update_data.get("manual_costs", project.get("manual_costs", []))
        update_data["cost_estimation"] = await build_cost_estimation(sel_items, man_costs, update_data.get("custom_fields", project.get("custom_fields")))
    
    await db.projects.update_one(
        {"_id": ObjectId(project_id)},
        {"$set": update_data}
    )
    
    await create_audit_log(
        user["id"], user["name"], "update", "project", project_id
    )
    if update_data.get("site_photos_pending"):
        _drive_sync.schedule(project_id)
    
    return {"message": "Project updated successfully"}

@api_router.post("/projects/{project_id}/notes")
async def append_project_note(project_id: str, payload: ProjectNoteAppend, request: Request):
    """Append a timestamped note entry to the project's notes_history.
    Allowed for any project status — including completed — so the team can keep
    adding service / handover / follow-up updates after delivery."""
    user = await get_current_user(request)
    project = await db.projects.find_one({"_id": ObjectId(project_id), "deleted_at": {"$exists": False}})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    # Staff may only append to their own projects; admin/manager can touch any
    if user["role"] == "staff" and project["created_by"] != user["id"]:
        raise HTTPException(status_code=403, detail="Access denied")
    text = (payload.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Note text is required")
    entry = {
        "id": str(ObjectId()),
        "text": text,
        "author_id": user["id"],
        "author_name": user["name"],
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    await db.projects.update_one(
        {"_id": ObjectId(project_id)},
        {"$push": {"notes_history": entry},
         "$set": {"updated_at": datetime.now(timezone.utc).isoformat()}}
    )
    await create_audit_log(user["id"], user["name"], "append_note", "project", project_id, None, {"len": len(text)})
    return {"message": "Note appended", "entry": entry}

@api_router.post("/projects/{project_id}/submit")
async def submit_project(project_id: str, request: Request):
    user = await get_current_user(request)
    
    project = await db.projects.find_one({"_id": ObjectId(project_id), "deleted_at": {"$exists": False}})
    
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    if user["role"] == "staff" and project["created_by"] != user["id"]:
        raise HTTPException(status_code=403, detail="Access denied")
    
    if project["status"] != "draft":
        raise HTTPException(status_code=400, detail="Only draft projects can be submitted")
    
    await db.projects.update_one(
        {"_id": ObjectId(project_id)},
        {"$set": {
            "status": "submitted",
            "submitted_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat()
        }}
    )
    
    await create_audit_log(
        user["id"], user["name"], "submit", "project", project_id
    )
    
    return {"message": "Project submitted for review"}

@api_router.post("/projects/{project_id}/approve")
async def approve_project(project_id: str, request: Request):
    user = await require_role("admin", "manager")(request)
    
    project = await db.projects.find_one({"_id": ObjectId(project_id), "deleted_at": {"$exists": False}})
    
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    if project["status"] != "submitted":
        raise HTTPException(status_code=400, detail="Only submitted projects can be approved")
    
    await db.projects.update_one(
        {"_id": ObjectId(project_id)},
        {"$set": {
            "status": "approved",
            "approved_by": user["id"],
            "approved_by_name": user["name"],
            "approved_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat()
        }}
    )
    
    await create_audit_log(
        user["id"], user["name"], "approve", "project", project_id
    )
    
    return {"message": "Project approved"}

@api_router.post("/projects/{project_id}/reject")
async def reject_project(project_id: str, request: Request):
    user = await require_role("admin", "manager")(request)
    
    body = await request.json()
    reason = body.get("reason", "No reason provided")
    
    project = await db.projects.find_one({"_id": ObjectId(project_id), "deleted_at": {"$exists": False}})
    
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    if project["status"] != "submitted":
        raise HTTPException(status_code=400, detail="Only submitted projects can be rejected")
    
    await db.projects.update_one(
        {"_id": ObjectId(project_id)},
        {"$set": {
            "status": "rejected",
            "rejected_by": user["id"],
            "rejection_reason": reason,
            "updated_at": datetime.now(timezone.utc).isoformat()
        }}
    )
    
    await create_audit_log(
        user["id"], user["name"], "reject", "project", project_id, None, {"reason": reason}
    )
    
    return {"message": "Project rejected"}

@api_router.post("/projects/{project_id}/complete")
async def complete_project(project_id: str, request: Request):
    user = await require_role("admin", "manager")(request)

    try:
        body = await request.json()
    except Exception:
        body = {}

    # New schema: completion_drive_link + inverter_login (manual entry).
    # completion_media kept for backward-compat.
    completion_media = body.get("completion_media", [])
    completion_drive_link = (body.get("completion_drive_link") or "").strip()
    inverter_login = body.get("inverter_login") or {}
    customer_feedback = body.get("customer_feedback", "")

    # At least one proof of completion: drive link OR legacy media
    if not completion_drive_link and (not completion_media or len(completion_media) == 0):
        raise HTTPException(status_code=400, detail="Completion Drive link is required")
    # Validate drive link format if provided
    if completion_drive_link and not (completion_drive_link.startswith("http://") or completion_drive_link.startswith("https://")):
        raise HTTPException(status_code=400, detail="Completion Drive link must be a valid URL")
    # inverter_login must be a dict if provided
    if inverter_login and not isinstance(inverter_login, dict):
        raise HTTPException(status_code=400, detail="inverter_login must be an object")

    project = await db.projects.find_one({"_id": ObjectId(project_id), "deleted_at": {"$exists": False}})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if project["status"] != "approved":
        raise HTTPException(status_code=400, detail="Only approved projects can be completed")

    update_doc = {
        "status": "completed",
        "completion_media": completion_media,
        "completion_drive_link": completion_drive_link,
        "inverter_login": {
            "url": (inverter_login.get("url") or "").strip(),
            "username": (inverter_login.get("username") or "").strip(),
            "password": (inverter_login.get("password") or "").strip(),
            "notes": (inverter_login.get("notes") or "").strip(),
        } if inverter_login else {},
        "customer_feedback": customer_feedback,
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat()
    }

    await db.projects.update_one({"_id": ObjectId(project_id)}, {"$set": update_doc})
    await create_audit_log(user["id"], user["name"], "complete", "project", project_id)
    return {"message": "Project marked as completed"}

@api_router.put("/projects/{project_id}/reference")
async def update_reference_number(project_id: str, request: Request):
    """Update project reference number (Admin/Manager only)"""
    current_user = await require_role("admin", "manager")(request)
    body = await request.json()
    ref = body.get("reference_number", "").strip()
    if not ref:
        raise HTTPException(status_code=400, detail="Reference number is required")
    project = await db.projects.find_one({"_id": ObjectId(project_id), "deleted_at": {"$exists": False}})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    await db.projects.update_one(
        {"_id": ObjectId(project_id)},
        {"$set": {"reference_number": ref, "updated_at": datetime.now(timezone.utc).isoformat()}}
    )
    await create_audit_log(current_user["id"], current_user["name"], "update", "project_reference", project_id, None, {"reference_number": ref})
    return {"message": "Reference number updated", "reference_number": ref}

@api_router.put("/projects/{project_id}/status")
async def update_project_status(project_id: str, request: Request):
    """Manually change project status (Admin/Manager only)"""
    current_user = await require_role("admin", "manager")(request)
    body = await request.json()
    new_status = body.get("status", "").strip()
    valid_statuses = ["draft", "submitted", "approved", "rejected", "completed"]
    if new_status not in valid_statuses:
        raise HTTPException(status_code=400, detail=f"Invalid status. Must be one of: {', '.join(valid_statuses)}")
    project = await db.projects.find_one({"_id": ObjectId(project_id), "deleted_at": {"$exists": False}})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    old_status = project["status"]
    await db.projects.update_one(
        {"_id": ObjectId(project_id)},
        {"$set": {"status": new_status, "updated_at": datetime.now(timezone.utc).isoformat()}}
    )
    await create_audit_log(current_user["id"], current_user["name"], "update", "project_status", project_id, {"status": old_status}, {"status": new_status})
    return {"message": f"Status changed to {new_status}", "status": new_status}

@api_router.get("/projects/{project_id}/gallery")
async def project_gallery(project_id: str):
    """Public gallery page for site images - used for QR code in PDF"""
    project = await db.projects.find_one({"_id": ObjectId(project_id), "deleted_at": {"$exists": False}})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    site_images = project.get("site_images", [])
    completion_media = project.get("completion_media", [])
    customer_name = project.get("customer", {}).get("name", "Project")
    ref = project.get("reference_number", f"SCR-{str(project['_id'])[-6:].upper()}")
    
    img_tags = ""
    for i, url in enumerate(site_images):
        img_tags += f'<div style="break-inside:avoid;margin-bottom:12px;"><img src="{url}" alt="Site Photo {i+1}" style="width:100%;border-radius:8px;box-shadow:0 2px 8px rgba(0,0,0,.1);" loading="lazy"/><p style="text-align:center;color:#666;font-size:13px;margin:6px 0;">Site Photo {i+1}</p></div>'
    
    media_tags = ""
    for m in completion_media:
        sp = m.get("storage_path", "") if isinstance(m, dict) else ""
        ct = m.get("content_type", "") if isinstance(m, dict) else ""
        fn = m.get("filename", "File") if isinstance(m, dict) else ""
        file_url = f"/api/files/{sp}"
        if ct.startswith("video/"):
            media_tags += f'<div style="break-inside:avoid;margin-bottom:12px;"><video controls style="width:100%;border-radius:8px;" preload="metadata"><source src="{file_url}" type="{ct}"/></video><p style="text-align:center;color:#666;font-size:13px;">{fn}</p></div>'
        elif ct.startswith("image/"):
            media_tags += f'<div style="break-inside:avoid;margin-bottom:12px;"><img src="{file_url}" alt="{fn}" style="width:100%;border-radius:8px;box-shadow:0 2px 8px rgba(0,0,0,.1);" loading="lazy"/><p style="text-align:center;color:#666;font-size:13px;">{fn}</p></div>'
    
    html = f"""<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{customer_name} - Site Gallery</title>
    <style>*{{margin:0;padding:0;box-sizing:border-box}}body{{font-family:system-ui,sans-serif;background:#f8fafc;color:#1e293b;padding:24px;max-width:900px;margin:0 auto}}
    h1{{font-size:1.5rem;margin-bottom:4px}}h2{{font-size:1.1rem;color:#475569;margin:24px 0 12px;border-bottom:2px solid #e2e8f0;padding-bottom:6px}}
    .ref{{color:#64748b;font-size:.9rem;margin-bottom:20px}}.grid{{columns:2;column-gap:16px}}@media(max-width:600px){{.grid{{columns:1}}}}</style></head>
    <body><h1>{customer_name}</h1><p class="ref">{ref} &bull; Sensoper Controls &amp; Renewables</p>"""
    
    if img_tags:
        html += f'<h2>Site Images ({len(site_images)})</h2><div class="grid">{img_tags}</div>'
    if media_tags:
        html += f'<h2>Completion Media</h2><div class="grid">{media_tags}</div>'
    if not img_tags and not media_tags:
        html += '<p style="text-align:center;padding:40px;color:#94a3b8;">No images available for this project.</p>'
    
    html += '</body></html>'
    return HTMLResponse(content=html)

# ================== PROJECT DELETION WORKFLOW ==================

@api_router.post("/projects/{project_id}/request-deletion")
async def request_project_deletion(project_id: str, deletion: DeletionRequestCreate, request: Request):
    """Staff requests deletion, requires manager approval"""
    user = await get_current_user(request)
    
    project = await db.projects.find_one({"_id": ObjectId(project_id), "deleted_at": {"$exists": False}})
    
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    # Staff can only request deletion of their own projects
    if user["role"] == "staff" and project["created_by"] != user["id"]:
        raise HTTPException(status_code=403, detail="Access denied")
    
    # Check for existing pending request
    existing = await db.deletion_requests.find_one({
        "project_id": project_id,
        "status": "pending"
    })
    if existing:
        raise HTTPException(status_code=400, detail="Deletion request already pending")
    
    # Create deletion request
    request_doc = {
        "project_id": project_id,
        "project_name": project["customer"]["name"],
        "requested_by": user["id"],
        "requested_by_name": user["name"],
        "reason": deletion.reason,
        "status": "pending",
        "requested_at": datetime.now(timezone.utc).isoformat()
    }
    
    result = await db.deletion_requests.insert_one(request_doc)
    
    # Update project status
    await db.projects.update_one(
        {"_id": ObjectId(project_id)},
        {"$set": {
            "status": "deletion_requested",
            "updated_at": datetime.now(timezone.utc).isoformat()
        }}
    )
    
    await create_audit_log(
        user["id"], user["name"], "deletion_request", "project", project_id,
        None, {"reason": deletion.reason}
    )
    
    return {"id": str(result.inserted_id), "message": "Deletion request submitted"}

@api_router.get("/deletion-requests")
async def get_deletion_requests(request: Request, status: Optional[str] = None):
    """Get all deletion requests (Manager/Admin only)"""
    user = await require_role("admin", "manager")(request)
    
    query = {}
    if status:
        query["status"] = status
    
    requests = await db.deletion_requests.find(query).sort("requested_at", -1).to_list(100)
    
    return [
        {
            "id": str(r["_id"]),
            "project_id": r["project_id"],
            "project_name": r["project_name"],
            "requested_by": r["requested_by_name"],
            "reason": r["reason"],
            "status": r["status"],
            "requested_at": r["requested_at"],
            "resolved_by": r.get("resolved_by_name"),
            "resolved_at": r.get("resolved_at")
        }
        for r in requests
    ]

@api_router.post("/deletion-requests/{request_id}/approve")
async def approve_deletion(request_id: str, request: Request):
    """Approve deletion request - soft delete the project"""
    user = await require_role("admin", "manager")(request)
    
    del_request = await db.deletion_requests.find_one({"_id": ObjectId(request_id)})
    
    if not del_request:
        raise HTTPException(status_code=404, detail="Deletion request not found")
    
    if del_request["status"] != "pending":
        raise HTTPException(status_code=400, detail="Request already processed")
    
    # Soft delete the project
    await db.projects.update_one(
        {"_id": ObjectId(del_request["project_id"])},
        {"$set": {
            "deleted_at": datetime.now(timezone.utc).isoformat(),
            "deleted_by": user["id"],
            "deleted_by_name": user["name"],
            "status": "deleted"
        }}
    )
    
    # Update deletion request
    await db.deletion_requests.update_one(
        {"_id": ObjectId(request_id)},
        {"$set": {
            "status": "approved",
            "resolved_by": user["id"],
            "resolved_by_name": user["name"],
            "resolved_at": datetime.now(timezone.utc).isoformat()
        }}
    )
    
    await create_audit_log(
        user["id"], user["name"], "deletion_approved", "project", del_request["project_id"]
    )
    
    return {"message": "Deletion approved, project soft-deleted"}

@api_router.post("/deletion-requests/{request_id}/reject")
async def reject_deletion(request_id: str, request: Request):
    """Reject deletion request - restore project status"""
    user = await require_role("admin", "manager")(request)
    
    del_request = await db.deletion_requests.find_one({"_id": ObjectId(request_id)})
    
    if not del_request:
        raise HTTPException(status_code=404, detail="Deletion request not found")
    
    if del_request["status"] != "pending":
        raise HTTPException(status_code=400, detail="Request already processed")
    
    # Restore project status to draft
    await db.projects.update_one(
        {"_id": ObjectId(del_request["project_id"])},
        {"$set": {
            "status": "draft",
            "updated_at": datetime.now(timezone.utc).isoformat()
        }}
    )
    
    # Update deletion request
    await db.deletion_requests.update_one(
        {"_id": ObjectId(request_id)},
        {"$set": {
            "status": "rejected",
            "resolved_by": user["id"],
            "resolved_by_name": user["name"],
            "resolved_at": datetime.now(timezone.utc).isoformat()
        }}
    )
    
    await create_audit_log(
        user["id"], user["name"], "deletion_rejected", "project", del_request["project_id"]
    )
    
    return {"message": "Deletion rejected, project restored"}

@api_router.delete("/projects/{project_id}/force")
async def force_delete_project(project_id: str, request: Request):
    """Admin force delete (hard delete)"""
    user = await require_role("admin")(request)
    
    project = await db.projects.find_one({"_id": ObjectId(project_id)})
    
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    # Hard delete
    await db.projects.delete_one({"_id": ObjectId(project_id)})
    await db.deletion_requests.delete_many({"project_id": project_id})
    
    await create_audit_log(
        user["id"], user["name"], "force_delete", "project", project_id,
        {"customer": project["customer"]["name"]}
    )
    
    return {"message": "Project permanently deleted"}

# ================== AUDIT LOGS ==================

@api_router.get("/audit-logs")
async def get_audit_logs(
    request: Request,
    entity_type: Optional[str] = None,
    action_type: Optional[str] = None,
    user_id: Optional[str] = None,
    limit: int = 100
):
    """Get audit logs (Admin only, Manager limited)"""
    user = await get_current_user(request)
    
    if not role_ok(request, user, "admin","manager"):
        raise HTTPException(status_code=403, detail="Access denied")
    
    query = {}
    
    # Manager can only see project-related logs
    if user["role"] == "manager":
        query["entity_type"] = "project"
    elif entity_type:
        query["entity_type"] = entity_type
    
    if action_type:
        query["action_type"] = action_type
    if user_id:
        query["user_id"] = user_id
    
    logs = await db.audit_logs.find(query).sort("timestamp", -1).limit(limit).to_list(limit)
    
    return [
        {
            "id": str(log["_id"]),
            "user_id": log["user_id"],
            "user_name": log["user_name"],
            "action_type": log["action_type"],
            "entity_type": log["entity_type"],
            "entity_id": log["entity_id"],
            "details": log.get("details"),
            "timestamp": log["timestamp"]
        }
        for log in logs
    ]

# ================== DASHBOARD STATS ==================

@api_router.get("/dashboard/stats")
async def get_dashboard_stats(request: Request):
    user = await get_current_user(request)
    
    query = {"deleted_at": {"$exists": False}}
    if user["role"] == "staff":
        query["created_by"] = user["id"]
    
    # Get project counts by status
    pipeline = [
        {"$match": query},
        {"$group": {"_id": "$status", "count": {"$sum": 1}}}
    ]
    
    status_counts = await db.projects.aggregate(pipeline).to_list(100)
    
    stats = {
        "draft": 0,
        "submitted": 0,
        "approved": 0,
        "rejected": 0,
        "completed": 0,
        "deletion_requested": 0,
        "total": 0
    }
    
    for item in status_counts:
        if item["_id"] in stats:
            stats[item["_id"]] = item["count"]
            stats["total"] += item["count"]
    
    # Revenue — the same definition as the CEO dashboard and the investor view: won projects (approved + completed)
    # plus direct sales. (It used to count completed projects only while the Home card said "approved + done".)
    revenue_pipeline = [
        {"$match": {**query, "status": {"$in": ["approved", "completed"]}}},
        {"$group": {"_id": None, "total": {"$sum": "$cost_estimation.total_cost"}}}
    ]
    revenue_result = await db.projects.aggregate(revenue_pipeline).to_list(1)
    stats["project_revenue"] = round(revenue_result[0]["total"], 2) if revenue_result else 0
    sales_q = {"status": {"$ne": "cancelled"}, **({"sold_by": user["id"]} if user["role"] == "staff" else {})}
    stats["direct_sales_revenue"] = round(sum(_s.get("grand_total", 0) or 0 for _s in await db.sales.find(sales_q, {"grand_total": 1}).to_list(10000)), 2)
    stats["total_revenue"] = round(stats["project_revenue"] + stats["direct_sales_revenue"], 2)
    
    # Conversion rate — based on real leads (drafts excluded; they are work-in-progress, not leads)
    leads = stats["total"] - stats["draft"]
    if leads > 0:
        stats["conversion_rate"] = round((stats["completed"] / leads) * 100, 1)
    else:
        stats["conversion_rate"] = 0
    
    # Pending deletion requests count (for managers/admins)
    if user["role"] in ["admin", "manager"]:
        pending_deletions = await db.deletion_requests.count_documents({"status": "pending"})
        stats["pending_deletions"] = pending_deletions
        
        # Pending approvals count
        stats["pending_approvals"] = await _unified_pending_approvals()
        from location_review import UNRESOLVED_Q as _UNRESOLVED_Q
        stats["location_review_count"] = await db.projects.count_documents(_UNRESOLVED_Q)
        
        # Low stock alerts count — scoped to the user's assigned location(s)
        loc_filter = location_scope_filter(user)
        low_stock_match = {"$expr": {"$lte": ["$quantity", "$reorder_level"]}}
        if loc_filter:
            low_stock_match.update(loc_filter)
        low_stock_pipeline = [
            {"$match": low_stock_match}
        ]
        low_stock_items = await db.inventory_items.aggregate(low_stock_pipeline).to_list(100)
        stats["low_stock_alerts"] = len(low_stock_items)
    # New enquiries from the website, for the menu badge (anyone who can open the Website page)
    if user["role"] == "admin" or await check_module_permission(user, "module_website", "view"):
        stats["website_leads"] = await db.website_leads.count_documents({"status": "new"})
    # Leads: my follow-ups due today or overdue, plus new leads nobody has taken (the Leads menu badge)
    if user["role"] == "admin" or await check_module_permission(user, "module_leads", "view"):
        from crm import today_ist as _crm_today  # noqa: E402
        _open = ["new", "contacted", "site_visit", "quoted"]
        stats["leads_due"] = await db.website_leads.count_documents({"status": {"$in": _open}, "$or": [
            {"assigned_to": user["id"], "follow_up_on": {"$lte": _crm_today(), "$nin": [None, ""]}},
            {"status": "new", "$or": [{"assigned_to": {"$in": [None, ""]}}, {"assigned_to": {"$exists": False}}]}]})
    
    return stats

# ================== CEO DASHBOARD ==================

@api_router.get("/dashboard/ceo")
async def get_ceo_dashboard(request: Request, location_id: Optional[str] = None, date_from: Optional[str] = None, date_to: Optional[str] = None):
    user = await get_current_user(request)
    if not role_ok(request, user, "admin","manager"):
        raise HTTPException(status_code=403, detail="CEO dashboard is admin/manager only")
    
    loc_filter = location_scope_filter(user, location_id)
    query = {"deleted_at": {"$exists": False}, **loc_filter}
    # Iter 60 — arbitrary date range (inclusive, by project created_at); omitted = all time
    for d in (date_from, date_to):
        if d:
            try:
                datetime.strptime(d[:10], "%Y-%m-%d")
            except ValueError:
                raise HTTPException(status_code=400, detail="date_from / date_to must be YYYY-MM-DD")
    if date_from or date_to:
        rng = {}
        if date_from: rng["$gte"] = date_from[:10]
        if date_to: rng["$lte"] = date_to[:10] + "T23:59:59.999999"
        query["created_at"] = rng
    effective_location_id = loc_filter.get("location_id") if isinstance(loc_filter.get("location_id"), str) else location_id
    all_projects = await db.projects.find(query).to_list(5000)
    
    # Status counts
    status_counts = {}
    for p in all_projects:
        s = p.get("status", "draft")
        status_counts[s] = status_counts.get(s, 0) + 1
    
    total = len(all_projects)
    completed = status_counts.get("completed", 0)
    approved = status_counts.get("approved", 0)
    
    # Revenue & Profit
    total_revenue = sum(p.get("cost_estimation", {}).get("total_cost", 0) for p in all_projects if p.get("status") in ["completed", "approved"])
    # Iter 39 Change 1c: include direct sales revenue
    sales_docs = await db.sales.find({"status": {"$ne": "cancelled"}}).to_list(10000)
    direct_sales_revenue = sum(s.get("grand_total", 0) for s in sales_docs)
    direct_sales_margin = sum(sum(l.get("margin_amount", 0) for l in (s.get("lines") or [])) for s in sales_docs)
    # Iter 46 Change 2: ecommerce revenue is tracked separately — never blended into the
    # headline total_revenue number so it stays independently identifiable on the dashboard.
    ecommerce_docs = await db.ecommerce_orders.find({"order_status": {"$nin": ["cancelled", "returned"]}}).to_list(10000)
    ecommerce_revenue = sum(o.get("order_total", 0) for o in ecommerce_docs)
    ecommerce_commission = sum(o.get("commission_total", 0) for o in ecommerce_docs)
    project_revenue = total_revenue
    total_revenue = project_revenue + direct_sales_revenue
    from project_numbers import project_margin as _pm
    total_margin = sum(_pm(p) for p in all_projects if p.get("status") in ["completed", "approved"]) + direct_sales_margin  # same as the investor view
    
    # Conversion rate — proportion of real leads (drafts excluded) that became wins (approved + completed)
    drafts = status_counts.get("draft", 0)
    leads = total - drafts
    wins = approved + completed
    conversion_rate = round((wins / leads) * 100, 1) if leads > 0 else 0
    
    # Monthly revenue trend (last 12 months)
    from collections import defaultdict
    monthly_revenue = defaultdict(float)
    monthly_projects = defaultdict(int)
    for p in all_projects:
        created = p.get("created_at", "")
        if created:
            month_key = created[:7]  # YYYY-MM
            monthly_projects[month_key] += 1
            if p.get("status") in ["completed", "approved"]:
                monthly_revenue[month_key] += p.get("cost_estimation", {}).get("total_cost", 0)
    
    sorted_months = sorted(monthly_revenue.keys())[-12:]
    revenue_trend = [{"month": m, "revenue": round(monthly_revenue.get(m, 0)), "projects": monthly_projects.get(m, 0)} for m in sorted_months]
    
    # Sales funnel
    funnel = {
        "total_leads": total - drafts,
        "quotes_generated": sum(1 for p in all_projects if p.get("status") != "draft"),
        "approved": approved + completed,
        "completed": completed
    }
    
    # Top staff
    staff_perf = defaultdict(lambda: {"name": "", "count": 0, "revenue": 0})
    for p in all_projects:
        uid = p.get("created_by", "")
        staff_perf[uid]["name"] = p.get("created_by_name", "Unknown")
        staff_perf[uid]["count"] += 1
        if p.get("status") in ["completed", "approved"]:
            staff_perf[uid]["revenue"] += p.get("cost_estimation", {}).get("total_cost", 0)
    top_staff = sorted(staff_perf.values(), key=lambda x: x["revenue"], reverse=True)[:5]
    
    # Inventory value
    inv_items = await db.inventory_items.find(loc_filter).to_list(1000)
    inventory_value = sum(i.get("unit_price", 0) * i.get("quantity", 0) for i in inv_items)
    low_stock = sum(1 for i in inv_items if i.get("quantity", 0) <= i.get("reorder_level", 5))
    
    # Pending approvals
    pending_approvals = await _unified_pending_approvals()
    
    # Customer credit data
    credits = await db.customer_credits.find({"status": {"$ne": "closed"}}).to_list(500)
    total_outstanding = sum(c.get("balance", 0) for c in credits)
    overdue_credits = [c for c in credits if c.get("status") == "overdue"]
    overdue_amount = sum(c.get("balance", 0) for c in overdue_credits)
    # Top 5 debtors
    top_debtors = sorted(credits, key=lambda x: x.get("balance", 0), reverse=True)[:5]
    top_debtors_list = [{"name": c.get("customer_name", ""), "balance": round(c.get("balance", 0)), "status": c.get("status", "")} for c in top_debtors]
    # Aging
    credit_aging = {"0_30": 0, "30_60": 0, "60_plus": 0}
    for c in credits:
        created = c.get("created_at", "")
        if created:
            try:
                created_dt = datetime.fromisoformat(created.replace("Z", "+00:00"))
                days = (datetime.now(timezone.utc) - created_dt).days
                if days <= 30: credit_aging["0_30"] += c.get("balance", 0)
                elif days <= 60: credit_aging["30_60"] += c.get("balance", 0)
                else: credit_aging["60_plus"] += c.get("balance", 0)
            except (ValueError, TypeError):
                pass
    
    return {
        "kpis": {
            "total_revenue": round(total_revenue),
            "total_profit": round(total_margin),
            "conversion_rate": conversion_rate,
            "wins": wins,
            "approved_projects": approved,
            "active_projects": status_counts.get("submitted", 0) + status_counts.get("approved", 0),
            "completed_projects": completed,
            "pending_approvals": pending_approvals,
            "inventory_value": round(inventory_value),
            "low_stock_alerts": low_stock,
            "total_projects": total,
            "total_outstanding": round(total_outstanding),
            "overdue_amount": round(overdue_amount)
        },
        "status_distribution": [{"name": k, "value": v} for k, v in status_counts.items()],
        "revenue_trend": revenue_trend,
        "sales_funnel": funnel,
        "top_staff": top_staff,
        "credit_data": {
            "total_outstanding": round(total_outstanding),
            "overdue_amount": round(overdue_amount),
            "top_debtors": top_debtors_list,
            "aging": credit_aging
        },
        "accounts_summary": await _ceo_accounts_summary(),
        "readings_summary": await _ceo_readings_summary(),
        "health_score": await _ceo_health_score(all_projects, credits, inv_items, pending_approvals, effective_location_id),
        "period": {"from": date_from[:10] if date_from else None, "to": date_to[:10] if date_to else None, "all_time": not (date_from or date_to)},
        "target": _resolve_target(await _get_health_config(), effective_location_id),
        "direct_sales": {
            "revenue": direct_sales_revenue,
            "margin": direct_sales_margin,
            "count": len(sales_docs),
        },
        "ecommerce": {
            "revenue": round(ecommerce_revenue, 2),
            "commission": round(ecommerce_commission, 2),
            "net_revenue": round(ecommerce_revenue - ecommerce_commission, 2),
            "count": len(ecommerce_docs),
        },
        "project_revenue": project_revenue,
        "consolidated": not loc_filter,
        # Iter 50 §3 — only on the consolidated view; a single-location report has nothing to rank against
        "top_locations": _compute_top_locations(all_projects, await db.locations.find({"active": {"$ne": False}}).to_list(500)) if not loc_filter else None,
    }


@api_router.get("/projects-cost-audit")
async def projects_cost_audit(request: Request, recompute: bool = False):
    """Iter 51 — which existing projects were built with the old add-ons-only total (base system missing)?
    Read-only by default; `recompute=true` (admin) rebuilds cost_estimation with the corrected maths."""
    user = await require_role("admin", "manager")(request)
    docs = await db.projects.find({"deleted_at": {"$exists": False}}, {"customer.name": 1, "status": 1, "cost_estimation": 1, "custom_fields.proposed_solution": 1, "selected_items": 1, "manual_costs": 1, "created_at": 1}).to_list(20000)
    affected, ok, no_system = [], 0, 0
    for p in docs:
        ce = p.get("cost_estimation") or {}
        sys_cost = _system_from_custom_fields(p.get("custom_fields"))["system_cost"]
        if sys_cost <= 0:
            no_system += 1
            continue
        if ce.get("system_cost") is None:   # stored total predates the fix → understated by the base system
            affected.append({"id": str(p["_id"]), "customer": (p.get("customer") or {}).get("name"), "status": p.get("status"), "created_at": p.get("created_at"),
                             "stored_total": ce.get("total_cost", 0), "missing_system_cost": round(sys_cost, 2)})
        else:
            ok += 1
    fixed = 0
    if recompute and affected:
        if user["role"] != "admin":
            raise HTTPException(status_code=403, detail="Recompute is admin only")
        for a in affected:
            p = await db.projects.find_one({"_id": ObjectId(a["id"])})
            new_ce = await build_cost_estimation(p.get("selected_items", []), p.get("manual_costs", []), p.get("custom_fields"))
            await db.projects.update_one({"_id": p["_id"]}, {"$set": {"cost_estimation": new_ce, "updated_at": datetime.now(timezone.utc).isoformat()}})
            await create_audit_log(user["id"], user["name"], "cost_recomputed", "project", a["id"], {"total_cost": a["stored_total"]}, {"total_cost": new_ce["total_cost"]})
            fixed += 1
    return {"total_projects": len(docs), "with_base_system": len(affected) + ok, "already_correct": ok, "affected": len(affected),
            "no_calculator_result": no_system, "understated_by_total": round(sum(a["missing_system_cost"] for a in affected), 2),
            "recomputed": fixed, "affected_projects": affected[:200]}


@api_router.get("/dashboard/monthly-target")
async def get_monthly_target(request: Request, location_id: Optional[str] = None):
    """Iter 50 §1 — Target / Achieved / Remaining for the current month, same target as the Health
    Score and same current-month revenue as the CEO Dashboard. Location: explicit param (admins),
    else the user's default/only location, else company-wide."""
    user = await get_current_user(request)
    if not location_id and user.get("role") != "admin":
        scope = user.get("location_ids") or []
        location_id = user.get("default_location_id") or (scope[0] if len(scope) == 1 else None)
    loc_filter = location_scope_filter(user, location_id)
    projects = await db.projects.find({"deleted_at": {"$exists": False}, **loc_filter}, {"status": 1, "created_at": 1, "cost_estimation.total_cost": 1}).to_list(10000)
    cfg = await _get_health_config()
    result = _compute_monthly_target(projects, cfg, location_id if loc_filter else None)
    if location_id:
        loc = await db.locations.find_one({"_id": ObjectId(location_id)}) if ObjectId.is_valid(location_id) else None
        result["location_name"] = loc.get("name") if loc else None
    return result


# ================== CEO HEALTH SCORE ==================
from dashboard_target import compute_monthly_target as _compute_monthly_target, compute_top_locations as _compute_top_locations
from health import compute_pillars as _compute_health_pillars, DEFAULT_HEALTH_CONFIG
from dashboard_target import resolve_target as _resolve_target  # noqa: E402


async def _get_health_config():
    doc = await db.health_config.find_one({"_id": "singleton"})
    if not doc:
        await db.health_config.insert_one(dict(DEFAULT_HEALTH_CONFIG))
        return dict(DEFAULT_HEALTH_CONFIG)
    return doc


async def _ceo_health_score(all_projects, credits, inv_items, pending_approvals_count, location_id: Optional[str] = None):
    cfg = await _get_health_config()
    # Iter 60 fix — the Health Score read targets.monthly_revenue_target directly and ignored health_config.location_targets,
    # so a location-scoped CEO view was graded against the company-wide number. Resolve the location's own target first.
    resolved = _resolve_target(cfg, location_id)
    cfg = {**cfg, "targets": {**(cfg.get("targets") or {}), "monthly_revenue_target": resolved["target"]}, "target_source": resolved["source"]}
    # Fetch approvals list, daily_updates & weekly_audits + brand_returns for the pillars
    approvals_docs = await db.approvals.find({}).to_list(500)
    daily_updates_docs = await db.daily_updates.find({}).to_list(500)
    audit_docs = await db.weekly_audits.find({}).to_list(200)
    return_docs = await db.brand_returns.find({}).to_list(500)
    return _compute_health_pillars(
        projects=all_projects, credits=credits, inv_items=inv_items,
        approvals=approvals_docs, health_cfg=cfg,
        daily_updates=daily_updates_docs, weekly_audits=audit_docs, brand_returns=return_docs
    )


@api_router.get("/dashboard/health/config")
async def get_health_config_api(request: Request):
    await get_current_user(request)
    cfg = await _get_health_config()
    cfg.pop("_id", None)
    return cfg


@api_router.put("/dashboard/health/config")
async def update_health_config_api(payload: Dict[str, Any], request: Request):
    await require_role("admin")(request)
    payload.pop("_id", None)
    payload["updated_at"] = datetime.now(timezone.utc).isoformat()
    await db.health_config.update_one({"_id": "singleton"}, {"$set": payload}, upsert=True)
    doc = await db.health_config.find_one({"_id": "singleton"})
    doc.pop("_id", None)
    return doc


@api_router.post("/dashboard/health/snapshot")
async def snapshot_health(request: Request):
    """Persist the current health score as a monthly datapoint. Idempotent per month."""
    user = await require_role("admin", "manager")(request)
    query = {"deleted_at": {"$exists": False}}
    projects = await db.projects.find(query).to_list(5000)
    credits = await db.customer_credits.find({}).to_list(2000)
    inv_items = await db.inventory_items.find({}).to_list(2000)
    approvals = await db.approvals.count_documents({"status": "pending"})
    hs = await _ceo_health_score(projects, credits, inv_items, approvals)
    month_key = datetime.now(timezone.utc).strftime("%Y-%m")
    snap = {
        "month": month_key,
        "score": hs["score"], "band": hs["band"], "verdict": hs["verdict"],
        "pillars": hs["pillars"], "weakest_pillar": hs["weakest_pillar"],
        "created_by": user["id"], "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.health_snapshots.update_one({"month": month_key}, {"$set": snap}, upsert=True)
    return {"month": month_key, "score": hs["score"], "message": "snapshot saved"}


@api_router.get("/dashboard/health/history")
async def get_health_history(request: Request, months: int = 12):
    await get_current_user(request)
    docs = await db.health_snapshots.find({}).sort("month", -1).limit(months).to_list(months)
    docs.reverse()
    return [{k: v for k, v in d.items() if k != "_id"} for d in docs]


# ================== EXPANSION MODULE ==================
from expansion import compute_district_scores as _compute_districts, \
    simulate_breakeven as _simulate_be, DEFAULT_EXPANSION_CONFIG


async def _get_expansion_config():
    doc = await db.expansion_config.find_one({"_id": "singleton"})
    if not doc:
        await db.expansion_config.insert_one(dict(DEFAULT_EXPANSION_CONFIG))
        return dict(DEFAULT_EXPANSION_CONFIG)
    return doc


@api_router.get("/expansion/overview")
async def expansion_overview(request: Request, state: Optional[str] = None):
    user = await get_current_user(request)
    if not role_ok(request, user, "admin","manager"):
        raise HTTPException(status_code=403, detail="Expansion module is admin/manager only")
    cfg = await _get_expansion_config()
    projects = await db.projects.find({"deleted_at": {"$exists": False}}).to_list(5000)
    credits = await db.customer_credits.find({}).to_list(2000)
    returns = await db.brand_returns.find({}).to_list(500)
    branches = await db.branches.find({}).to_list(200)
    result = _compute_districts(projects, credits, returns, branches, cfg)
    if state:
        result["districts"] = [d for d in result["districts"] if d["state"] == state]
    return result


@api_router.get("/expansion/district/{district}")
async def expansion_district(district: str, request: Request):
    user = await get_current_user(request)
    if not role_ok(request, user, "admin","manager"):
        raise HTTPException(status_code=403, detail="Forbidden")
    cfg = await _get_expansion_config()
    projects = await db.projects.find({"deleted_at": {"$exists": False}}).to_list(5000)
    credits = await db.customer_credits.find({}).to_list(2000)
    returns = await db.brand_returns.find({}).to_list(500)
    branches = await db.branches.find({}).to_list(200)
    all_ = _compute_districts(projects, credits, returns, branches, cfg)
    match = next((d for d in all_["districts"] if d["district"].lower() == district.lower()), None)
    if not match:
        raise HTTPException(status_code=404, detail="District not found")
    return match


class BreakEvenSimRequest(BaseModel):
    district: Optional[str] = None
    monthly_run_rate: float = 0
    monthly_branch_cost: float = 250000
    setup_capex: float = 1500000
    target_margin_pct: float = 20
    current_monthly_projects: float = 0
    current_avg_ticket: float = 300000


@api_router.post("/expansion/simulate")
async def expansion_simulate(payload: BreakEvenSimRequest, request: Request):
    user = await get_current_user(request)
    if not role_ok(request, user, "admin","manager"):
        raise HTTPException(status_code=403, detail="Forbidden")
    return _simulate_be(
        monthly_run_rate=payload.monthly_run_rate,
        target_margin_pct=payload.target_margin_pct,
        monthly_branch_cost=payload.monthly_branch_cost,
        setup_capex=payload.setup_capex,
        current_monthly_projects=payload.current_monthly_projects,
        current_avg_ticket=payload.current_avg_ticket,
    )


@api_router.get("/expansion/config")
async def expansion_get_config(request: Request):
    await get_current_user(request)
    cfg = await _get_expansion_config()
    cfg.pop("_id", None)
    return cfg


@api_router.put("/expansion/config")
async def expansion_update_config(payload: Dict[str, Any], request: Request):
    await require_role("admin")(request)
    payload.pop("_id", None)
    payload["updated_at"] = datetime.now(timezone.utc).isoformat()
    await db.expansion_config.update_one({"_id": "singleton"}, {"$set": payload}, upsert=True)
    doc = await db.expansion_config.find_one({"_id": "singleton"})
    doc.pop("_id", None)
    return doc


# ── Branches CRUD ──
@api_router.get("/expansion/branches")
async def list_branches(request: Request):
    await get_current_user(request)
    docs = await db.branches.find({}).sort("name", 1).to_list(200)
    return [{**{k: v for k, v in d.items() if k != "_id"}, "id": str(d["_id"])} for d in docs]


@api_router.post("/expansion/branches")
async def create_branch(payload: Dict[str, Any], request: Request):
    await require_role("admin", "manager")(request)
    payload["created_at"] = datetime.now(timezone.utc).isoformat()
    if not payload.get("name"):
        raise HTTPException(status_code=400, detail="name is required")
    r = await db.branches.insert_one(payload)
    return {"id": str(r.inserted_id), "message": "Branch added"}


@api_router.put("/expansion/branches/{branch_id}")
async def update_branch(branch_id: str, payload: Dict[str, Any], request: Request):
    user = await require_role("admin", "manager")(request)
    payload.pop("_id", None); payload.pop("id", None)
    payload["updated_at"] = datetime.now(timezone.utc).isoformat()
    old = await db.branches.find_one({"_id": ObjectId(branch_id)})
    r = await db.branches.update_one({"_id": ObjectId(branch_id)}, {"$set": payload})
    if r.matched_count == 0:
        raise HTTPException(status_code=404, detail="Branch not found")
    if old and payload.get("name") and old.get("name") != payload.get("name"):
        await create_audit_log(user["id"], user["name"], "branch_renamed", "branch", branch_id,
                                {"name": old.get("name")}, {"name": payload.get("name")})
    return {"message": "Branch updated"}


@api_router.delete("/expansion/branches/{branch_id}")
async def delete_branch(branch_id: str, request: Request):
    await require_role("admin", "manager")(request)
    r = await db.branches.delete_one({"_id": ObjectId(branch_id)})
    if r.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Branch not found")
    return {"message": "Branch deleted"}


async def _ceo_accounts_summary():
    """Latest snapshot per account_entries type for CEO Dashboard cards."""
    out = {}
    for t in ("account_balance",):
        latest = await db.account_entries.find_one({"entry_type": t}, sort=[("entry_date", -1), ("created_at", -1)])
        if latest:
            out[t] = {
                "amount": latest.get("amount", 0),
                "entry_date": latest.get("entry_date"),
                "description": latest.get("description", ""),
                "entered_by": latest.get("entered_by", ""),
                "updated_at": latest.get("updated_at") or latest.get("created_at")
            }
        else:
            out[t] = {"amount": 0, "entry_date": None, "description": "", "entered_by": "", "updated_at": None}
    out["cash_on_hand"] = await cash_summary_card(db)
    # Month-to-date expense + GST totals
    today_utc = datetime.now(timezone.utc)
    month_start = today_utc.strftime("%Y-%m-01")
    op_exp_total = 0.0
    gst_input_total = 0.0
    gst_paid_total = 0.0
    async for d in db.account_entries.find({"entry_type": "operational_expense", "entry_date": {"$gte": month_start}}):
        op_exp_total += float(d.get("amount", 0))
    async for d in db.account_entries.find({"entry_type": "gst_input", "entry_date": {"$gte": month_start}}):
        gst_input_total += float(d.get("amount", 0))
    async for d in db.account_entries.find({"entry_type": "gst_paid", "entry_date": {"$gte": month_start}}):
        gst_paid_total += float(d.get("amount", 0))
    out["operational_expense_mtd"] = round(op_exp_total, 2)
    out["gst_input_mtd"] = round(gst_input_total, 2)
    out["gst_paid_mtd"] = round(gst_paid_total, 2)
    out["gst_net_mtd"] = round(gst_paid_total - gst_input_total, 2)  # net liability (positive = owed to govt)
    # 30-day cash history
    docs = await db.account_entries.find({"entry_type": "cash_on_hand"}).sort("entry_date", -1).limit(30).to_list(30)
    out["cash_history"] = [{"date": d.get("entry_date"), "amount": d.get("amount", 0)} for d in reversed(docs)]
    today_ist = datetime.now(timezone(timedelta(hours=5, minutes=30))).date().isoformat()
    if out["cash_on_hand"]["movements"] or not out["cash_history"]:
        out["cash_history"].append({"date": today_ist, "amount": out["cash_on_hand"]["amount"]})   # where the counts stand today
    return out

async def _ceo_readings_summary():
    docs = await db.readings.find({}).to_list(5000)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    active = completed = overdue = 0
    for d in docs:
        end_date = _compute_end_date(d.get("start_date", ""), d.get("days", 0))
        s = d.get("status", "active")
        if s == "active" and end_date and end_date < today:
            s = "overdue"
        if s == "active": active += 1
        elif s == "completed": completed += 1
        elif s == "overdue": overdue += 1
    return {"total": len(docs), "active": active, "completed": completed, "overdue": overdue}

# ================== REPORTS ENGINE (8 Consolidated Reports) ==================

async def _get_filtered_projects(query_base, date_from, date_to, system_type, status, customer, staff, project_id):
    query = {**query_base, "deleted_at": {"$exists": False}}
    if date_from:
        query["created_at"] = {"$gte": date_from}
    if date_to:
        query.setdefault("created_at", {})
        if isinstance(query["created_at"], dict):
            query["created_at"]["$lte"] = date_to + "T23:59:59"
        else:
            query["created_at"] = {"$gte": query["created_at"], "$lte": date_to + "T23:59:59"}
    if system_type and system_type != "all":
        query["solar_system.system_type"] = system_type
    if status and status != "all":
        query["status"] = status
    if customer:
        query["customer.name"] = {"$regex": re.escape(customer), "$options": "i"}
    if staff:
        query["created_by_name"] = {"$regex": re.escape(staff), "$options": "i"}
    if project_id:
        query["_id"] = ObjectId(project_id)
    return await db.projects.find(query).to_list(5000)

@api_router.get("/reports/{report_type}")
async def get_report(report_type: str, request: Request, date_from: str = None, date_to: str = None, system_type: str = None, status: str = None, project_id: str = None, tab: str = None, movement_type: str = None, location_id: str = None, district: str = None, speciality: str = None, platform_id: str = None, category: str = None, supplier: str = None):
    user = await get_current_user(request)
    if not role_ok(request, user, "admin","manager"):
        raise HTTPException(status_code=403, detail="Reports are admin/manager only")
    loc_filter = location_scope_filter(user, location_id)
    if report_type == "brand_returns":
        from reports_brand_returns import brand_returns_report  # noqa: E402
        return await brand_returns_report(db, date_from, date_to, supplier, category, loc_filter)
    projects = await _get_filtered_projects(loc_filter, date_from, date_to, system_type, status, None, None, project_id)
    inv_items = await db.inventory_items.find(loc_filter).to_list(1000)
    from collections import defaultdict, Counter

    # === 1. SALES & REVENUE ===
    if report_type == "sales_revenue":
        total_quotes = len(projects)
        approved = sum(1 for p in projects if p.get("status") in ["approved", "completed"])
        rejected = sum(1 for p in projects if p.get("status") == "rejected")
        revenue = sum(p.get("cost_estimation", {}).get("total_cost", 0) for p in projects if p.get("status") in ["approved", "completed"])
        # Lead sources
        sources = defaultdict(lambda: {"leads": 0, "converted": 0, "revenue": 0})
        for p in projects:
            src = p.get("custom_fields", {}).get("customer", {}).get("referral_source", "Direct")
            sources[src]["leads"] += 1
            if p.get("status") in ["approved", "completed"]:
                sources[src]["converted"] += 1
                sources[src]["revenue"] += p.get("cost_estimation", {}).get("total_cost", 0)
        lead_rows = [{"source": k, "leads": v["leads"], "converted": v["converted"], "conversion_rate": round((v["converted"]/v["leads"])*100,1) if v["leads"] else 0, "revenue": round(v["revenue"])} for k,v in sources.items()]
        tabs_data = {
            "overview": {"rows": [{"customer": p.get("customer",{}).get("name",""), "ref": p.get("reference_number",""), "status": p.get("status",""), "total": round(p.get("cost_estimation",{}).get("total_cost",0)), "date": p.get("created_at","")[:10]} for p in projects]},
            "lead_sources": {"rows": sorted(lead_rows, key=lambda x: x["revenue"], reverse=True)}
        }
        chart_data = [{"name": "Approved/Won", "value": approved}, {"name": "Rejected", "value": rejected}, {"name": "Pending", "value": total_quotes - approved - rejected}]
        return {"title": "Sales & Revenue Report", "summary": {"total_quotes": total_quotes, "approved": approved, "conversion_rate": round((approved/total_quotes)*100,1) if total_quotes else 0, "revenue": round(revenue)}, "rows": tabs_data.get(tab or "overview", tabs_data["overview"])["rows"], "tabs": list(tabs_data.keys()), "chart_data": [c for c in chart_data if c["value"]>0]}

    # === 2. PROFIT & LEAKAGE ===
    elif report_type == "profit_leakage":
        settings = await db.settings.find_one({"type": "thresholds"}) or {}
        min_margin = settings.get("min_margin_pct", 8)
        rows = []
        total_cost = total_selling = total_margin = total_leakage = 0
        for p in projects:
            ce = p.get("cost_estimation", {})
            selling = ce.get("total_cost", 0)
            margin = ce.get("margin_total", 0)
            gst = ce.get("gst_total", 0)
            base = selling - margin - gst
            margin_pct = round((margin/selling)*100,1) if selling else 0
            alert = ""
            leak = 0
            if margin_pct < min_margin and selling > 0:
                alert = f"Low margin ({margin_pct}% < {min_margin}%)"
                leak = round((min_margin - margin_pct) / 100 * selling)
            rows.append({"customer": p.get("customer",{}).get("name",""), "ref": p.get("reference_number",""), "base_cost": round(base), "selling": round(selling), "margin": round(margin), "margin_pct": margin_pct, "gst": round(gst), "alert": alert, "leakage": leak})
            total_cost += base; total_selling += selling; total_margin += margin; total_leakage += leak
        # Material variance tab
        usage_logs = await db.material_usage_logs.find().to_list(5000)
        item_data = defaultdict(lambda: {"est": 0, "act": 0, "waste": 0})
        for log in usage_logs:
            item_data[log.get("item_name","")]["est"] += log.get("estimated_qty",0)
            item_data[log.get("item_name","")]["act"] += log.get("actual_qty",0)
            item_data[log.get("item_name","")]["waste"] += log.get("wastage",0)
        variance_rows = [{"item": k, "estimated": round(v["est"],1), "actual": round(v["act"],1), "variance": round(v["act"]-v["est"],1), "wastage": round(v["waste"],1)} for k,v in item_data.items()]
        # Iter 54: implied carrying cost of overdue customer credit (reporting only — never invoiced)
        from credit_interest import load_rate_inputs, annotate_credit
        _ri = await load_rate_inputs(db)
        credit_rows = []
        credit_by_customer = defaultdict(lambda: {"balance": 0.0, "interest_cost": 0.0, "records": 0})
        total_credit_interest = 0.0
        async for c in db.customer_credits.find({"status": {"$ne": "closed"}}):
            ann = annotate_credit(c, _ri["default_pct"], _ri["customer_rates"])
            if ann["days_overdue"] <= 0:
                continue
            credit_rows.append({"customer": c.get("customer_name", ""), "invoice": c.get("invoice_ref", ""), "project_ref": c.get("project_ref", ""), "balance": round(c.get("balance", 0)),
                                "due_date": c.get("due_date", ""), "days_overdue": ann["days_overdue"], "monthly_rate_pct": ann["effective_monthly_pct"],
                                "rate_source": ann["rate_source"], "interest_cost": round(ann["interest_cost"])})
            agg = credit_by_customer[c.get("customer_name", "")]
            agg["balance"] += c.get("balance", 0); agg["interest_cost"] += ann["interest_cost"]; agg["records"] += 1
            total_credit_interest += ann["interest_cost"]
        credit_rows.sort(key=lambda r: -r["interest_cost"])
        customer_rows = sorted([{"customer": k, "records": v["records"], "balance": round(v["balance"]), "interest_cost": round(v["interest_cost"])} for k, v in credit_by_customer.items()], key=lambda r: -r["interest_cost"])
        tabs_data = {"profit": {"rows": rows}, "material_variance": {"rows": variance_rows if variance_rows else [{"item": "No data", "estimated": 0, "actual": 0, "variance": 0, "wastage": 0}]},
                     "credit_interest": {"rows": credit_rows}, "credit_by_customer": {"rows": customer_rows}}
        chart_data = [{"name": "Base Cost", "value": round(total_cost)}, {"name": "Margin", "value": round(total_margin)}, {"name": "GST", "value": round(total_selling-total_cost-total_margin)}, {"name": "Leakage", "value": round(total_leakage)}, {"name": "Credit Interest", "value": round(total_credit_interest)}]
        return {"title": "Profit & Leakage Report", "summary": {"total_selling": round(total_selling), "total_margin": round(total_margin), "avg_margin_pct": round((total_margin/total_selling)*100,1) if total_selling else 0, "total_leakage": round(total_leakage),
                                                                "credit_interest_cost": round(total_credit_interest), "credit_interest_rate_pct": _ri["default_pct"]},
                "rows": tabs_data.get(tab or "profit", tabs_data["profit"])["rows"], "tabs": list(tabs_data.keys()), "chart_data": [c for c in chart_data if c["value"]>0]}

    # === 3. PROJECT EXECUTION ===
    elif report_type == "project_execution":
        rows = []
        for p in projects:
            el = p.get("electrical", {})
            ss = p.get("solar_system", {})
            created = p.get("created_at", "")[:10]
            updated = p.get("updated_at", "")[:10]
            is_complete = p.get("status") == "completed"
            rows.append({"customer": p.get("customer",{}).get("name",""), "ref": p.get("reference_number",""), "status": p.get("status",""), "system_type": ss.get("system_type",""), "kw": el.get("sanction_load_kw",0), "created": created, "updated": updated, "staff": p.get("created_by_name",""), "om_status": "Active" if is_complete else "N/A"})
        status_dist = Counter(r["status"] for r in rows)
        chart_data = [{"name": k, "value": v} for k,v in status_dist.items()]
        return {"title": "Project Execution Report", "summary": {"total": len(rows), "completed": sum(1 for r in rows if r["status"]=="completed"), "in_progress": sum(1 for r in rows if r["status"] in ["submitted","approved"]), "active_om": sum(1 for r in rows if r["om_status"]=="Active")}, "rows": rows, "chart_data": chart_data}

    # === 4. INVENTORY & MATERIAL ===
    elif report_type == "inventory_material":
        stock_rows = [{"name": i.get("name",""), "sku": i.get("sku_code",""), "category": i.get("category",""), "quantity": i.get("quantity",0), "unit_price": round(i.get("unit_price",0)), "total_value": round(i.get("unit_price",0)*i.get("quantity",0)), "reorder_level": i.get("reorder_level",5), "low_stock": i.get("quantity",0) <= i.get("reorder_level",5)} for i in inv_items]
        # Usage
        usage_logs = await db.material_usage_logs.find().to_list(5000)
        usage_agg = defaultdict(lambda: {"est": 0, "act": 0, "waste": 0})
        for log in usage_logs:
            usage_agg[log.get("item_name","")]["est"] += log.get("estimated_qty",0)
            usage_agg[log.get("item_name","")]["act"] += log.get("actual_qty",0)
            usage_agg[log.get("item_name","")]["waste"] += log.get("wastage",0)
        usage_rows = [{"item": k, "estimated": round(v["est"],1), "actual": round(v["act"],1), "variance": round(v["act"]-v["est"],1), "wastage": round(v["waste"],1), "status": "Excess" if v["act"]>v["est"] else "Shortage" if v["act"]<v["est"] else "OK"} for k,v in usage_agg.items()]
        # Alerts
        alert_rows = [{"name": i.get("name",""), "quantity": i.get("quantity",0), "reorder": i.get("reorder_level",5), "deficit": max(0, i.get("reorder_level",5)-i.get("quantity",0))} for i in inv_items if i.get("quantity",0) <= i.get("reorder_level",5)]

        # === Movement Analysis (fast / slow) ===
        # Determine time window from filters — fallback to last 30 days
        now_utc = datetime.now(timezone.utc)
        if date_from:
            try:
                window_start = datetime.fromisoformat(date_from).replace(tzinfo=timezone.utc)
            except (ValueError, TypeError):
                window_start = now_utc - timedelta(days=30)
        else:
            window_start = now_utc - timedelta(days=30)
        if date_to:
            try:
                window_end = datetime.fromisoformat(date_to + "T23:59:59").replace(tzinfo=timezone.utc)
            except (ValueError, TypeError):
                window_end = now_utc
        else:
            window_end = now_utc

        # Aggregate usage per item_name within window
        movement_agg = defaultdict(lambda: {"count": 0, "last_used": None, "qty": 0})
        for log in usage_logs:
            ts_str = log.get("created_at") or log.get("timestamp") or ""
            try:
                ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
            except (ValueError, TypeError, AttributeError):
                continue
            if ts < window_start or ts > window_end:
                continue
            name = log.get("item_name", "")
            if not name:
                continue
            movement_agg[name]["count"] += 1
            movement_agg[name]["qty"] += log.get("actual_qty", 0)
            if movement_agg[name]["last_used"] is None or ts > movement_agg[name]["last_used"]:
                movement_agg[name]["last_used"] = ts

        FAST_THRESHOLD = 5  # ≥ 5 usages in window → Fast
        movement_rows = []
        for it in inv_items:
            nm = it.get("name", "")
            agg = movement_agg.get(nm, {"count": 0, "last_used": None, "qty": 0})
            mtype = "Fast" if agg["count"] >= FAST_THRESHOLD else "Slow"
            last_used_str = agg["last_used"].strftime("%Y-%m-%d") if agg["last_used"] else "-"
            procurement_date = it.get("procurement_date") or "-"
            active_status = "Active" if it.get("active", True) else "Inactive"
            movement_rows.append({
                "product": nm,
                "sku": it.get("sku_code", ""),
                "status": active_status,
                "procurement_date": procurement_date,
                "last_used_date": last_used_str,
                "usage_count": agg["count"],
                "qty_used": round(agg["qty"], 1),
                "movement_type": mtype
            })
        # Sort fast first then by usage_count desc (on full list BEFORE filter)
        movement_rows.sort(key=lambda r: (0 if r["movement_type"] == "Fast" else 1, -r["usage_count"]))

        # Compute summary counters on UNFILTERED list
        fast_count = sum(1 for r in movement_rows if r["movement_type"] == "Fast")
        slow_count = sum(1 for r in movement_rows if r["movement_type"] == "Slow")

        # Apply movement_type filter (only affects displayed rows, not summary)
        if movement_type and movement_type not in (None, "all", "All"):
            mt_norm = movement_type.strip().lower()
            movement_rows = [r for r in movement_rows if r["movement_type"].lower() == mt_norm]

        tabs_data = {
            "stock_levels": {"rows": stock_rows},
            "material_usage": {"rows": usage_rows if usage_rows else [{"item": "No logs", "estimated": 0, "actual": 0, "variance": 0, "wastage": 0, "status": "N/A"}]},
            "alerts": {"rows": alert_rows if alert_rows else [{"name": "All stock OK", "quantity": 0, "reorder": 0, "deficit": 0}]},
            "movement": {"rows": movement_rows if movement_rows else [{"product": "No items", "sku": "", "status": "-", "procurement_date": "-", "last_used_date": "-", "usage_count": 0, "qty_used": 0, "movement_type": "-"}]}
        }
        cat_val = defaultdict(float)
        for r in stock_rows: cat_val[r["category"]] += r["total_value"]
        chart_data = [{"name": k, "value": round(v)} for k,v in cat_val.items() if v>0]
        summary = {"total_items": len(stock_rows), "total_value": sum(r["total_value"] for r in stock_rows), "low_stock": sum(1 for r in stock_rows if r["low_stock"]), "materials_tracked": len(usage_agg)}
        if (tab or "") == "movement":
            summary = {"total_items": len(inv_items), "fast_moving": fast_count, "slow_moving": slow_count, "window_days": max(1, (window_end - window_start).days)}
        return {"title": "Inventory & Material Report", "summary": summary, "rows": tabs_data.get(tab or "stock_levels", tabs_data["stock_levels"])["rows"], "tabs": list(tabs_data.keys()), "chart_data": chart_data}

    # === 5. CUSTOMER CREDIT ===
    elif report_type == "customer_credit":
        all_payments = await db.payments.find().to_list(5000)
        project_payments = defaultdict(float)
        for pay in all_payments: project_payments[pay["project_id"]] += pay.get("amount",0)
        rows = []
        for p in projects:
            pid = str(p["_id"])
            total_cost = p.get("cost_estimation",{}).get("total_cost",0)
            paid = project_payments.get(pid, 0)
            balance = max(0, total_cost - paid)
            ps = "Paid" if paid >= total_cost and total_cost > 0 else "Partial" if paid > 0 else "Pending"
            rows.append({"customer": p.get("customer",{}).get("name",""), "ref": p.get("reference_number",""), "total_value": round(total_cost), "paid": round(paid), "balance": round(balance), "status": ps})
        chart_data = [{"name": "Paid", "value": sum(1 for r in rows if r["status"]=="Paid")}, {"name": "Partial", "value": sum(1 for r in rows if r["status"]=="Partial")}, {"name": "Pending", "value": sum(1 for r in rows if r["status"]=="Pending")}]
        return {"title": "Customer Credit Report", "summary": {"total_receivable": sum(r["total_value"] for r in rows), "collected": sum(r["paid"] for r in rows), "outstanding": sum(r["balance"] for r in rows)}, "rows": rows, "chart_data": [c for c in chart_data if c["value"]>0]}

    # === 6. TEAM PERFORMANCE ===
    elif report_type == "team_performance":
        team = defaultdict(lambda: {"name":"","assigned":0,"completed":0,"in_progress":0,"revenue":0})
        for p in projects:
            uid = p.get("created_by","")
            team[uid]["name"] = p.get("created_by_name","Unknown")
            team[uid]["assigned"] += 1
            if p.get("status") == "completed": team[uid]["completed"] += 1
            elif p.get("status") in ["submitted","approved"]: team[uid]["in_progress"] += 1
            if p.get("status") in ["approved","completed"]: team[uid]["revenue"] += p.get("cost_estimation",{}).get("total_cost",0)
        avg_load = sum(v["assigned"] for v in team.values())/len(team) if team else 0
        rows = [{"staff": v["name"], "assigned": v["assigned"], "in_progress": v["in_progress"], "completed": v["completed"], "revenue": round(v["revenue"]), "completion_rate": round((v["completed"]/v["assigned"])*100,1) if v["assigned"] else 0, "load_status": "Overloaded" if v["assigned"]>avg_load*1.5 else "Underutilized" if v["assigned"]<avg_load*0.5 else "Balanced"} for v in team.values()]
        chart_data = [{"name": r["staff"][:15], "value": r["assigned"]} for r in sorted(rows, key=lambda x: x["revenue"], reverse=True)[:8]]
        return {"title": "Team Performance Report", "summary": {"total_staff": len(rows), "avg_load": round(avg_load,1), "overloaded": sum(1 for r in rows if r["load_status"]=="Overloaded")}, "rows": sorted(rows, key=lambda x: x["revenue"], reverse=True), "chart_data": chart_data}

    # === 7. COMPLIANCE & TAX ===
    elif report_type == "compliance_tax":
        rows = []; total_gst = 0
        monthly_gst = defaultdict(float)
        for p in projects:
            ce = p.get("cost_estimation",{})
            gst = ce.get("total_gst", 0) or 0; total_gst += gst
            monthly_gst[p.get("created_at","")[:7]] += gst
            rows.append({"customer": p.get("customer",{}).get("name",""), "ref": p.get("reference_number",""), "subtotal": round(ce.get("taxable_total", (ce.get("gross_total") or 0) - gst) or 0), "gst": round(gst), "total": round(ce.get("total_cost",0)), "date": p.get("created_at","")[:10]})
        chart_data = [{"name": k, "value": round(v)} for k,v in sorted(monthly_gst.items())[-6:]]
        return {"title": "Compliance & Tax Report", "summary": {"total_gst": round(total_gst), "invoices": len(rows)}, "rows": rows, "chart_data": chart_data}

    # === 8. CUSTOMER SATISFACTION ===
    elif report_type == "customer_satisfaction":
        rows = []
        for p in projects:
            fb = p.get("customer_feedback")
            rows.append({"customer": p.get("customer",{}).get("name",""), "ref": p.get("reference_number",""), "status": p.get("status",""), "feedback": fb or "No feedback", "has_feedback": bool(fb)})
        with_fb = sum(1 for r in rows if r["has_feedback"])
        chart_data = [{"name": "With Feedback", "value": with_fb}, {"name": "No Feedback", "value": len(rows)-with_fb}]
        return {"title": "Customer Satisfaction Report", "summary": {"total_customers": len(rows), "feedback_received": with_fb, "feedback_rate": round((with_fb/len(rows))*100,1) if rows else 0}, "rows": rows, "chart_data": chart_data}

    # === 9. INBOUND REPORT ===
    elif report_type == "inbound":
        pos = await db.purchase_orders.find(loc_filter).sort("created_at", -1).to_list(500)
        rows = []
        for po in pos:
            po_id = str(po["_id"])
            qc = po.get("qc", {}) or {}
            transport = po.get("transport", {}) or {}
            rows.append({"supplier": po.get("supplier_name",""), "items_count": len(po.get("items",[])), "total": round(po.get("total_amount",0)), "status": po.get("status",""), "qc_result": qc.get("overall","N/A"), "transporter": transport.get("transporter","N/A"), "vehicle": transport.get("vehicle","N/A"), "storage": po.get("storage_location","N/A"), "date": po.get("created_at","")[:10]})
        status_counts = {}
        for r in rows: status_counts[r["status"]] = status_counts.get(r["status"], 0) + 1
        chart_data = [{"name": k.replace("_"," ").title(), "value": v} for k,v in status_counts.items()]
        return {"title": "Inbound Report", "summary": {"total_pos": len(rows), "completed": sum(1 for r in rows if r["status"]=="completed"), "total_value": sum(r["total"] for r in rows)}, "rows": rows, "chart_data": chart_data}

    # === 10. OUTBOUND REPORT ===
    elif report_type == "outbound":
        dels = await db.deliveries.find(loc_filter).sort("created_at", -1).to_list(500)
        rows = [{"customer": d.get("customer_name",""), "items_count": len(d.get("items",[])), "transporter": d.get("transporter_name","N/A"), "vehicle": d.get("vehicle_number","N/A"), "distance_km": d.get("distance_km",0), "dispatch": d.get("dispatch_date",""), "delivery": d.get("delivery_date",""), "status": d.get("status","")} for d in dels]
        chart_data = [{"name": "Dispatched", "value": sum(1 for r in rows if r["status"]=="dispatched")}, {"name": "Delivered", "value": sum(1 for r in rows if r["status"]=="delivered")}]
        return {"title": "Outbound Report", "summary": {"total_deliveries": len(rows), "delivered": sum(1 for r in rows if r["status"]=="delivered"), "total_distance": sum(r["distance_km"] for r in rows)}, "rows": rows, "chart_data": [c for c in chart_data if c["value"]>0]}

    # === 11. AUDIT REPORT ===
    elif report_type == "audit":
        audits = await db.audits.find().sort("created_at", -1).to_list(500)
        rows = [{"title": a.get("title",""), "auditor": a.get("auditor_name",""), "status": a.get("status",""), "checklist_items": len(a.get("checklist",[])), "issues_count": len(a.get("issues",[])), "deadline": a.get("deadline","N/A"), "date": a.get("created_at","")[:10]} for a in audits]
        chart_data = [{"name": "Open", "value": sum(1 for r in rows if r["status"]=="open")}, {"name": "In Progress", "value": sum(1 for r in rows if r["status"]=="in_progress")}, {"name": "Resolved", "value": sum(1 for r in rows if r["status"]=="resolved")}]
        return {"title": "Audit Report", "summary": {"total_audits": len(rows), "open": sum(1 for r in rows if r["status"]=="open"), "total_issues": sum(r["issues_count"] for r in rows)}, "rows": rows, "chart_data": [c for c in chart_data if c["value"]>0]}

    # === 12. MARKETING REPORT ===
    elif report_type == "marketing":
        lead_updates = await db.daily_updates.find({"update_type": "leads"}).sort("created_at", -1).to_list(500)
        total_leads = sum(int(u.get("data",{}).get("total_leads",0) or 0) for u in lead_updates)
        qualified = sum(int(u.get("data",{}).get("qualified_leads",0) or 0) for u in lead_updates)
        site_visits = sum(int(u.get("data",{}).get("site_visits",0) or 0) for u in lead_updates)
        quotes_sent = sum(int(u.get("data",{}).get("quotes_sent",0) or 0) for u in lead_updates)
        followups = sum(int(u.get("data",{}).get("followups",0) or 0) for u in lead_updates)
        conversions = sum(int(u.get("data",{}).get("conversions",0) or 0) for u in lead_updates)
        conversion_rate = round((conversions / total_leads) * 100, 1) if total_leads > 0 else 0
        rows = [{"date": u.get("created_at","")[:10], "total_leads": u.get("data",{}).get("total_leads",0), "qualified": u.get("data",{}).get("qualified_leads",0), "site_visits": u.get("data",{}).get("site_visits",0), "quotes_sent": u.get("data",{}).get("quotes_sent",0), "conversions": u.get("data",{}).get("conversions",0), "by": u.get("created_by_name","")} for u in lead_updates]
        chart_data = [{"name": "Leads", "value": total_leads}, {"name": "Qualified", "value": qualified}, {"name": "Site Visits", "value": site_visits}, {"name": "Quotes", "value": quotes_sent}, {"name": "Conversions", "value": conversions}]
        if not rows:
            rows = [{"date": "-", "total_leads": 0, "qualified": 0, "site_visits": 0, "quotes_sent": 0, "conversions": 0, "by": "No data yet"}]
        return {"title": "Marketing Report", "summary": {"total_leads": total_leads, "qualified_leads": qualified, "quotes_sent": quotes_sent, "conversion_rate": conversion_rate}, "rows": rows, "chart_data": [c for c in chart_data if c["value"]>0]}

    # === 13. EXCESS MATERIAL REPORT (Iter 42 Change 4) ===
    elif report_type == "excess_material":
        docs = await db.material_reconciliation.find({}).to_list(2000)
        rows = []
        item_agg: Dict[str, Dict[str, Any]] = {}
        recoverable_value = 0.0
        damaged_total = 0.0
        for d in docs:
            proj = await db.projects.find_one({"_id": ObjectId(d["project_id"])}) if d.get("project_id") else None
            pname = (proj.get("customer", {}) or {}).get("name") if proj else d.get("project_id")
            variance_value_total = 0.0
            at_site_value_total = 0.0
            for l in d.get("lines", []):
                variance_value_total += l.get("variance_value", 0) or 0
                at_site_value_total += (l.get("qty_at_site", 0) or 0) * (l.get("unit_cost", 0) or 0)
                damaged_total += l.get("qty_damaged", 0) or 0
                key = l.get("name") or "Unknown"
                agg = item_agg.setdefault(key, {"name": key, "qty_issued": 0.0, "qty_consumed": 0.0, "variance": 0.0})
                agg["qty_issued"] += l.get("qty_issued", 0) or 0
                agg["qty_consumed"] += l.get("qty_consumed", 0) or 0
                agg["variance"] += l.get("variance", 0) or 0
            recoverable_value += at_site_value_total
            rows.append({"project": pname, "status": d.get("status"), "variance_value": round(variance_value_total, 2),
                         "value_at_site": round(at_site_value_total, 2), "reconciled_at": (d.get("reconciled_at") or "")[:10]})
        by_item = sorted(item_agg.values(), key=lambda x: abs(x["variance"]), reverse=True)[:10]
        chart_data = [{"name": it["name"][:14], "value": round(it["variance"], 1)} for it in by_item if it["variance"] > 0]
        if not rows:
            rows = [{"project": "-", "status": "-", "variance_value": 0, "value_at_site": 0, "reconciled_at": "No data yet"}]
        return {"title": "Excess Material Report", "summary": {
            "reconciliations": len(docs), "recoverable_value": round(recoverable_value, 2),
            "damaged_qty": round(damaged_total, 2),
        }, "rows": rows, "chart_data": chart_data}

    # === 14. AMC REPORT (Iter 43 Change 4) ===
    elif report_type == "amc":
        contracts = await db.amc_contracts.find(loc_filter).to_list(2000)
        active = [c for c in contracts if c.get("status") == "active"]
        arr = sum(c.get("annual_value", 0) or 0 for c in active)
        outstanding = sum(c.get("outstanding", 0) or 0 for c in contracts)
        renewed = sum(1 for c in contracts if c.get("status") == "renewed")
        churned = sum(1 for c in contracts if c.get("status") == "cancelled")
        renewal_rate = round((renewed / (renewed + churned)) * 100, 1) if (renewed + churned) else 0
        by_type: Dict[str, float] = {}
        for c in active:
            by_type[c.get("contract_type", "other")] = by_type.get(c.get("contract_type", "other"), 0) + (c.get("annual_value", 0) or 0)
        rows = [{"contract_number": c.get("contract_number"), "customer": c.get("customer_name"),
                 "contract_type": c.get("contract_type", "-"), "annual_value": round(c.get("annual_value", 0) or 0, 2),
                 "status": c.get("status"), "start_date": (c.get("start_date") or "")[:10],
                 "end_date": (c.get("end_date") or "")[:10], "outstanding": round(c.get("outstanding", 0) or 0, 2)} for c in contracts]
        if not rows:
            rows = [{"contract_number": "-", "customer": "-", "contract_type": "-", "annual_value": 0, "status": "No data yet", "start_date": "-", "end_date": "-", "outstanding": 0}]
        chart_data = [{"name": k.replace("_", " ").title(), "value": round(v, 1)} for k, v in by_type.items()]
        return {"title": "AMC Contracts Report", "summary": {
            "active_contracts": len(active), "arr": round(arr, 2), "mrr": round(arr / 12, 2),
            "renewal_rate": renewal_rate, "outstanding": round(outstanding, 2),
        }, "rows": rows, "chart_data": chart_data}

    # === 15. ASSETS REPORT (Iter 43 Change 4) ===
    elif report_type == "assets":
        assets_docs = await db.assets.find({"active": {"$ne": False}, **loc_filter}).to_list(2000)
        by_status: Dict[str, int] = {}
        total_book_value = 0.0
        for a in assets_docs:
            by_status[a.get("status", "available")] = by_status.get(a.get("status", "available"), 0) + 1
            cost = a.get("purchase_cost", 0) or 0
            life = a.get("useful_life_years", 5) or 5
            try:
                purchased = datetime.fromisoformat(a["purchase_date"]) if a.get("purchase_date") else None
                if purchased and purchased.tzinfo is None: purchased = purchased.replace(tzinfo=timezone.utc)
            except Exception:
                purchased = None
            if purchased and life > 0:
                years_elapsed = (datetime.now(timezone.utc) - purchased).days / 365.25
                total_book_value += cost * max(0.0, 1 - (years_elapsed / life))
            else:
                total_book_value += cost
        rows = [{"asset_code": a.get("asset_code"), "name": a.get("name"), "category": a.get("category"),
                 "status": a.get("status"), "assigned_to": a.get("assigned_to_name") or "-",
                 "purchase_cost": round(a.get("purchase_cost", 0) or 0, 2)} for a in assets_docs]
        chart_data = [{"name": k.replace("_", " ").title(), "value": v} for k, v in by_status.items()]
        return {"title": "Assets Register Report", "summary": {
            "total_assets": len(assets_docs), "total_book_value": round(total_book_value, 2),
            "issued": by_status.get("issued", 0), "in_maintenance": by_status.get("in_maintenance", 0),
        }, "rows": rows, "chart_data": chart_data}

    # === 16. TOOLS REPORT (Iter 43 Change 4) — tool/equipment subset with utilisation ===
    elif report_type == "tools":
        tool_categories = {"power_tool", "hand_tool", "test_equipment"}
        tools_docs = await db.assets.find({"active": {"$ne": False}, "category": {"$in": list(tool_categories)}, **loc_filter}).to_list(2000)
        tool_ids = [str(t["_id"]) for t in tools_docs]
        maint_docs = await db.asset_maintenance.find({"asset_id": {"$in": tool_ids}}).to_list(5000) if tool_ids else []
        maint_cost_by_tool: Dict[str, float] = {}
        for m in maint_docs:
            maint_cost_by_tool[m.get("asset_id")] = maint_cost_by_tool.get(m.get("asset_id"), 0) + (m.get("cost", 0) or 0)
        issued_now = sum(1 for t in tools_docs if t.get("status") == "issued")
        rows = [{"asset_code": t.get("asset_code"), "name": t.get("name"), "category": t.get("category"),
                 "status": t.get("status"), "assigned_to": t.get("assigned_to_name") or "-",
                 "maintenance_cost": round(maint_cost_by_tool.get(str(t["_id"]), 0), 2)} for t in tools_docs]
        if not rows:
            rows = [{"asset_code": "-", "name": "-", "category": "-", "status": "No data yet", "assigned_to": "-", "maintenance_cost": 0}]
        chart_data = [{"name": "Available", "value": sum(1 for t in tools_docs if t.get("status") == "available")},
                      {"name": "Issued", "value": issued_now},
                      {"name": "In Maintenance", "value": sum(1 for t in tools_docs if t.get("status") == "in_maintenance")}]
        return {"title": "Tools Utilisation Report", "summary": {
            "total_tools": len(tools_docs), "issued_now": issued_now,
            "utilisation_pct": round((issued_now / len(tools_docs)) * 100, 1) if tools_docs else 0,
            "total_maintenance_cost": round(sum(maint_cost_by_tool.values()), 2),
        }, "rows": rows, "chart_data": [c for c in chart_data if c["value"] > 0]}

    # === 17. EXPENSES REPORT (Iter 43 Change 4) ===
    elif report_type == "expenses":
        q: Dict[str, Any] = {"entry_type": {"$in": ["operational_expense", "marketing_expense", "gst_input", "gst_paid"]}}
        if date_from or date_to:
            q["entry_date"] = {}
            if date_from: q["entry_date"]["$gte"] = date_from
            if date_to: q["entry_date"]["$lte"] = date_to
        entries = await db.account_entries.find(q).sort("entry_date", -1).to_list(5000)
        by_type: Dict[str, float] = {}
        for e in entries:
            by_type[e.get("entry_type")] = by_type.get(e.get("entry_type"), 0) + (e.get("amount", 0) or 0)
        rows = [{"date": e.get("entry_date"), "type": (e.get("entry_type") or "").replace("_", " ").title(),
                 "amount": round(e.get("amount", 0) or 0, 2), "description": e.get("description", ""),
                 "channel": e.get("marketing_channel") or "-", "entered_by": e.get("entered_by", "")} for e in entries]
        if not rows:
            rows = [{"date": "-", "type": "-", "amount": 0, "description": "No data yet", "channel": "-", "entered_by": "-"}]
        op_exp = by_type.get("operational_expense", 0)
        mkt_exp = by_type.get("marketing_expense", 0)
        gst_input = by_type.get("gst_input", 0)
        gst_paid = by_type.get("gst_paid", 0)
        chart_data = [{"name": k.replace("_", " ").title(), "value": round(v, 1)} for k, v in by_type.items()]
        return {"title": "Expenses Report", "summary": {
            "operational_expense": round(op_exp, 2), "marketing_expense": round(mkt_exp, 2),
            "gst_input": round(gst_input, 2), "net_gst_liability": round(gst_paid - gst_input, 2),
        }, "rows": rows, "chart_data": chart_data}

    # === OPERATIONAL EXPENSE (Iter 44 Batch D) — focused monthly-trend view ===
    elif report_type == "operational_expense":
        q: Dict[str, Any] = {"entry_type": "operational_expense"}
        if date_from or date_to:
            q["entry_date"] = {}
            if date_from: q["entry_date"]["$gte"] = date_from
            if date_to: q["entry_date"]["$lte"] = date_to
        entries = await db.account_entries.find(q).sort("entry_date", -1).to_list(5000)
        monthly: Dict[str, float] = defaultdict(float)
        for e in entries:
            monthly[(e.get("entry_date") or "")[:7]] += e.get("amount", 0) or 0
        rows = [{"date": e.get("entry_date"), "amount": round(e.get("amount", 0) or 0, 2),
                 "description": e.get("description", ""), "entered_by": e.get("entered_by", "")} for e in entries]
        if not rows:
            rows = [{"date": "-", "amount": 0, "description": "No data yet", "entered_by": "-"}]
        total = sum(e.get("amount", 0) or 0 for e in entries)
        chart_data = [{"name": k, "value": round(v, 1)} for k, v in sorted(monthly.items())[-12:]]
        return {"title": "Operational Expense Report", "summary": {
            "total_expense": round(total, 2), "entries": len(entries),
            "avg_per_entry": round(total / len(entries), 2) if entries else 0,
        }, "rows": rows, "chart_data": chart_data}

    # === READING ANALYSIS (Iter 44 Batch D) — generation trend vs estimate ===
    elif report_type == "reading_analysis":
        docs = await db.readings.find({}).to_list(2000)
        rows = []
        monthly_actual: Dict[str, float] = defaultdict(float)
        total_est = total_act = 0.0
        for d in docs:
            logs = d.get("generation_logs", []) or []
            actual_total = sum((l.get("kwh", 0) or 0) for l in logs)
            est_monthly = d.get("estimated_monthly_kwh", 0) or 0
            if not logs:
                est_total = 0.0
                variance_pct = 0
                status = "No Logs Yet"
            else:
                est_total = est_monthly * len(logs)
                variance_pct = round(((actual_total - est_total) / est_total) * 100, 1) if est_total else 0
                status = "Above Estimate" if variance_pct > 0 else "Below Estimate" if variance_pct < 0 else "On Track"
            for l in logs:
                monthly_actual[l.get("date", "")] += l.get("kwh", 0) or 0
            rows.append({
                "site_name": d.get("site_name", ""), "device_id": d.get("device_id", ""),
                "estimated_monthly_kwh": round(est_monthly, 1), "logs_count": len(logs),
                "actual_total_kwh": round(actual_total, 1), "estimated_total_kwh": round(est_total, 1),
                "variance_pct": variance_pct, "status": status,
            })
            total_est += est_total; total_act += actual_total
        if not rows:
            rows = [{"site_name": "-", "device_id": "-", "estimated_monthly_kwh": 0, "logs_count": 0, "actual_total_kwh": 0, "estimated_total_kwh": 0, "variance_pct": 0, "status": "No data yet"}]
        chart_data = [{"name": k, "value": round(v, 1)} for k, v in sorted(monthly_actual.items())[-12:]]
        return {"title": "Reading Analysis Report", "summary": {
            "sites_tracked": len(docs), "total_estimated_kwh": round(total_est, 1),
            "total_actual_kwh": round(total_act, 1),
            "overall_variance_pct": round(((total_act - total_est) / total_est) * 100, 1) if total_est else 0,
        }, "rows": rows, "chart_data": chart_data}

    # === EMPLOYEE PERFORMANCE (Iter 44 Batch D) — auto activity + manual scores ===
    elif report_type == "employee_performance":
        all_users = await db.users.find({}).to_list(500)
        team: Dict[str, Any] = defaultdict(lambda: {"name": "", "assigned": 0, "completed": 0, "revenue": 0.0})
        for p in projects:
            uid = p.get("created_by", "")
            team[uid]["name"] = p.get("created_by_name", "Unknown")
            team[uid]["assigned"] += 1
            if p.get("status") == "completed": team[uid]["completed"] += 1
            if p.get("status") in ["approved", "completed"]: team[uid]["revenue"] += p.get("cost_estimation", {}).get("total_cost", 0)
        activity_counts: Dict[str, int] = defaultdict(int)
        daily_docs = await db.daily_updates.find({}).to_list(5000)
        for du in daily_docs:
            activity_counts[du.get("created_by", "")] += 1
        scores = await db.employee_scores.find({}).sort("created_at", -1).to_list(2000)
        latest_score: Dict[str, dict] = {}
        for s in scores:
            uid = s.get("user_id", "")
            if uid not in latest_score:
                latest_score[uid] = s
        rows = []
        for u in all_users:
            uid = str(u["_id"])
            t = team.get(uid, {"assigned": 0, "completed": 0, "revenue": 0.0})
            sc = latest_score.get(uid)
            rows.append({
                "staff": u.get("name", ""), "role": u.get("role", ""),
                "projects_handled": t["assigned"], "projects_completed": t["completed"],
                "revenue": round(t["revenue"]), "daily_updates_logged": activity_counts.get(uid, 0),
                "manual_score": sc.get("score") if sc else "-", "score_period": sc.get("period", "") if sc else "-",
                "manual_notes": sc.get("notes", "") if sc else "",
            })
        rows.sort(key=lambda r: r["revenue"], reverse=True)
        chart_data = [{"name": r["staff"][:15], "value": r["projects_handled"]} for r in rows[:8] if r["projects_handled"] > 0]
        scored_count = sum(1 for r in rows if r["manual_score"] != "-")
        return {"title": "Employee Performance Report", "summary": {
            "total_staff": len(rows), "scored_staff": scored_count,
            "avg_projects_handled": round(sum(r["projects_handled"] for r in rows) / len(rows), 1) if rows else 0,
        }, "rows": rows, "chart_data": chart_data}

    elif report_type == "partner_performance":
        partner_docs = await db.partners.find({"active": {"$ne": False}}).to_list(2000)
        if district: partner_docs = [p for p in partner_docs if district in (p.get("service_districts") or [])]
        if speciality: partner_docs = [p for p in partner_docs if speciality in (p.get("specialities") or [])]
        assignments_all = await db.partner_assignments.find({}).to_list(5000)
        payments_all = await db.partner_payments.find({}).to_list(5000)
        allowed_project_ids = None
        if loc_filter:
            proj_ids_cursor = await db.projects.find(loc_filter, {"_id": 1}).to_list(20000)
            allowed_project_ids = {str(p["_id"]) for p in proj_ids_cursor}
        rows = []
        for partner in partner_docs:
            pid = str(partner["_id"])
            p_assignments = [a for a in assignments_all if a.get("partner_id") == pid]
            if allowed_project_ids is not None:
                p_assignments = [a for a in p_assignments if a.get("project_id") in allowed_project_ids]
            if date_from:
                p_assignments = [a for a in p_assignments if (a.get("assigned_date") or "") >= date_from]
            if date_to:
                p_assignments = [a for a in p_assignments if (a.get("assigned_date") or "") <= date_to]
            if not p_assignments:
                continue
            p_payments = [pm for pm in payments_all if pm.get("partner_id") == pid]
            completed_with_dates = [a for a in p_assignments if a.get("actual_completion") and a.get("expected_completion")]
            on_time = [a for a in completed_with_dates if a["actual_completion"] <= a["expected_completion"]]
            rated = [a.get("quality_rating") for a in p_assignments if a.get("quality_rating")]
            gross = sum(a.get("gross_amount", 0) or 0 for a in p_assignments)
            paid = sum(pm.get("amount", 0) or 0 for pm in p_payments)
            retention_held = sum(a.get("retention_held", 0) or 0 for a in p_assignments)
            retention_released = sum(a.get("retention_held", 0) or 0 for a in p_assignments if a.get("retention_released"))
            rows.append({
                "partner": partner.get("name"), "type": partner.get("partner_type"),
                "specialities": ", ".join(partner.get("specialities") or []),
                "districts": ", ".join(partner.get("service_districts") or []),
                "total_assignments": len(p_assignments),
                "on_time_rate": round(len(on_time) / len(completed_with_dates) * 100, 1) if completed_with_dates else None,
                "avg_rating": round(sum(rated) / len(rated), 2) if rated else None,
                "total_paid": round(paid, 2), "outstanding_balance": round(gross - paid - retention_held, 2),
                "retention_held": round(retention_held, 2), "retention_released": round(retention_released, 2),
                "lifetime_business": round(gross, 2),
            })
        rows.sort(key=lambda r: r["lifetime_business"], reverse=True)
        on_time_vals = [r["on_time_rate"] for r in rows if r["on_time_rate"] is not None]
        return {"title": "Partner Performance Report", "summary": {
            "total_partners": len(rows),
            "avg_on_time_rate": round(sum(on_time_vals) / len(on_time_vals), 1) if on_time_vals else 0,
            "total_outstanding": round(sum(r["outstanding_balance"] for r in rows), 2),
            "total_retention_held": round(sum(r["retention_held"] for r in rows), 2),
        }, "rows": rows, "chart_data": [{"name": r["partner"][:15], "value": r["lifetime_business"]} for r in rows[:8]]}

    elif report_type == "ecommerce":
        q: Dict[str, Any] = {}
        if date_from or date_to:
            q["order_date"] = {}
            if date_from: q["order_date"]["$gte"] = date_from
            if date_to: q["order_date"]["$lte"] = date_to
        if platform_id: q["platform_id"] = platform_id
        orders = await db.ecommerce_orders.find(q).to_list(10000)
        platforms = {str(p["_id"]): p["name"] for p in await db.ecommerce_platforms.find({}).to_list(200)}
        items = {str(i["_id"]): i for i in await db.inventory_items.find({}).to_list(5000)}
        by_platform: Dict[str, Any] = defaultdict(lambda: {"revenue": 0.0, "units": 0.0, "commission": 0.0, "orders": 0})
        by_item: Dict[str, Any] = defaultdict(lambda: {"revenue": 0.0, "units": 0.0, "commission": 0.0, "cost": 0.0, "returns": 0, "orders": 0})
        returns_total = 0
        for o in orders:
            pname = platforms.get(o.get("platform_id"), "—")
            lines = o.get("lines", [])
            if category:
                lines = [l for l in lines if items.get(l.get("inventory_item_id"), {}).get("category") == category]
                if not lines: continue
            by_platform[pname]["revenue"] += o.get("order_total", 0) or 0
            by_platform[pname]["commission"] += o.get("commission_total", 0) or 0
            by_platform[pname]["orders"] += 1
            is_return = o.get("order_status") in ("returned", "refunded")
            if is_return: returns_total += 1
            for l in lines:
                item = items.get(l.get("inventory_item_id"), {})
                key = item.get("name", l.get("inventory_item_id", "Unknown"))
                by_platform[pname]["units"] += l.get("quantity", 0) or 0
                by_item[key]["revenue"] += (l.get("quantity", 0) or 0) * (l.get("sold_price", 0) or 0)
                by_item[key]["units"] += l.get("quantity", 0) or 0
                by_item[key]["commission"] += l.get("commission_amount", 0) or 0
                by_item[key]["cost"] += (l.get("quantity", 0) or 0) * (item.get("unit_price", 0) or 0)
                by_item[key]["orders"] += 1
                if is_return: by_item[key]["returns"] += 1
        by_month: Dict[str, Any] = defaultdict(lambda: {"revenue": 0.0, "units": 0.0, "orders": 0})
        for o in orders:
            month = (o.get("order_date") or "")[:7] or "unknown"
            lines = o.get("lines", [])
            if category:
                lines = [l for l in lines if items.get(l.get("inventory_item_id"), {}).get("category") == category]
                if not lines: continue
            by_month[month]["revenue"] += o.get("order_total", 0) or 0
            by_month[month]["units"] += sum(l.get("quantity", 0) or 0 for l in lines)
            by_month[month]["orders"] += 1
        monthly_rows = [{"month": k, **{kk: round(vv, 2) for kk, vv in v.items()}} for k, v in sorted(by_month.items())]
        platform_rows = [{"platform": k, **{kk: round(vv, 2) for kk, vv in v.items()}} for k, v in by_platform.items()]
        item_rows = []
        for k, v in by_item.items():
            net_margin = v["revenue"] - v["commission"] - v["cost"]
            net_margin_pct = (net_margin / v["revenue"] * 100) if v["revenue"] else 0
            return_rate = (v["returns"] / v["orders"] * 100) if v["orders"] else 0
            item_rows.append({"item": k, "revenue": round(v["revenue"], 2), "units": v["units"],
                               "commission": round(v["commission"], 2), "net_margin": round(net_margin, 2),
                               "net_margin_pct": round(net_margin_pct, 1), "return_rate_pct": round(return_rate, 1)})
        item_rows.sort(key=lambda r: r["net_margin"], reverse=True)
        listings = await db.ecommerce_listings.find({}).to_list(5000)
        listing_status = Counter(l.get("status") for l in listings)
        total_revenue = sum(r["revenue"] for r in platform_rows)
        total_commission = sum(r["commission"] for r in platform_rows)
        total_cogs = sum(v["cost"] for v in by_item.values())
        return {"title": "Ecommerce Report", "summary": {
            "total_revenue": round(total_revenue, 2), "total_commission": round(total_commission, 2),
            "net_margin": round(total_revenue - total_commission - total_cogs, 2),
            "total_orders": len(orders), "return_rate_pct": round(returns_total / len(orders) * 100, 1) if orders else 0,
            "listings_live": listing_status.get("live", 0), "listings_draft": listing_status.get("draft", 0),
            "listings_paused": listing_status.get("paused", 0), "listings_delisted": listing_status.get("delisted", 0),
        }, "rows": item_rows, "platform_rows": platform_rows, "monthly_rows": monthly_rows,
           "best_skus": item_rows[:5], "worst_skus": sorted(item_rows, key=lambda r: r["net_margin"])[:5],
           "chart_data": [{"name": r["platform"][:15], "value": r["revenue"]} for r in platform_rows]}

    elif report_type == "customer_support":
        # Support tickets — SLA breach %, top recurring categories, technician-level performance, CSAT trend.
        from support import _get_sla_config, _breach_flags, _hours_between   # noqa: E402
        q: Dict[str, Any] = {}
        if date_from or date_to:
            q["created_at"] = {}
            if date_from: q["created_at"]["$gte"] = date_from
            if date_to: q["created_at"]["$lte"] = date_to + "T23:59:59"
        if district:
            q["district"] = district
        tickets = await db.support_tickets.find(q).to_list(20000)
        sla = await _get_sla_config(db)
        total = len(tickets)
        response_breaches = 0
        resolution_breaches = 0
        by_category: Dict[str, int] = defaultdict(int)
        by_priority: Dict[str, int] = defaultdict(int)
        by_district: Dict[str, int] = defaultdict(int)
        response_hours: List[float] = []
        resolution_hours: List[float] = []
        csat_values: List[int] = []
        monthly: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"count": 0, "resolution_avg": 0.0, "csat_sum": 0.0, "csat_n": 0})
        tech_perf: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"resolved": 0, "csat_sum": 0.0, "csat_n": 0, "resolution_hours": []})
        rows = []
        for t in tickets:
            row = {k: v for k, v in t.items() if k != "_id"}
            row["id"] = str(t["_id"])
            flags = _breach_flags(row, sla)
            row.update(flags)
            if flags["breached_response_sla"]: response_breaches += 1
            if flags["breached_resolution_sla"]: resolution_breaches += 1
            by_category[row.get("category", "other")] += 1
            by_priority[row.get("priority", "medium")] += 1
            by_district[row.get("district") or "Unknown"] += 1
            if row.get("first_response_at"):
                response_hours.append(_hours_between(row["created_at"], row["first_response_at"]))
            if row.get("resolved_at"):
                resolution_hours.append(_hours_between(row["created_at"], row["resolved_at"]))
            if row.get("customer_satisfaction_rating"):
                csat_values.append(int(row["customer_satisfaction_rating"]))
            month = (row.get("created_at") or "")[:7]
            if month:
                monthly[month]["count"] += 1
                if row.get("customer_satisfaction_rating"):
                    monthly[month]["csat_sum"] += int(row["customer_satisfaction_rating"])
                    monthly[month]["csat_n"] += 1
            tech = row.get("assigned_to_name")
            if tech and row.get("status") in ("resolved", "closed"):
                tech_perf[tech]["resolved"] += 1
                if row.get("customer_satisfaction_rating"):
                    tech_perf[tech]["csat_sum"] += int(row["customer_satisfaction_rating"])
                    tech_perf[tech]["csat_n"] += 1
                if row.get("resolved_at") and row.get("created_at"):
                    tech_perf[tech]["resolution_hours"].append(_hours_between(row["created_at"], row["resolved_at"]))
            rows.append({
                "ticket_number": row.get("ticket_number"), "customer": row.get("customer_name"),
                "category": row.get("category"), "priority": row.get("priority"),
                "district": row.get("district"), "status": row.get("status"),
                "assigned_to": row.get("assigned_to_name"),
                "created_at": (row.get("created_at") or "")[:10],
                "resolved_at": (row.get("resolved_at") or "")[:10] if row.get("resolved_at") else "",
                "sla_bucket": flags["sla_bucket"], "csat": row.get("customer_satisfaction_rating") or "—",
            })
        tech_rows = []
        for name, s in tech_perf.items():
            avg_csat = round(s["csat_sum"] / s["csat_n"], 2) if s["csat_n"] else 0
            avg_res = round(sum(s["resolution_hours"]) / len(s["resolution_hours"]), 1) if s["resolution_hours"] else 0
            tech_rows.append({"technician": name, "resolved": s["resolved"], "avg_csat": avg_csat, "avg_resolution_hours": avg_res})
        tech_rows.sort(key=lambda r: r["resolved"], reverse=True)
        monthly_rows = []
        for m in sorted(monthly.keys()):
            v = monthly[m]
            monthly_rows.append({"month": m, "count": v["count"],
                                  "avg_csat": round(v["csat_sum"] / v["csat_n"], 2) if v["csat_n"] else 0})
        top_recurring = sorted(by_category.items(), key=lambda kv: kv[1], reverse=True)[:5]
        return {"title": "Customer Support Report", "summary": {
            "total_tickets": total,
            "response_breach_pct": round(response_breaches / total * 100, 1) if total else 0,
            "resolution_breach_pct": round(resolution_breaches / total * 100, 1) if total else 0,
            "avg_response_hours": round(sum(response_hours) / len(response_hours), 1) if response_hours else 0,
            "avg_resolution_hours": round(sum(resolution_hours) / len(resolution_hours), 1) if resolution_hours else 0,
            "avg_csat": round(sum(csat_values) / len(csat_values), 2) if csat_values else 0,
        }, "rows": rows, "by_category": dict(by_category), "by_priority": dict(by_priority),
           "by_district": dict(by_district), "monthly_rows": monthly_rows,
           "technician_rows": tech_rows, "top_recurring": [{"category": c, "count": n} for c, n in top_recurring],
           "chart_data": [{"name": c, "value": n} for c, n in top_recurring]}

    raise HTTPException(status_code=404, detail=f"Unknown report type: {report_type}")

# ================== ALERT ENGINE & RISK SCORING ==================

async def _get_thresholds():
    s = await db.settings.find_one({"type": "thresholds"})
    return {
        "min_margin_pct": (s or {}).get("min_margin_pct", 8),
        "max_material_variance_pct": (s or {}).get("max_material_variance_pct", 15),
        "payment_delay_days": (s or {}).get("payment_delay_days", 30),
        "max_project_duration_days": (s or {}).get("max_project_duration_days", 90),
        "underpriced_margin_pct": (s or {}).get("underpriced_margin_pct", 5)
    }

async def _generate_project_alerts(project, thresholds):
    alerts = []
    pid = str(project["_id"])
    ce = project.get("cost_estimation") or {}
    selling = float(ce.get("total_cost", 0) or 0)
    # Same margin as the project's Profit card (calculator system + lines + direct costs), so the two never disagree.
    from invoicing import _cost_breakdown as _profit_breakdown
    pb = _profit_breakdown(ce)
    if pb.get("revenue"):
        margin_pct = round(float(pb.get("gross_margin_pct") or 0), 1)
    else:
        margin = float(ce.get("margin_total", 0) or 0)
        margin_pct = round((margin / selling) * 100, 1) if selling else 0
    created_str = project.get("created_at", "")
    now = datetime.now(timezone.utc)

    # 1. Low Margin
    if selling > 0 and margin_pct < thresholds["min_margin_pct"]:
        alerts.append({"type": "low_margin", "severity": "high", "message": f"Margin {margin_pct}% below {thresholds['min_margin_pct']}% threshold", "impact": round((thresholds["min_margin_pct"] - margin_pct) / 100 * selling)})

    # 2. Underpriced Quote
    if selling > 0 and margin_pct < thresholds["underpriced_margin_pct"]:
        alerts.append({"type": "underpriced_quote", "severity": "high", "message": f"Quote margin {margin_pct}% critically low", "impact": round(selling * 0.05)})

    # 3. Payment Delay
    payments = await db.payments.find({"project_id": pid}).to_list(100)
    total_paid = sum(p.get("amount", 0) for p in payments)
    if selling > 0 and total_paid < selling and created_str:
        try:
            created_dt = datetime.fromisoformat(created_str.replace("Z", "+00:00"))
            days_since = (now - created_dt).days
            if days_since > thresholds["payment_delay_days"] and total_paid < selling:
                alerts.append({"type": "payment_delay", "severity": "high" if days_since > thresholds["payment_delay_days"] * 2 else "medium", "message": f"Payment overdue by {days_since - thresholds['payment_delay_days']} days. Outstanding: Rs {round(selling - total_paid):,}", "impact": round(selling - total_paid)})
        except (ValueError, TypeError):
            pass

    # 4. Project Delay
    if project.get("status") not in ["completed", "rejected", "draft"] and created_str:
        try:
            created_dt = datetime.fromisoformat(created_str.replace("Z", "+00:00"))
            days = (now - created_dt).days
            if days > thresholds["max_project_duration_days"]:
                alerts.append({"type": "project_delay", "severity": "medium", "message": f"Project open for {days} days (limit: {thresholds['max_project_duration_days']})", "impact": 0})
        except (ValueError, TypeError):
            pass

    # 5. Material Variance
    usage = await db.material_usage_logs.find({"project_id": pid}).to_list(100)
    for u in usage:
        est = u.get("estimated_qty", 0)
        act = u.get("actual_qty", 0)
        if est > 0 and act > 0:
            var_pct = ((act - est) / est) * 100
            if var_pct > thresholds["max_material_variance_pct"]:
                alerts.append({"type": "material_variance", "severity": "medium", "message": f"{u.get('item_name','')}: {round(var_pct,1)}% over estimated ({act} vs {est})", "impact": 0})

    return alerts

def _calc_risk_score(alerts):
    score = 0
    for a in alerts:
        if a["severity"] == "high": score += 25
        elif a["severity"] == "medium": score += 15
        else: score += 5
    return min(score, 100)

@api_router.get("/alerts/dashboard")
async def get_alerts_dashboard(request: Request):
    user = await get_current_user(request)
    if not role_ok(request, user, "admin","manager"):
        raise HTTPException(status_code=403, detail="Alerts dashboard requires admin/manager")
    thresholds = await _get_thresholds()
    projects = await db.projects.find({"deleted_at": {"$exists": False}, "status": {"$nin": ["draft"]}}).to_list(5000)
    all_alerts = []
    project_risks = []
    for p in projects:
        alerts = await _generate_project_alerts(p, thresholds)
        pid = str(p["_id"])
        risk = _calc_risk_score(alerts)
        for a in alerts:
            a["project_id"] = pid
            a["project_ref"] = p.get("reference_number", "")
            a["customer"] = p.get("customer", {}).get("name", "")
        all_alerts.extend(alerts)
        if risk > 0:
            project_risks.append({"id": pid, "ref": p.get("reference_number",""), "customer": p.get("customer",{}).get("name",""), "risk_score": risk, "risk_level": "High" if risk > 60 else "Medium" if risk > 30 else "Low", "alert_count": len(alerts), "status": p.get("status","")})
    total_leakage = sum(a.get("impact", 0) for a in all_alerts)
    by_type = {}
    for a in all_alerts:
        by_type.setdefault(a["type"], {"count": 0, "impact": 0})
        by_type[a["type"]]["count"] += 1
        by_type[a["type"]]["impact"] += a.get("impact", 0)
    chart_data = [{"name": k.replace("_", " ").title(), "value": v["impact"]} for k, v in by_type.items() if v["impact"] > 0]
    if user["role"] == "admin":
        try:
            await _vault_router.sync_rotation_alerts()  # Iter 56: overdue credential rotations → bell
        except Exception as e:
            logger.warning(f"vault rotation alert sync skipped: {e}")
    if user["role"] in ("admin", "manager"):
        try:
            await _amc_sales_router.sync_offer_notifications()  # plants old enough for an AMC offer → bell
        except Exception as e:
            logger.warning(f"AMC offer alert sync skipped: {e}")
    _nq = {"channel": "in_app", "user_id": user["id"], "status": "pending", "notify_at": {"$lte": datetime.now(timezone.utc).isoformat()}}
    due_notifs = await db.notifications.count_documents(_nq)
    notif_rows = [{"id": str(n["_id"]), "kind": n.get("kind", "amc"), "title": n.get("title"), "message": n.get("message"), "link": n.get("link") or "/dashboard/amc", "notify_at": n.get("notify_at")}
                  async for n in db.notifications.find(_nq).sort("notify_at", -1).limit(8)]
    return {
        "total_leakage": round(total_leakage),
        "total_alerts": len(all_alerts) + due_notifs,
        "notifications_due": due_notifs,
        "notifications": notif_rows,
        "risky_projects": len(project_risks),
        "top_risks": sorted(project_risks, key=lambda x: x["risk_score"], reverse=True)[:10],
        "alerts_by_type": by_type,
        "chart_data": chart_data,
        "thresholds": thresholds
    }

@api_router.get("/alerts/project/{project_id}")
async def get_project_alerts(project_id: str, request: Request):
    await get_current_user(request)
    project = await db.projects.find_one({"_id": ObjectId(project_id)})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    thresholds = await _get_thresholds()
    alerts = await _generate_project_alerts(project, thresholds)
    risk = _calc_risk_score(alerts)
    suggestions = []
    for a in alerts:
        if a["type"] == "low_margin": suggestions.append("Review pricing strategy or negotiate material costs")
        elif a["type"] == "payment_delay": suggestions.append("Immediate payment follow-up required")
        elif a["type"] == "material_variance": suggestions.append("Investigate installation team material handling")
        elif a["type"] == "project_delay": suggestions.append("Escalate to project manager for timeline review")
        elif a["type"] == "underpriced_quote": suggestions.append("Re-evaluate quotation margins before approval")
    return {"risk_score": risk, "risk_level": "High" if risk > 60 else "Medium" if risk > 30 else "Low", "alerts": alerts, "suggestions": list(set(suggestions))}

@api_router.get("/settings/thresholds")
async def get_thresholds(request: Request):
    await get_current_user(request)
    return await _get_thresholds()

@api_router.put("/settings/thresholds")
async def update_thresholds(body: ThresholdUpdate, request: Request):
    await require_permission(request, "can_manage_company")
    update = {}
    if body.min_margin_pct is not None: update["min_margin_pct"] = body.min_margin_pct
    if body.max_material_variance_pct is not None: update["max_material_variance_pct"] = body.max_material_variance_pct
    if body.payment_delay_days is not None: update["payment_delay_days"] = body.payment_delay_days
    if body.max_project_duration_days is not None: update["max_project_duration_days"] = body.max_project_duration_days
    if body.underpriced_margin_pct is not None: update["underpriced_margin_pct"] = body.underpriced_margin_pct
    await db.settings.update_one({"type": "thresholds"}, {"$set": {**update, "type": "thresholds"}}, upsert=True)
    return {"message": "Thresholds updated"}

# ================== APPROVALS ==================

APPROVAL_TYPES = ["deletion", "margin_change", "quotation_approval", "inventory_edit", "user_access_change"]

@api_router.get("/approvals")
async def list_approvals(request: Request, status: str = None, type: str = None, requested_by: str = None):
    user = await get_current_user(request)
    query = {}
    if status:
        query["status"] = status
    if type:
        query["type"] = type
    if requested_by:
        query["requested_by"] = requested_by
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

@api_router.post("/approvals")
async def create_approval(request: Request):
    user = await get_current_user(request)
    body = await request.json()
    
    approval_type = body.get("type")
    if approval_type not in APPROVAL_TYPES:
        raise HTTPException(status_code=400, detail=f"Invalid type. Must be: {', '.join(APPROVAL_TYPES)}")
    
    doc = {
        "type": approval_type,
        "requested_by": user["id"],
        "requested_by_name": user["name"],
        "role": user["role"],
        "description": body.get("description", ""),
        "entity_type": body.get("entity_type", ""),
        "entity_id": body.get("entity_id", ""),
        "data_payload": body.get("data_payload", {}),
        "status": "pending",
        "timestamp": datetime.now(timezone.utc).isoformat()
    }
    result = await db.approvals.insert_one(doc)
    await create_audit_log(user["id"], user["name"], "create", "approval", str(result.inserted_id), None, {"type": approval_type})
    return {"id": str(result.inserted_id), "message": "Approval request created"}

@api_router.put("/approvals/{approval_id}/approve")
async def approve_request(approval_id: str, request: Request):
    user = await get_current_user(request)
    
    approval = await db.approvals.find_one({"_id": ObjectId(approval_id)})
    if not approval:
        raise HTTPException(status_code=404, detail="Approval not found")
    if approval["status"] != "pending":
        raise HTTPException(status_code=400, detail="Approval already resolved")
    
    # Check permission based on type
    perm_map = {
        "deletion": "can_approve_deletion",
        "margin_change": "can_approve_margin",
        "quotation_approval": "can_approve_quotation",
        "inventory_edit": "can_approve_inventory",
        "user_access_change": "can_change_user_access"
    }
    perm = perm_map.get(approval["type"])
    if perm:
        has_perm = await check_permission(user, perm)
        if not has_perm:
            raise HTTPException(status_code=403, detail="You don't have permission to approve this type")
    
    if approval["type"] == "deletion" and approval.get("entity_type") in HARD_DELETE_ENTITY_TYPES and user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Permanent deletion of sales, purchase orders, deliveries and partners can only be approved by an admin")
    # Execute the approval action — a failed action must NOT be recorded as approved (Iter 53 root-cause fix)
    executed = await execute_approval_action(approval, request)
    
    await db.approvals.update_one(
        {"_id": ObjectId(approval_id)},
        {"$set": {
            "status": "approved",
            "approved_by": user["id"],
            "approved_by_name": user["name"],
            "resolved_at": datetime.now(timezone.utc).isoformat(),
            "execution_result": executed
        }}
    )
    await create_audit_log(user["id"], user["name"], "approve", "approval", approval_id)
    return {"message": "Request approved and executed", "execution_result": executed}

@api_router.put("/approvals/{approval_id}/reject")
async def reject_request(approval_id: str, request: Request):
    user = await get_current_user(request)
    body = await request.json()
    reason = body.get("reason", "")
    
    approval = await db.approvals.find_one({"_id": ObjectId(approval_id)})
    if not approval:
        raise HTTPException(status_code=404, detail="Approval not found")
    if approval["status"] != "pending":
        raise HTTPException(status_code=400, detail="Approval already resolved")
    
    perm_map = {
        "deletion": "can_approve_deletion",
        "margin_change": "can_approve_margin",
        "quotation_approval": "can_approve_quotation",
        "inventory_edit": "can_approve_inventory",
        "user_access_change": "can_change_user_access"
    }
    perm = perm_map.get(approval["type"])
    if perm:
        has_perm = await check_permission(user, perm)
        if not has_perm:
            raise HTTPException(status_code=403, detail="You don't have permission to reject this type")
    
    await db.approvals.update_one(
        {"_id": ObjectId(approval_id)},
        {"$set": {
            "status": "rejected",
            "approved_by": user["id"],
            "approved_by_name": user["name"],
            "rejection_reason": reason,
            "resolved_at": datetime.now(timezone.utc).isoformat()
        }}
    )
    await create_audit_log(user["id"], user["name"], "reject", "approval", approval_id)
    return {"message": "Request rejected"}

async def _unified_pending_approvals() -> int:
    """Iter 53: every pending item an approver can act on, across all five approval sources."""
    return (await db.approvals.count_documents({"status": "pending"})
            + await db.projects.count_documents({"status": "submitted", "deleted_at": {"$exists": False}})
            + await db.deletion_requests.count_documents({"status": "pending"})
            + await db.inbound_action_requests.count_documents({"status": "pending"})
            + await db.purchase_orders.count_documents({"status": "pending"}))


HARD_DELETE_ENTITY_TYPES = ("sale", "purchase_order", "delivery", "partner")


async def execute_approval_action(approval: dict, request: Optional[Request] = None) -> str:
    """Execute the actual action when an approval is granted. Raises HTTPException(409) on failure so the
    approval stays pending instead of being marked approved with an 'Error: …' string (Iter 53 fix)."""
    atype = approval["type"]
    payload = approval.get("data_payload", {})
    entity_id = approval.get("entity_id", "")
    try:
        if atype == "deletion":
            entity_type = approval.get("entity_type", "")
            reason = approval.get("description") or "Approved deletion request"
            if entity_type == "project" and entity_id:
                await db.projects.update_one(
                    {"_id": ObjectId(entity_id)},
                    {"$set": {"deleted_at": datetime.now(timezone.utc).isoformat(), "status": "deleted"}}
                )
                return "Project deleted"
            elif entity_type == "inventory_item" and entity_id:
                await db.inventory_items.delete_one({"_id": ObjectId(entity_id)})
                return "Inventory item deleted"
            elif entity_type in ("sale", "purchase_order", "delivery") and entity_id and request is not None:
                # Iter 53: manager-requested hard deletes run through the SAME admin-only hard-delete handlers
                fn = {"sale": hard_delete_sale, "purchase_order": hard_delete_po, "delivery": hard_delete_delivery}[entity_type]
                res = await fn(entity_id, HardDeletePayload(reason=reason, gst_warning_acknowledged=bool(payload.get("gst_warning_acknowledged"))), request)
                return res.get("message", f"{entity_type} deleted")
            elif entity_type == "partner" and entity_id and request is not None:
                res = await _partner_delete_endpoint(entity_id, request, {"reason": reason})
                return res.get("message", "Partner deleted")
            raise ValueError(f"Nothing to delete for entity_type '{entity_type}'")
        elif atype == "margin_change":
            if entity_id and "item_margins" in payload:
                project = await db.projects.find_one({"_id": ObjectId(entity_id)})
                if project:
                    items = project.get("selected_items", [])
                    for mu in payload["item_margins"]:
                        idx = mu.get("index")
                        if idx is not None and 0 <= idx < len(items):
                            items[idx]["margin_percentage"] = float(mu.get("margin_percentage", 0))
                    new_est = await build_cost_estimation(items, project.get("manual_costs", []), project.get("custom_fields"))
                    await db.projects.update_one(
                        {"_id": ObjectId(entity_id)},
                        {"$set": {"selected_items": items, "cost_estimation": new_est, "updated_at": datetime.now(timezone.utc).isoformat()}}
                    )
                    return "Margins updated"
        
        elif atype == "quotation_approval":
            if entity_id:
                await db.projects.update_one(
                    {"_id": ObjectId(entity_id)},
                    {"$set": {"status": "approved", "approved_at": datetime.now(timezone.utc).isoformat(), "updated_at": datetime.now(timezone.utc).isoformat()}}
                )
                return "Quotation approved"
        
        elif atype == "inventory_edit":
            if entity_id and payload:
                update_fields = {}
                for k in ["name", "unit_price", "gst_percentage", "quantity", "category", "description"]:
                    if k in payload:
                        update_fields[k] = payload[k]
                if update_fields:
                    update_fields["updated_at"] = datetime.now(timezone.utc).isoformat()
                    await db.inventory_items.update_one(
                        {"_id": ObjectId(entity_id)},
                        {"$set": update_fields}
                    )
                    return "Inventory item updated"
        
        elif atype == "user_access_change":
            user_id = payload.get("user_id")
            new_role = payload.get("new_role")
            if user_id and new_role:
                await db.users.update_one(
                    {"_id": ObjectId(user_id)},
                    {"$set": {"role": new_role}}
                )
                return f"User role changed to {new_role}"
        
        raise ValueError("No action matched this approval — check type/entity_type/data_payload")
    except HTTPException as e:
        logger.error(f"Approval execution refused: {e.detail}")
        raise HTTPException(status_code=409, detail=f"Could not execute the approved action: {e.detail}")
    except Exception as e:
        logger.error(f"Approval execution error: {e}")
        raise HTTPException(status_code=409, detail=f"Could not execute the approved action: {e}")

# ================== PERMISSIONS MANAGEMENT ==================

@api_router.get("/permissions")
async def get_all_permissions(request: Request):
    await require_role("admin")(request)
    return {role: await get_permissions(role) for role in ("admin", "manager", "staff")}


@api_router.get("/permissions/catalog")
async def permissions_catalog(request: Request):
    """Every page and option, grouped like the menu — the Permissions page is drawn from this."""
    await get_current_user(request)
    return access_policy.catalog()


@api_router.get("/permissions/me")
async def my_permissions(request: Request):
    """The caller's switches, with each option already off when its page is off (what the screens should follow)."""
    user = await get_current_user(request)
    perms = dict(await get_permissions(user["role"]))
    if user["role"] != "admin":
        for key, opt in access_policy.OPTIONS.items():
            perms[key] = bool(perms.get(key)) and bool((perms.get(opt["page"]) or {}).get("view"))
    return {"role": user["role"], "permissions": perms}


@api_router.get("/permissions/{role_name}")
async def get_role_permissions(role_name: str, request: Request):
    user = await get_current_user(request)
    if role_name != user["role"] and user["role"] != "admin":
        raise HTTPException(status_code=403, detail="You can only read your own role’s permissions")
    return {"role": role_name, "permissions": await get_permissions(role_name)}


@api_router.put("/permissions/{role_name}")
async def update_role_permissions(role_name: str, request: Request):
    user = await require_role("admin")(request)
    if role_name not in ("manager", "staff"):
        raise HTTPException(status_code=400, detail="Admins always have every permission — only Manager and Staff can be changed")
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

@api_router.get("/company/logo-base64")
async def get_logo_base64():
    """Return company logo as base64 data URL to bypass CORS for PDF generation"""
    company = await db.company_profiles.find_one({"is_active": True})
    if not company:
        company = await db.company_profiles.find_one({})
    logo_url = company.get("logo_url") if company else None
    if not logo_url:
        return {"logo_base64": None}
    # If already base64
    if logo_url.startswith("data:"):
        return {"logo_base64": logo_url}
    try:
        import httpx
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(logo_url)
            if resp.status_code == 200:
                ct = resp.headers.get("content-type", "image/png")
                b64 = base64.b64encode(resp.content).decode("utf-8")
                return {"logo_base64": f"data:{ct};base64,{b64}"}
    except Exception as e:
        logger.error(f"Failed to fetch logo for base64: {e}")
    return {"logo_base64": None}

# ================== FORM TABS (Dynamic Form Engine) ==================

@api_router.get("/form-tabs")
async def get_form_tabs(request: Request):
    user = await get_current_user(request)
    query = {}
    if user["role"] != "admin":
        query["active"] = True
        query["roles_visible"] = user["role"]
    tabs = await db.form_tabs.find(query, {"_id": 0}).sort("order", 1).to_list(100)
    for t in tabs:
        doc = await db.form_tabs.find_one({"slug": t.get("slug")})
        if doc:
            t["id"] = str(doc["_id"])
        t.setdefault("system", False)
    return tabs

@api_router.post("/form-tabs")
async def create_form_tab(tab: FormTabCreate, request: Request):
    user = await require_permission(request, "can_manage_company")
    slug = tab.name.strip().lower().replace(" ", "_")
    slug = "".join(c for c in slug if c.isalnum() or c == "_")
    existing = await db.form_tabs.find_one({"slug": slug})
    if existing:
        raise HTTPException(status_code=400, detail="A tab with this name already exists")
    # Insert before site_docs: find max order among non-site_docs tabs
    non_docs = await db.form_tabs.find({"slug": {"$ne": "site_docs"}}).sort("order", -1).to_list(1)
    next_order = (non_docs[0]["order"] + 1) if non_docs else 1
    # Push site_docs order up
    await db.form_tabs.update_one({"slug": "site_docs"}, {"$set": {"order": next_order + 1}})
    doc = {
        "name": tab.name.strip(),
        "slug": slug,
        "fields": [f.model_dump() for f in tab.fields],
        "roles_visible": tab.roles_visible,
        "order": next_order,
        "active": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat()
    }
    result = await db.form_tabs.insert_one(doc)
    await create_audit_log(user["id"], user["name"], "create", "form_tab", str(result.inserted_id), None, {"name": tab.name})
    return {"id": str(result.inserted_id), "message": "Form tab created"}

@api_router.put("/form-tabs/reorder")
async def reorder_form_tabs(request: Request):
    await require_permission(request, "can_manage_company")
    body = await request.json()
    order_list = body.get("order", [])
    for idx, tab_id in enumerate(order_list):
        await db.form_tabs.update_one({"_id": ObjectId(tab_id)}, {"$set": {"order": idx + 1, "updated_at": datetime.now(timezone.utc).isoformat()}})
    return {"message": "Tabs reordered"}

@api_router.put("/form-tabs/{tab_id}")
async def update_form_tab(tab_id: str, updates: FormTabUpdate, request: Request):
    user = await require_permission(request, "can_manage_company")
    tab = await db.form_tabs.find_one({"_id": ObjectId(tab_id)})
    if not tab:
        raise HTTPException(status_code=404, detail="Tab not found")
    update_data = {"updated_at": datetime.now(timezone.utc).isoformat()}
    if updates.name is not None:
        update_data["name"] = updates.name.strip()
        # System tabs keep their original slug (used to identify hardcoded content)
        if not tab.get("system"):
            new_slug = updates.name.strip().lower().replace(" ", "_")
            new_slug = "".join(c for c in new_slug if c.isalnum() or c == "_")
            existing = await db.form_tabs.find_one({"slug": new_slug, "_id": {"$ne": ObjectId(tab_id)}})
            if existing:
                raise HTTPException(status_code=400, detail="A tab with this name already exists")
            update_data["slug"] = new_slug
    if updates.fields is not None:
        update_data["fields"] = [f.model_dump() for f in updates.fields]
    if updates.roles_visible is not None:
        update_data["roles_visible"] = updates.roles_visible
    if updates.active is not None:
        if updates.active is False and tab.get("system"):   # Customer, Location… are the New project form itself
            raise HTTPException(status_code=400, detail="A system step can't be switched off — it's part of the New project form. You can add or remove its extra fields.")
        update_data["active"] = updates.active
    await db.form_tabs.update_one({"_id": ObjectId(tab_id)}, {"$set": update_data})
    await create_audit_log(user["id"], user["name"], "update", "form_tab", tab_id)
    return {"message": "Tab updated"}

@api_router.delete("/form-tabs/{tab_id}")
async def delete_form_tab(tab_id: str, request: Request):
    user = await require_permission(request, "can_manage_company")
    tab = await db.form_tabs.find_one({"_id": ObjectId(tab_id)})
    if not tab:
        raise HTTPException(status_code=404, detail="Tab not found")
    if tab.get("system"):   # Customer, Location… are the New project form's own steps
        raise HTTPException(status_code=400, detail="A system tab can't be deleted — add or remove its extra fields instead")
    await db.form_tabs.delete_one({"_id": ObjectId(tab_id)})
    await create_audit_log(user["id"], user["name"], "delete", "form_tab", tab_id, {"name": tab.get("name")})
    return {"message": "Tab deleted"}

# ================== DAILY UPDATES ==================

@api_router.post("/daily-updates")
async def create_daily_update(update: DailyUpdateCreate, request: Request):
    user = await get_current_user(request)
    doc = {
        "project_id": update.project_id,
        "update_type": update.update_type,
        "data": update.data,
        "created_by": user["id"],
        "created_by_name": user["name"],
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    result = await db.daily_updates.insert_one(doc)
    return {"id": str(result.inserted_id), "message": "Update created"}

@api_router.get("/daily-updates")
async def list_daily_updates(request: Request, project_id: str = None, update_type: str = None, date_from: str = None, date_to: str = None):
    user = await get_current_user(request)
    query = {}
    if user["role"] not in ("admin", "manager"):
        query["created_by"] = user["id"]
    if project_id:
        query["project_id"] = project_id
    if update_type:
        query["update_type"] = update_type
    if date_from:
        query.setdefault("created_at", {})["$gte"] = date_from
    if date_to:
        query.setdefault("created_at", {})["$lte"] = date_to + "T23:59:59"
    updates = await db.daily_updates.find(query).sort("created_at", -1).to_list(500)
    for u in updates:
        u["id"] = str(u.pop("_id"))
    return updates

@api_router.get("/daily-updates/project/{project_id}")
async def get_project_updates(project_id: str, request: Request):
    await get_current_user(request)
    updates = await db.daily_updates.find({"project_id": project_id}).sort("created_at", -1).to_list(200)
    for u in updates:
        u["id"] = str(u.pop("_id"))
    return updates

@api_router.put("/daily-updates/{update_id}")
async def update_daily_update(update_id: str, body: DailyUpdateUpdate, request: Request):
    user = await get_current_user(request)
    doc = await db.daily_updates.find_one({"_id": ObjectId(update_id)}) if ObjectId.is_valid(update_id) else None
    if not doc:
        raise HTTPException(status_code=404, detail="Update not found")
    if user["role"] not in ("admin", "manager") and doc.get("created_by") != user["id"]:
        raise HTTPException(status_code=403, detail="You can only change your own entries")
    update_data = {"updated_at": datetime.now(timezone.utc).isoformat()}
    if body.data is not None:
        update_data["data"] = body.data
    if body.update_type is not None:
        update_data["update_type"] = body.update_type
    await db.daily_updates.update_one({"_id": ObjectId(update_id)}, {"$set": update_data})
    return {"message": "Update modified"}

@api_router.delete("/daily-updates/{update_id}")
async def delete_daily_update(update_id: str, request: Request):
    user = await get_current_user(request)
    doc = await db.daily_updates.find_one({"_id": ObjectId(update_id)}) if ObjectId.is_valid(update_id) else None
    if not doc:
        raise HTTPException(status_code=404, detail="Update not found")
    if user["role"] not in ("admin", "manager") and doc.get("created_by") != user["id"]:
        raise HTTPException(status_code=403, detail="You can only delete your own entries")
    await db.daily_updates.delete_one({"_id": doc["_id"]})
    return {"message": "Update deleted"}

# ================== PAYMENTS ==================

@api_router.post("/payments")
async def create_payment(payment: PaymentCreate, request: Request):
    user = await get_current_user(request)
    project = await project_in_scope(user, payment.project_id)   # another branch's project reads as not found
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    doc = {
        "project_id": payment.project_id,
        "amount": payment.amount,
        "payment_method": payment.payment_method,
        "notes": payment.notes,
        "recorded_by": user["id"],
        "recorded_by_name": user["name"],
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    result = await db.payments.insert_one(doc)
    return {"id": str(result.inserted_id), "message": "Payment recorded"}

@api_router.get("/payments/project/{project_id}")
async def get_project_payments(project_id: str, request: Request):
    await get_current_user(request)
    payments = await db.payments.find({"project_id": project_id}).sort("created_at", -1).to_list(200)
    for p in payments:
        p["id"] = str(p.pop("_id"))
    return payments

# ================== MATERIAL USAGE LOGS ==================

@api_router.post("/material-usage")
async def create_material_usage(usage: MaterialUsageCreate, request: Request):
    user = await get_current_user(request)
    doc = {
        "project_id": usage.project_id,
        "item_name": usage.item_name,
        "estimated_qty": usage.estimated_qty,
        "actual_qty": usage.actual_qty,
        "wastage": usage.wastage,
        "variance": usage.actual_qty - usage.estimated_qty,
        "notes": usage.notes,
        "logged_by": user["id"],
        "logged_by_name": user["name"],
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    result = await db.material_usage_logs.insert_one(doc)
    return {"id": str(result.inserted_id), "message": "Usage logged"}

@api_router.get("/material-usage/project/{project_id}")
async def get_project_material_usage(project_id: str, request: Request):
    await get_current_user(request)
    logs = await db.material_usage_logs.find({"project_id": project_id}).sort("created_at", -1).to_list(200)
    for l in logs:
        l["id"] = str(l.pop("_id"))
    return logs

# ================== DATA COMPLETENESS ==================

@api_router.get("/projects/{project_id}/completeness")
async def get_project_completeness(project_id: str, request: Request):
    await get_current_user(request)
    project = await db.projects.find_one({"_id": ObjectId(project_id)})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    score = 0
    checks = {}
    # Customer details (20%)
    cust = project.get("customer", {})
    cust_ok = bool(cust.get("name") and cust.get("phone") and cust.get("address"))
    checks["customer_details"] = cust_ok
    if cust_ok: score += 20
    # Site data (20%)
    loc = project.get("location", {})
    site_ok = bool(loc.get("address") or (loc.get("latitude") and loc.get("longitude")))
    checks["site_data"] = site_ok
    if site_ok: score += 20
    # Electrical data (15%)
    elec = project.get("electrical", {})
    elec_ok = bool(elec.get("sanction_load_kw") and elec.get("monthly_consumption_units"))
    checks["electrical_data"] = elec_ok
    if elec_ok: score += 15
    # Costing (20%)
    items = project.get("selected_items", [])
    cost_ok = len(items) > 0
    checks["costing"] = cost_ok
    if cost_ok: score += 20
    # Site photos / Drive link (10%)
    drive_ok = bool(project.get("drive_folder_link")) or _site_photos_summary(project.get("site_photos"))["photos"] > 0
    checks["site_docs"] = drive_ok
    if drive_ok: score += 10
    # Daily updates (15%)
    update_count = await db.daily_updates.count_documents({"project_id": project_id})
    updates_ok = update_count >= 1
    checks["daily_updates"] = updates_ok
    if updates_ok: score += 15
    return {"score": min(score, 100), "checks": checks, "update_count": update_count}

# ================== PROJECT REPORT (Per-Project Download) ==================

@api_router.get("/projects/{project_id}/report")
async def get_project_report(project_id: str, request: Request):
    await get_current_user(request)
    project = await db.projects.find_one({"_id": ObjectId(project_id)})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    payments = await db.payments.find({"project_id": project_id}).to_list(100)
    for p in payments:
        p["id"] = str(p.pop("_id"))
    material_logs = await db.material_usage_logs.find({"project_id": project_id}).to_list(100)
    for m in material_logs:
        m["id"] = str(m.pop("_id"))
    updates = await db.daily_updates.find({"project_id": project_id}).sort("created_at", -1).to_list(100)
    for u in updates:
        u["id"] = str(u.pop("_id"))
    total_paid = sum(p.get("amount", 0) for p in payments)
    total_cost = project.get("cost_estimation", {}).get("total_cost", 0)
    return {
        "project": {
            "id": project_id,
            "ref": project.get("reference_number", ""),
            "customer": project.get("customer", {}),
            "location": project.get("location", {}),
            "status": project.get("status", ""),
            "electrical": project.get("electrical", {}),
            "solar_system": project.get("solar_system", {}),
            "cost_estimation": project.get("cost_estimation", {}),
            "selected_items": project.get("selected_items", []),
            "manual_costs": project.get("manual_costs", []),
            "site_measurements": project.get("site_measurements", {}),
            "created_at": project.get("created_at", ""),
            "updated_at": project.get("updated_at", "")
        },
        "payments": payments,
        "total_paid": total_paid,
        "balance": max(0, total_cost - total_paid),
        "payment_status": "Paid" if total_paid >= total_cost and total_cost > 0 else "Partial" if total_paid > 0 else "Pending",
        "material_usage": material_logs,
        "daily_updates": updates
    }

# ================== CUSTOMER CREDITS ==================

@api_router.post("/credits")
async def create_credit(credit: CustomerCreditCreate, request: Request):
    user = await require_module(request, "module_credits", "create")
    if not math.isfinite(credit.total_amount) or credit.total_amount <= 0 or credit.total_amount > 1e10:
        raise HTTPException(status_code=400, detail="Enter the amount owed (more than ₹0)")
    if not credit.customer_name.strip():
        raise HTTPException(status_code=400, detail="Enter the customer's name")
    if credit.due_date:
        try:
            datetime.strptime(credit.due_date[:10], "%Y-%m-%d")
        except ValueError:
            raise HTTPException(status_code=400, detail="Due date must be a date (YYYY-MM-DD)")
    doc = {
        "customer_name": credit.customer_name.strip(), "customer_phone": credit.customer_phone,
        "invoice_ref": credit.invoice_ref, "total_amount": round(credit.total_amount, 2),
        "amount_paid": 0, "balance": round(credit.total_amount, 2),
        "due_date": credit.due_date, "status": "active", "notes": credit.notes,
        "location_id": user.get("default_location_id"),
        "created_by": user["id"], "created_by_name": user["name"],
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    result = await db.customer_credits.insert_one(doc)
    return {"id": str(result.inserted_id), "message": "Credit created"}

@api_router.get("/credits")
async def list_credits(request: Request, status: str = None):
    user = await get_current_user(request)
    query = {}
    if status and status != "all": query["status"] = status
    query.update(location_scope_filter(user))   # a branch sees its own customers' credit (and unassigned ones)
    credits = await db.customer_credits.find(query).sort("created_at", -1).to_list(500)
    now = datetime.now(timezone.utc)
    today = _today_ist()
    from credit_interest import load_rate_inputs, annotate_credit
    _ri = await load_rate_inputs(db)
    for c in credits:
        c["id"] = str(c.pop("_id"))
        # Overdue from the day AFTER the due date in India — comparing with midnight UTC made credits overdue
        # at 5:30 in the morning of the day they were due
        if c.get("due_date") and c.get("status") == "active" and len(str(c["due_date"])) >= 10 and today > str(c["due_date"])[:10]:
            c["status"] = "overdue"
            await db.customer_credits.update_one({"_id": ObjectId(c["id"])}, {"$set": {"status": "overdue"}})
        c.update(annotate_credit(c, _ri["default_pct"], _ri["customer_rates"], now))
    return credits


class CreditRateIn(BaseModel):
    monthly_pct: Optional[float] = None  # None clears the override


@api_router.put("/credits/{credit_id}/interest-rate")
async def set_credit_interest_rate(credit_id: str, payload: CreditRateIn, request: Request):
    """Iter 54: per-record override of the implied credit-interest rate (reporting only)."""
    user = await require_module(request, "module_credits", "edit")
    if not ObjectId.is_valid(credit_id) or not await db.customer_credits.find_one({"_id": ObjectId(credit_id)}):
        raise HTTPException(status_code=404, detail="Credit not found")
    if payload.monthly_pct is not None and (payload.monthly_pct < 0 or payload.monthly_pct > 100):
        raise HTTPException(status_code=400, detail="monthly_pct must be between 0 and 100")
    upd = {"$set": {"interest_rate_override": payload.monthly_pct}} if payload.monthly_pct is not None else {"$unset": {"interest_rate_override": ""}}
    await db.customer_credits.update_one({"_id": ObjectId(credit_id)}, upd)
    await create_audit_log(user["id"], user["name"], "credit_interest_rate_override", "customer_credit", credit_id, None, {"monthly_pct": payload.monthly_pct}, "Credit interest rate override")
    return {"message": "Rate updated", "interest_rate_override": payload.monthly_pct}


class CustomerRateIn(BaseModel):
    customer_name: str
    monthly_pct: Optional[float] = None


@api_router.get("/credits/customer-rates")
async def list_customer_rates(request: Request):
    await get_current_user(request)
    return [{"customer_name": r.get("customer_name"), "customer_key": r["customer_key"], "monthly_pct": r["monthly_pct"]} async for r in db.customer_credit_rates.find({})]


@api_router.put("/credits/customer-rates")
async def set_customer_rate(payload: CustomerRateIn, request: Request):
    """Iter 54: per-customer override (applies to all of that customer's credit records without a record override)."""
    user = await require_module(request, "module_credits", "edit")
    key = payload.customer_name.strip().lower()
    if not key:
        raise HTTPException(status_code=400, detail="customer_name is required")
    if payload.monthly_pct is None:
        await db.customer_credit_rates.delete_one({"customer_key": key})
    else:
        if payload.monthly_pct < 0 or payload.monthly_pct > 100:
            raise HTTPException(status_code=400, detail="monthly_pct must be between 0 and 100")
        await db.customer_credit_rates.update_one({"customer_key": key}, {"$set": {"customer_name": payload.customer_name.strip(), "monthly_pct": payload.monthly_pct, "updated_by": user["id"], "updated_at": datetime.now(timezone.utc).isoformat()}}, upsert=True)
    await create_audit_log(user["id"], user["name"], "customer_credit_rate_override", "customer_credit_rate", key, None, {"monthly_pct": payload.monthly_pct}, "Customer credit interest rate override")
    return {"message": "Customer rate updated", "customer_key": key, "monthly_pct": payload.monthly_pct}

@api_router.post("/credits/{credit_id}/pay")
async def record_credit_payment(credit_id: str, payment: CreditPaymentCreate, request: Request):
    user = await get_current_user(request)
    credit = await db.customer_credits.find_one({"_id": ObjectId(credit_id)})
    if not credit or not location_allowed(user, credit.get("location_id")): raise HTTPException(status_code=404, detail="Credit not found")
    amount = float(payment.amount or 0)
    if not math.isfinite(amount) or amount <= 0:
        raise HTTPException(status_code=400, detail="The payment amount must be more than ₹0")
    if credit.get("status") in ("closed", "cancelled"):
        raise HTTPException(status_code=400, detail=f"This credit is already {credit['status']} — nothing is due on it")
    # Credits made by a direct sale kept the paid part as paid_amount; reading only amount_paid ignored it, so
    # paying the rest left the credit open (and the sale itself never saw the payment)
    paid_before = float(credit.get("amount_paid", credit.get("paid_amount", 0)) or 0)
    due = round(float(credit.get("total_amount") or 0) - paid_before, 2)
    if amount > due + 1:
        raise HTTPException(status_code=400, detail=f"₹{amount:,.2f} is more than the ₹{max(due, 0):,.2f} still due")
    if credit.get("reference_type") == "sale" and credit.get("reference_id"):
        from sales import record_sale_payment as _sale_payment  # noqa: E402
        sale = await db.sales.find_one({"_id": ObjectId(credit["reference_id"])}) if ObjectId.is_valid(str(credit["reference_id"])) else None
        if sale:
            out = await _sale_payment(db, sale, {"amount": amount, "mode": payment.payment_method, "reference": payment.notes, "received_by": user.get("id")})
            await db.credit_payments.insert_one({"credit_id": credit_id, "amount": round(amount, 2), "payment_method": payment.payment_method, "notes": payment.notes,
                                                 "recorded_by": user["name"], "created_at": datetime.now(timezone.utc).isoformat()})
            return {"message": "Payment recorded", "new_balance": max(out["balance_due"], 0)}
    pay_doc = {"credit_id": credit_id, "amount": round(amount, 2), "payment_method": payment.payment_method, "notes": payment.notes, "recorded_by": user["name"], "created_at": datetime.now(timezone.utc).isoformat()}
    await db.credit_payments.insert_one(pay_doc)
    new_paid = round(paid_before + amount, 2)
    new_balance = round(max(0, float(credit["total_amount"]) - new_paid), 2)
    new_status = "closed" if new_balance <= 0 else credit.get("status", "active")
    await db.customer_credits.update_one({"_id": ObjectId(credit_id)}, {"$set": {"amount_paid": new_paid, "balance": new_balance, "status": new_status}})
    return {"message": "Payment recorded", "new_balance": new_balance}

@api_router.get("/credits/{credit_id}/payments")
async def get_credit_payments(credit_id: str, request: Request):
    await get_current_user(request)
    payments = await db.credit_payments.find({"credit_id": credit_id}).sort("created_at", -1).to_list(100)
    for p in payments: p["id"] = str(p.pop("_id"))
    return payments

@api_router.delete("/credits/{credit_id}")
async def delete_credit(credit_id: str, request: Request):
    user = await require_module(request, "module_credits", "delete")
    credit = await db.customer_credits.find_one({"_id": ObjectId(credit_id)})
    if not credit or not location_allowed(user, credit.get("location_id")):
        raise HTTPException(status_code=404, detail="Credit not found")
    if credit.get("reference_type") == "sale" and credit.get("status") not in ("closed", "cancelled"):
        raise HTTPException(status_code=400, detail=f"This credit belongs to sale {credit.get('invoice_number') or ''} — cancel or return the sale instead, so the sale and its stock stay right".replace("  ", " "))
    await db.customer_credits.delete_one({"_id": credit["_id"]})
    await db.credit_payments.delete_many({"credit_id": credit_id})
    await create_audit_log(user["id"], user["name"], "delete", "customer_credit", credit_id, {k: v for k, v in credit.items() if k != "_id"}, None)
    return {"message": "Credit deleted"}

# ================== PURCHASE ORDERS (INBOUND) ==================

async def _next_doc_sequence(key: str) -> int:
    doc = await db.counters.find_one_and_update(
        {"_id": key}, {"$inc": {"seq": 1}}, upsert=True, return_document=ReturnDocument.AFTER,
    )
    return doc["seq"]

@api_router.get("/purchase-orders/next-number")
async def preview_po_number(request: Request, location_id: Optional[str] = None):
    """Preview (without consuming) the auto-generated PO number for a branch."""
    user = await get_current_user(request)
    location_id = location_id or user.get("default_location_id")
    loc_code = None
    if location_id and ObjectId.is_valid(location_id):
        loc = await db.locations.find_one({"_id": ObjectId(location_id)})
        loc_code = loc.get("code") if loc else None
    counter = await db.counters.find_one({"_id": f"po_number_{loc_code or 'HO'}"}) or {}
    return {"po_number": f"PO-{loc_code or 'HO'}-{int(counter.get('seq', 0)) + 1:04d}"}

def _check_po_items(items) -> None:
    """PO lines must be real: at least one, a quantity above 0, no negative price (a negative quantity would take
    stock away when the PO is received)."""
    if not isinstance(items, list) or not items or not all(isinstance(i, dict) for i in items):
        raise HTTPException(status_code=400, detail="Add at least one item to the purchase order")
    for i in items:
        try:
            q, p = float(i.get("qty", 0) or 0), float(i.get("unit_price", 0) or 0)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail=f"{i.get('name') or 'An item'}: enter the quantity and price as numbers")
        if not (math.isfinite(q) and math.isfinite(p)) or q <= 0 or p < 0 or q > 1e7 or p > 1e10:
            raise HTTPException(status_code=400, detail=f"{i.get('name') or 'An item'}: the quantity must be more than 0 and the price can't be negative")


def _po_not_from_odoo(po) -> None:
    """A purchase order copied from Odoo is for reference: Odoo approves it, receives the stock and pays the vendor."""
    if po and po.get("source") == "odoo":
        raise HTTPException(status_code=400, detail=f"PO {po.get('po_number')} comes from Odoo — approve, receive and change it in Odoo")


async def insert_purchase_order(user: dict, *, supplier_name: str, supplier_contact: str, items: list, expected_delivery: str,
                                notes: str, location_id: Optional[str], po_number: Optional[str] = None, extra: Optional[dict] = None) -> dict:
    """Number and save a purchase order (status pending → normal approval). Used by New PO and by a chosen vendor quote."""
    _check_po_items(items)
    total = sum(float(i.get("qty", 0) or 0) * float(i.get("unit_price", 0) or 0) for i in items)
    location_id = location_id or user.get("default_location_id")
    loc_code = None
    if location_id and ObjectId.is_valid(str(location_id)):
        loc = await db.locations.find_one({"_id": ObjectId(location_id)})
        loc_code = loc.get("code") if loc else None
    seq = await _next_doc_sequence(f"po_number_{loc_code or 'HO'}")
    manual = (po_number or "").strip()
    if manual:
        if len(manual) > 40:
            raise HTTPException(status_code=400, detail="PO number must be 40 characters or fewer")
        clash = await db.purchase_orders.find_one({
            "po_number": {"$regex": f"^{re.escape(manual)}$", "$options": "i"},
            "supplier_name": {"$regex": f"^{re.escape(supplier_name.strip())}$", "$options": "i"},
        })
        if clash:
            raise HTTPException(status_code=409, detail=f"PO number '{manual}' already exists for {supplier_name.strip()} (created {str(clash.get('created_at', ''))[:10]}, status {clash.get('status')}). Use a different number.")
    doc = {
        "po_number": manual or f"PO-{loc_code or 'HO'}-{seq:04d}",
        "po_number_manual": bool(manual),
        "supplier_name": supplier_name, "supplier_contact": supplier_contact,
        "items": items, "total_amount": round(total, 2),
        "expected_delivery": expected_delivery, "notes": notes,
        "location_id": location_id,
        "status": "pending", "qc": None, "transport": None, "storage_location": None,
        "created_by": user["id"], "created_by_name": user["name"],
        "created_at": datetime.now(timezone.utc).isoformat(),
        **(extra or {}),
    }
    result = await db.purchase_orders.insert_one(doc)
    return {"id": str(result.inserted_id), "po_number": doc["po_number"], "total_amount": doc["total_amount"]}

async def _po_vendor(vendor_id: Optional[str], supplier_name: str) -> dict:
    """The vendor a PO is raised on (Nov 2026: picked from the Vendors list, never typed). Older callers that send only
    supplier_name are matched to an active vendor of exactly that name."""
    v = None
    if vendor_id:
        if not ObjectId.is_valid(vendor_id):
            raise HTTPException(status_code=400, detail="That vendor was not found")
        v = await db.vendors.find_one({"_id": ObjectId(vendor_id)})
        if not v:
            raise HTTPException(status_code=400, detail="That vendor was not found")
    elif (supplier_name or "").strip():
        v = await db.vendors.find_one({"name": {"$regex": f"^{re.escape(supplier_name.strip())}$", "$options": "i"}, "active": {"$ne": False}})
    if not v:
        raise HTTPException(status_code=400, detail="Pick the vendor from the list. A new supplier is added under Purchases → Vendors first.")
    if v.get("active") is False:
        raise HTTPException(status_code=400, detail=f"{v['name']} is marked inactive in Vendors")
    if v.get("blocked"):
        raise HTTPException(status_code=400, detail=f"{v['name']} is blocked: {v.get('blocked_reason') or 'see Vendors'}")
    return v


@api_router.post("/purchase-orders")
async def create_po(po: PurchaseOrderCreate, request: Request):
    user = await require_module(request, "module_purchase_inbound", "create")
    # Procurement rule (Oct 2026): material is bought after comparing vendor quotes (Purchases → Purchase requests).
    # Admins may still raise a PO directly; the reason is kept on the PO.
    from procurement import merge_settings as _proc_settings  # noqa: E402
    ps = _proc_settings(await db.procurement_settings.find_one({"key": "defaults"}))
    _check_po_items(po.items)
    total = sum(float(i.get("qty", 0) or 0) * float(i.get("unit_price", 0) or 0) for i in po.items)
    direct = ps["require_quotes"] and total >= float(ps["skip_below_amount"] or 0)
    if direct and user["role"] != "admin":
        raise HTTPException(status_code=400, detail=f"Get {ps['min_quotes']} vendor quotes first: Purchases → Purchase requests. "
                                                    "Only an admin can raise a PO without quotes.")
    vendor = await _po_vendor(po.vendor_id, po.supplier_name)
    extra = {"direct_po": True, "direct_reason": (po.skip_reason or "").strip()[:300] or "No reason given"} if direct else {}
    extra["vendor_id"] = str(vendor["_id"])
    contact = (po.supplier_contact or "").strip() or " · ".join(x for x in (vendor.get("contact_person"), vendor.get("phone")) if x)
    out = await insert_purchase_order(user, supplier_name=vendor["name"], supplier_contact=contact, items=po.items,
                                      expected_delivery=po.expected_delivery, notes=po.notes, location_id=po.location_id,
                                      po_number=po.po_number, extra=extra)
    return {"id": out["id"], "po_number": out["po_number"], "message": "PO created"}

@api_router.get("/purchase-orders")
async def list_pos(request: Request, status: str = None, location_id: str = None):
    user = await get_current_user(request)
    query = {}
    if status and status != "all": query["status"] = status
    loc_filter = location_scope_filter(user, location_id)
    if loc_filter: query.update(loc_filter)
    pos = await db.purchase_orders.find(query).sort("created_at", -1).to_list(500)
    for p in pos: p["id"] = str(p.pop("_id"))
    return pos

@api_router.delete("/purchase-orders/{po_id}")
async def delete_po(po_id: str, request: Request):
    """Iter 43 Change 2 — a PO can be deleted freely while still 'pending' (nothing physical
    happened yet); once approved/arrived/received it must go through the existing reverse-inbound flow."""
    user = await require_module(request, "module_purchase_inbound", "delete")
    po = await db.purchase_orders.find_one({"_id": ObjectId(po_id)})
    _po_not_from_odoo(po)
    if not po:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    if po.get("status") != "pending":
        raise HTTPException(status_code=400, detail="Only a still-pending PO can be deleted — use the reversal flow once it has progressed")
    await db.purchase_orders.delete_one({"_id": ObjectId(po_id)})
    await create_audit_log(user["id"], user["name"], "delete", "purchase_order", po_id, {"supplier_name": po.get("supplier_name")}, None)
    return {"message": "Purchase order deleted"}

@api_router.put("/purchase-orders/{po_id}/approve")
async def approve_po(po_id: str, request: Request):
    user = await require_permission(request, "can_approve_purchase")
    po = await db.purchase_orders.find_one({"_id": ObjectId(po_id)})
    _po_not_from_odoo(po)
    if not po:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    if po.get("status") != "pending":
        raise HTTPException(status_code=400, detail="Only a pending PO can be approved")
    await db.purchase_orders.update_one({"_id": ObjectId(po_id)}, {"$set": {"status": "approved", "approved_by": user["name"], "approved_at": datetime.now(timezone.utc).isoformat()}})
    return {"message": "PO approved"}

@api_router.get("/inventory/storage-locations")
async def storage_location_options(request: Request, location_id: Optional[str] = None):
    """Iter 53: distinct zone/aisle/shelf/rack/bin values already used on inventory items, for the cascading picker."""
    await get_current_user(request)
    q = {"location_id": location_id} if location_id else {}
    combos = []
    async for it in db.inventory_items.find(q, {"zone": 1, "aisle": 1, "shelf": 1, "rack": 1, "bin_location": 1}):
        combos.append({"zone": it.get("zone") or None, "aisle": it.get("aisle") or None, "shelf": it.get("shelf") or None, "rack": it.get("rack") or None, "bin": it.get("bin_location") or None})
    combos = [c for c in combos if any(c.values())]
    return {"combos": combos, "zones": sorted({c["zone"] for c in combos if c["zone"]}), "aisles": sorted({c["aisle"] for c in combos if c["aisle"]}),
            "shelves": sorted({c["shelf"] for c in combos if c["shelf"]}), "racks": sorted({c["rack"] for c in combos if c["rack"]}), "bins": sorted({c["bin"] for c in combos if c["bin"]})}

@api_router.put("/purchase-orders/{po_id}/reject")
async def reject_po(po_id: str, request: Request):
    """Iter 53: a pending PO can be rejected (kept for history, never received)."""
    user = await require_permission(request, "can_approve_purchase")
    body = await request.json() if (await request.body()) else {}
    po = await db.purchase_orders.find_one({"_id": ObjectId(po_id)})
    _po_not_from_odoo(po)
    if not po:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    if po.get("status") != "pending":
        raise HTTPException(status_code=400, detail="Only a pending PO can be rejected")
    now_iso = datetime.now(timezone.utc).isoformat()
    await db.purchase_orders.update_one({"_id": ObjectId(po_id)}, {"$set": {"status": "rejected", "rejected_by": user["id"], "rejected_by_name": user["name"],
                                                                            "rejected_at": now_iso, "rejection_reason": body.get("reason", "")}})
    await create_audit_log(user["id"], user["name"], "reject", "purchase_order", po_id, None, {"reason": body.get("reason", "")})
    return {"message": "PO rejected"}

async def _json_object(request: Request) -> Dict[str, Any]:
    """The request's JSON body as a dict — an empty or malformed body reads as {} instead of a server error."""
    try:
        body = await request.json()
    except Exception:
        return {}
    return body if isinstance(body, dict) else {}


# A PO is received only after approval: pending / rejected ones never reach stock, and a received (completed) one
# can't be put back to "arrived" and received a second time.
_PO_STEP_FROM = {"arrival": ("approved", "arrived"), "qc": ("approved", "arrived", "qc_done"), "inbound": ("approved", "arrived", "qc_done")}


async def _po_for_step(po_id: str, step: str, user: Dict[str, Any]) -> Dict[str, Any]:
    po = await db.purchase_orders.find_one({"_id": ObjectId(po_id)})
    if not po or not location_allowed(user, po.get("location_id")):
        raise HTTPException(status_code=404, detail="Purchase order not found")
    _po_not_from_odoo(po)
    status = po.get("status")
    if status not in _PO_STEP_FROM[step]:
        if status == "completed":
            raise HTTPException(status_code=400, detail="This PO has already been received. Use Edit to correct a quantity, or Reverse to undo it.")
        if status == "pending":
            raise HTTPException(status_code=400, detail="This PO hasn't been approved yet — approve it first")
        if status == "rejected":
            raise HTTPException(status_code=400, detail="This PO was rejected — raise a new PO instead")
        raise HTTPException(status_code=400, detail=f"Record the arrival before the QC check (this PO is '{status}')")
    return po


@api_router.put("/purchase-orders/{po_id}/arrival")
async def record_arrival(po_id: str, request: Request):
    body = await _json_object(request)
    user = await get_current_user(request)
    await _po_for_step(po_id, "arrival", user)
    transport = {"transporter": body.get("transporter",""), "vehicle": body.get("vehicle",""), "driver_contact": body.get("driver_contact",""), "lr_number": body.get("lr_number","")}
    await db.purchase_orders.update_one({"_id": ObjectId(po_id)}, {"$set": {"status": "arrived", "transport": transport, "arrived_at": datetime.now(timezone.utc).isoformat()}})
    return {"message": "Arrival recorded"}

@api_router.put("/purchase-orders/{po_id}/qc")
async def record_qc(po_id: str, request: Request):
    body = await _json_object(request)
    user = await get_current_user(request)
    await _po_for_step(po_id, "qc", user)
    qc = {"qty_check": body.get("qty_check", "pass"), "damage_check": body.get("damage_check", "pass"), "spec_match": body.get("spec_match", "pass"), "overall": body.get("overall", "pass"), "notes": body.get("notes", "")}
    await db.purchase_orders.update_one({"_id": ObjectId(po_id)}, {"$set": {"status": "qc_done", "qc": qc, "qc_at": datetime.now(timezone.utc).isoformat()}})
    return {"message": "QC recorded"}

@api_router.put("/purchase-orders/{po_id}/inbound")
async def complete_inbound(po_id: str, request: Request):
    body = await _json_object(request)
    current_user = await get_current_user(request)
    if not await check_module_permission(current_user, "module_purchase_inbound", "create"):
        raise HTTPException(status_code=403, detail="You don't have permission to receive inventory against a purchase order")

    po = await _po_for_step(po_id, "inbound", current_user)

    # Iter 53: structured storage location {zone, aisle, shelf, rack, bin} (deeper levels optional) — no free text
    raw_loc = body.get("storage_location") or {}
    if isinstance(raw_loc, str):
        raise HTTPException(status_code=400, detail="storage_location must be structured: {zone, aisle, shelf, rack, bin}")
    loc_struct = {k: (str(raw_loc.get(k) or "").strip() or None) for k in ("zone", "aisle", "shelf", "rack", "bin")}
    if not any(loc_struct.values()):
        raise HTTPException(status_code=400, detail="Pick at least a zone or a bin for where this stock is being placed")
    location = " / ".join(f"{k.title()} {v}" for k, v in loc_struct.items() if v)
    now_iso = datetime.now(timezone.utc).isoformat()
    received_items, failed_lines, movements, matched = [], [], [], []
    # Match every line first: the old loop added stock line by line and then refused on an unmatched line, so the
    # earlier lines' stock stayed added and a retry added it again
    for item in po.get("items", []):
        if item.get("service"):
            continue   # freight / service lines (a PO from a vendor quote adds one) aren't stock — they blocked the inbound
        inv_item = None
        if item.get("inventory_item_id") and ObjectId.is_valid(str(item["inventory_item_id"])):
            inv_item = await db.inventory_items.find_one({"_id": ObjectId(item["inventory_item_id"])})
        if not inv_item and item.get("sku_code"):
            inv_item = await db.inventory_items.find_one({"sku_code": item["sku_code"]})
        if not inv_item:
            failed_lines.append(item.get("name", "Unknown item"))
            continue
        try:
            qty = float(item.get("qty", 0) or 0)
        except (TypeError, ValueError):
            qty = -1
        if not math.isfinite(qty) or qty < 0:
            raise HTTPException(status_code=400, detail=f"{inv_item['name']}: the PO quantity isn't a valid number — fix the PO first")
        matched.append((inv_item, qty))
    if failed_lines:
        raise HTTPException(status_code=400,
            detail=f"Could not match to an inventory item: {', '.join(failed_lines)}. Link each PO line to an inventory item before completing the inbound.")
    for inv_item, qty in matched:
        received_items.append({
            "inventory_item_id": str(inv_item["_id"]), "name": inv_item["name"],
            "sku_code": inv_item.get("sku_code"), "qty_received": qty, "received_at": now_iso,
        })
    # Claim the PO before touching stock, so two clicks on "Complete inbound" can't both add the stock
    claimed = await db.purchase_orders.update_one({"_id": po["_id"], "status": po.get("status")}, {"$set": {
        "status": "completed", "storage_location": location, "storage_location_struct": loc_struct, "completed_at": now_iso,
        "received_items": received_items,
        "completed_by": current_user["id"], "completed_by_name": current_user["name"],
    }})
    if claimed.matched_count == 0:
        raise HTTPException(status_code=400, detail="This PO has already been received. Use Edit to correct a quantity, or Reverse to undo it.")
    loc_set = {k: v for k, v in {"zone": loc_struct["zone"], "aisle": loc_struct["aisle"], "shelf": loc_struct["shelf"], "rack": loc_struct["rack"], "bin_location": loc_struct["bin"]}.items() if v}
    for inv_item, qty in matched:
        await db.inventory_items.update_one({"_id": inv_item["_id"]}, {"$inc": {"quantity": qty}, "$set": loc_set})
        movements.append({
            "inventory_item_id": str(inv_item["_id"]), "movement_type": "purchase_inbound", "quantity": qty,
            "reference_type": "purchase_order", "reference_id": po_id,
            "note": f"PO inbound: {inv_item['name']}", "created_by": current_user["id"], "created_at": now_iso,
        })
    if movements:
        await db.inventory_movements.insert_many(movements)
    await create_audit_log(current_user["id"], current_user["name"], "inbound_completed", "purchase_order", po_id,
                            None, received_items)
    return {"message": "Inbound completed, inventory updated", "received_items": received_items}


@api_router.put("/purchase-orders/{po_id}/inbound/edit")
async def edit_inbound(po_id: str, payload: InboundEditRequest, request: Request):
    """Correct a completed inbound's received quantities. Applies only the DELTA to stock."""
    current_user = await get_current_user(request)
    if not await check_module_permission(current_user, "module_purchase_inbound", "edit"):
        raise HTTPException(status_code=403, detail="You don't have permission to edit a completed inbound")

    po = await db.purchase_orders.find_one({"_id": ObjectId(po_id)})
    _po_not_from_odoo(po)
    if not po or po.get("status") != "completed":
        raise HTTPException(status_code=400, detail="Only a completed inbound can be edited")

    lines = payload.lines
    old_by_id = {r["inventory_item_id"]: r for r in po.get("received_items", [])}
    now_iso = datetime.now(timezone.utc).isoformat()
    new_received, deltas, movements = [], [], []

    # Check every line before changing any stock (a refusal half-way used to leave the earlier lines' stock changed)
    seen, planned = set(), []
    for line in lines:
        inv_id = line.inventory_item_id
        new_qty = float(line.qty_received)
        if not math.isfinite(new_qty) or new_qty < 0 or new_qty > 1e7:
            raise HTTPException(status_code=400, detail="A received quantity can't be negative — enter 0 or more")
        if not ObjectId.is_valid(str(inv_id)):
            raise HTTPException(status_code=400, detail=f"Inventory item {inv_id} not found")
        if inv_id in seen:
            raise HTTPException(status_code=400, detail="The same item is listed twice — enter its total received quantity once")
        seen.add(inv_id)
        old_entry = old_by_id.get(inv_id, {})
        old_qty = float(old_entry.get("qty_received", 0))
        delta = new_qty - old_qty
        inv_item = await db.inventory_items.find_one({"_id": ObjectId(inv_id)})
        if not inv_item:
            raise HTTPException(status_code=400, detail=f"Inventory item {inv_id} not found")
        if delta != 0 and inv_item.get("quantity", 0) + delta < 0:
            raise HTTPException(status_code=400,
                detail=f"Cannot reduce '{inv_item['name']}' by {abs(delta)} — only {inv_item.get('quantity', 0)} left in stock (some has already been issued or sold elsewhere)")
        planned.append((line, inv_id, inv_item, old_entry, old_qty, new_qty, delta))

    for line, inv_id, inv_item, old_entry, old_qty, new_qty, delta in planned:
        if delta != 0:
            await db.inventory_items.update_one({"_id": ObjectId(inv_id)}, {"$inc": {"quantity": delta}})
            deltas.append({"inventory_item_id": inv_id, "name": inv_item["name"], "old_qty": old_qty, "new_qty": new_qty, "delta": delta})
            movements.append({
                "inventory_item_id": inv_id, "movement_type": "purchase_inbound_edit", "quantity": delta,
                "reference_type": "purchase_order", "reference_id": po_id,
                "note": f"Inbound correction: {inv_item['name']} ({old_qty} → {new_qty})",
                "created_by": current_user["id"], "created_at": now_iso,
            })
        new_received.append({**old_entry, "inventory_item_id": inv_id, "name": inv_item["name"],
                              "sku_code": inv_item.get("sku_code"), "qty_received": new_qty,
                              "notes": line.notes if line.notes is not None else old_entry.get("notes"),
                              "received_at": old_entry.get("received_at", now_iso)})
    # Lines the edit didn't mention stay as received — dropping them made a later reversal leave their stock behind
    new_received += [r for iid, r in old_by_id.items() if iid not in seen]

    if movements:
        await db.inventory_movements.insert_many(movements)
    edit_entry = {"edited_by": current_user["name"], "edited_at": now_iso, "deltas": deltas,
                  "storage_location_changed": bool(payload.storage_location and payload.storage_location != po.get("storage_location"))}
    update_fields = {
        "received_items": new_received, "edited_at": now_iso, "edited_by": current_user["name"], "edited": True,
    }
    if payload.storage_location:
        update_fields["storage_location"] = payload.storage_location
    await db.purchase_orders.update_one({"_id": ObjectId(po_id)}, {
        "$set": update_fields,
        "$push": {"edit_history": edit_entry},
    })
    await create_audit_log(current_user["id"], current_user["name"], "inbound_edited", "purchase_order", po_id,
                            old_by_id, new_received, details=json.dumps(deltas))
    return {"message": "Inbound updated", "deltas": deltas}


@api_router.delete("/purchase-orders/{po_id}/inbound")
async def reverse_inbound(po_id: str, request: Request):
    """Undo a completed inbound. Admins act directly; others without delete rights are queued for admin approval."""
    current_user = await get_current_user(request)
    po = await db.purchase_orders.find_one({"_id": ObjectId(po_id)})
    _po_not_from_odoo(po)
    if not po or po.get("status") != "completed":
        raise HTTPException(status_code=400, detail="Only a completed inbound can be reversed")

    now_iso = datetime.now(timezone.utc).isoformat()
    can_delete = await check_module_permission(current_user, "module_purchase_inbound", "delete")
    if not can_delete:
        existing = await db.inbound_action_requests.find_one({"po_id": po_id, "status": "pending"})
        if existing:
            return {"status": "pending_approval", "message": "A reversal request for this PO is already awaiting admin approval"}
        await db.inbound_action_requests.insert_one({
            "po_id": po_id, "supplier_name": po.get("supplier_name"), "action": "reverse",
            "requested_by": current_user["id"], "requested_by_name": current_user["name"],
            "status": "pending", "requested_at": now_iso, "location_id": po.get("location_id"),
            "received_items_snapshot": po.get("received_items", []),
        })
        await create_audit_log(current_user["id"], current_user["name"], "inbound_reversal_requested", "purchase_order", po_id)
        return {"status": "pending_approval", "message": "You don't have permission to reverse a completed inbound — request sent to an admin for approval"}

    blocked = []
    for r in po.get("received_items", []):
        inv_item = await db.inventory_items.find_one({"_id": ObjectId(r["inventory_item_id"])})
        if inv_item and inv_item.get("quantity", 0) < r.get("qty_received", 0):
            blocked.append(f"{r['name']} — only {inv_item.get('quantity', 0)} left, {r.get('qty_received', 0)} was received (some already issued or sold)")
    if blocked:
        raise HTTPException(status_code=400, detail="Cannot reverse — stock has already moved: " + "; ".join(blocked))

    movements = []
    for r in po.get("received_items", []):
        await db.inventory_items.update_one({"_id": ObjectId(r["inventory_item_id"])}, {"$inc": {"quantity": -r.get("qty_received", 0)}})
        movements.append({
            "inventory_item_id": r["inventory_item_id"], "movement_type": "purchase_inbound_reversal",
            "quantity": -r.get("qty_received", 0), "reference_type": "purchase_order", "reference_id": po_id,
            "note": f"Inbound reversed: {r['name']}", "created_by": current_user["id"], "created_at": now_iso,
        })
    if movements:
        await db.inventory_movements.insert_many(movements)
    await db.purchase_orders.update_one({"_id": ObjectId(po_id)}, {
        "$set": {"status": "qc_done", "received_items": [], "reversed_at": now_iso, "reversed_by": current_user["name"]},
        "$unset": {"completed_at": ""},
    })
    await create_audit_log(current_user["id"], current_user["name"], "inbound_reversed", "purchase_order", po_id,
                            po.get("received_items"), None)
    return {"status": "reversed", "message": "Inbound reversed, stock reverted"}


# ── Inbound reversal approval queue (managers without delete rights → admin, location-scoped) ──
@api_router.get("/inbound-action-requests")
async def list_inbound_action_requests(request: Request, status: Optional[str] = None):
    user = await require_role("admin", "manager")(request)
    query = {"status": status} if status else {}
    docs = await db.inbound_action_requests.find(query).sort("requested_at", -1).to_list(200)
    docs = [d for d in docs if _can_manage_request_location(user, d.get("location_id"))]
    return [{**{k: v for k, v in d.items() if k != "_id"}, "id": str(d["_id"])} for d in docs]


@api_router.post("/inbound-action-requests/{req_id}/approve")
async def approve_inbound_action_request(req_id: str, request: Request):
    user = await require_role("admin", "manager")(request)
    doc = await db.inbound_action_requests.find_one({"_id": ObjectId(req_id)})
    if not doc or doc.get("status") != "pending":
        raise HTTPException(status_code=400, detail="This request is no longer pending")
    if not _can_manage_request_location(user, doc.get("location_id")):
        raise HTTPException(status_code=403, detail="This request belongs to a location outside your assignment")
    po = await db.purchase_orders.find_one({"_id": ObjectId(doc["po_id"])})
    if not po or po.get("status") != "completed":
        raise HTTPException(status_code=400, detail="PO is no longer in a completed state")

    now_iso = datetime.now(timezone.utc).isoformat()
    blocked = []
    for r in po.get("received_items", []):
        inv_item = await db.inventory_items.find_one({"_id": ObjectId(r["inventory_item_id"])})
        if inv_item and inv_item.get("quantity", 0) < r.get("qty_received", 0):
            blocked.append(f"{r['name']} — only {inv_item.get('quantity', 0)} left")
    if blocked:
        raise HTTPException(status_code=400, detail="Cannot reverse — stock has already moved: " + "; ".join(blocked))

    movements = []
    for r in po.get("received_items", []):
        await db.inventory_items.update_one({"_id": ObjectId(r["inventory_item_id"])}, {"$inc": {"quantity": -r.get("qty_received", 0)}})
        movements.append({
            "inventory_item_id": r["inventory_item_id"], "movement_type": "purchase_inbound_reversal",
            "quantity": -r.get("qty_received", 0), "reference_type": "purchase_order", "reference_id": doc["po_id"],
            "note": f"Inbound reversed (approved): {r['name']}", "created_by": user["id"], "created_at": now_iso,
        })
    if movements:
        await db.inventory_movements.insert_many(movements)
    await db.purchase_orders.update_one({"_id": ObjectId(doc["po_id"])}, {
        "$set": {"status": "qc_done", "received_items": [], "reversed_at": now_iso, "reversed_by": user["name"]},
        "$unset": {"completed_at": ""},
    })
    await db.inbound_action_requests.update_one({"_id": ObjectId(req_id)}, {"$set": {
        "status": "approved", "resolved_by": user["id"], "resolved_by_name": user["name"], "resolved_at": now_iso,
    }})
    await create_audit_log(user["id"], user["name"], "inbound_reversal_approved", "purchase_order", doc["po_id"])
    return {"message": "Reversal approved and applied"}


@api_router.post("/inbound-action-requests/{req_id}/reject")
async def reject_inbound_action_request(req_id: str, request: Request):
    user = await require_role("admin", "manager")(request)
    doc = await db.inbound_action_requests.find_one({"_id": ObjectId(req_id)})
    if not doc or doc.get("status") != "pending":
        raise HTTPException(status_code=400, detail="This request is no longer pending")
    if not _can_manage_request_location(user, doc.get("location_id")):
        raise HTTPException(status_code=403, detail="This request belongs to a location outside your assignment")
    r = await db.inbound_action_requests.update_one(
        {"_id": ObjectId(req_id), "status": "pending"},
        {"$set": {"status": "rejected", "resolved_by": user["id"], "resolved_by_name": user["name"],
                   "resolved_at": datetime.now(timezone.utc).isoformat()}})
    if r.matched_count == 0:
        raise HTTPException(status_code=400, detail="This request is no longer pending")
    return {"message": "Request rejected"}


# ── Generic action-request queue (delivery cancel, asset archive, sale cancel — Iter 42/43) ──
async def _apply_action_request(doc: Dict[str, Any]):
    rt, rid = doc["resource_type"], doc["resource_id"]
    now_iso = datetime.now(timezone.utc).isoformat()
    if rt == "delivery":
        await db.deliveries.update_one({"_id": ObjectId(rid)}, {"$set": {"status": "cancelled", "cancelled_at": now_iso}})
    elif rt == "asset":
        await db.assets.update_one({"_id": ObjectId(rid)}, {"$set": {"active": False, "status": "scrapped"}})
    elif rt == "sale":
        from sales import apply_sale_cancellation
        await apply_sale_cancellation(db, rid)
    elif rt == "brand_return" and doc.get("action") == "delete":
        await _delete_brand_return(rid, doc.get("requested_by"), doc.get("requested_by_name"), doc.get("reason") or "", approved=True)
    else:
        raise HTTPException(status_code=400, detail=f"Unknown resource type: {rt}")


def _can_manage_request_location(user: Dict[str, Any], location_id: Optional[str]) -> bool:
    """Iter 43 Change 3c — managers may only approve/reject requests scoped to their assigned
    location(s); admins and legacy (locationless) requests remain unrestricted."""
    if user.get("role") == "admin" or not location_id:
        return True
    return location_id in (user.get("location_ids") or [])


@api_router.get("/action-requests")
async def list_action_requests(request: Request, status: Optional[str] = None, resource_type: Optional[str] = None):
    user = await require_role("admin", "manager")(request)
    query: Dict[str, Any] = {}
    if status: query["status"] = status
    if resource_type: query["resource_type"] = resource_type
    docs = await db.action_requests.find(query).sort("requested_at", -1).to_list(200)
    docs = [d for d in docs if _can_manage_request_location(user, d.get("location_id"))]
    return [{**{k: v for k, v in d.items() if k != "_id"}, "id": str(d["_id"])} for d in docs]


@api_router.post("/action-requests/{req_id}/approve")
async def approve_action_request(req_id: str, request: Request):
    user = await require_role("admin", "manager")(request)
    doc = await db.action_requests.find_one({"_id": ObjectId(req_id)})
    if not doc or doc.get("status") != "pending":
        raise HTTPException(status_code=400, detail="This request is no longer pending")
    if not _can_manage_request_location(user, doc.get("location_id")):
        raise HTTPException(status_code=403, detail="This request belongs to a location outside your assignment")
    await _apply_action_request(doc)
    await db.action_requests.update_one({"_id": ObjectId(req_id)}, {"$set": {
        "status": "approved", "resolved_by": user["id"], "resolved_by_name": user["name"],
        "resolved_at": datetime.now(timezone.utc).isoformat(),
    }})
    await create_audit_log(user["id"], user["name"], f"{doc['resource_type']}_{doc['action']}_approved", doc["resource_type"], doc["resource_id"])
    return {"message": "Request approved and applied"}


@api_router.post("/action-requests/{req_id}/reject")
async def reject_action_request(req_id: str, request: Request):
    user = await require_role("admin", "manager")(request)
    doc = await db.action_requests.find_one({"_id": ObjectId(req_id)})
    if not doc or doc.get("status") != "pending":
        raise HTTPException(status_code=400, detail="This request is no longer pending")
    if not _can_manage_request_location(user, doc.get("location_id")):
        raise HTTPException(status_code=403, detail="This request belongs to a location outside your assignment")
    try:
        rejection_reason = ((await request.json()) or {}).get("reason", "")
    except Exception:
        rejection_reason = ""
    r = await db.action_requests.update_one(
        {"_id": ObjectId(req_id), "status": "pending"},
        {"$set": {"status": "rejected", "resolved_by": user["id"], "resolved_by_name": user["name"],
                   "rejection_reason": rejection_reason, "resolved_at": datetime.now(timezone.utc).isoformat()}})
    if r.matched_count == 0:
        raise HTTPException(status_code=400, detail="This request is no longer pending")
    return {"message": "Request rejected"}

# ================== DELIVERY OUTBOUND ==================

@api_router.post("/deliveries")
async def create_delivery(delivery: DeliveryOutboundCreate, request: Request):
    user = await require_module(request, "module_delivery_outbound", "create")
    pid = str(delivery.project_id or "")
    project = await db.projects.find_one({"_id": ObjectId(pid)}, {"location_id": 1}) if ObjectId.is_valid(pid) else None
    if project and not location_allowed(user, project.get("location_id")):
        raise HTTPException(status_code=404, detail="Project not found")   # not to another branch's project
    doc = {
        "project_id": delivery.project_id, "customer_name": delivery.customer_name,
        "customer_address": delivery.customer_address, "customer_contact": delivery.customer_contact,
        "items": delivery.items, "transporter_name": delivery.transporter_name,
        "vehicle_number": delivery.vehicle_number, "driver_contact": delivery.driver_contact,
        "dispatch_date": delivery.dispatch_date, "delivery_date": delivery.delivery_date,
        "distance_km": delivery.distance_km, "notes": delivery.notes,
        "location_id": (project or {}).get("location_id") or user.get("default_location_id"),
        "status": "dispatched", "created_by": user["id"], "created_by_name": user["name"],
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    result = await db.deliveries.insert_one(doc)
    return {"id": str(result.inserted_id), "message": "Delivery created"}

@api_router.get("/deliveries")
async def list_deliveries(request: Request, status: str = None, location_id: str = None):
    user = await get_current_user(request)
    query = {}
    if status and status != "all": query["status"] = status
    loc_filter = location_scope_filter(user, location_id)
    if loc_filter:
        query.update(loc_filter)
    dels = await db.deliveries.find(query).sort("created_at", -1).to_list(500)
    for d in dels: d["id"] = str(d.pop("_id"))
    return dels

@api_router.put("/deliveries/{delivery_id}/complete")
async def complete_delivery(delivery_id: str, request: Request):
    await get_current_user(request)
    await db.deliveries.update_one({"_id": ObjectId(delivery_id)}, {"$set": {"status": "delivered", "completed_at": datetime.now(timezone.utc).isoformat()}})
    return {"message": "Delivery completed"}


@api_router.put("/deliveries/{delivery_id}")
async def edit_delivery(delivery_id: str, payload: DeliveryOutboundEdit, request: Request):
    """Edit a delivery's items/transporter/dates. Dispatched deliveries editable by anyone with edit
    rights; delivered ones require admin + a stated reason, since changing history is unusual."""
    current_user = await get_current_user(request)
    if not await check_module_permission(current_user, "module_delivery_outbound", "edit"):
        raise HTTPException(status_code=403, detail="You don't have permission to edit deliveries")
    d = await db.deliveries.find_one({"_id": ObjectId(delivery_id)})
    if not d:
        raise HTTPException(status_code=404, detail="Delivery not found")
    if d.get("status") == "delivered":
        if current_user["role"] != "admin":
            raise HTTPException(status_code=403, detail="Only an admin can edit a delivery that has already been delivered")
        if not payload.admin_reason:
            raise HTTPException(status_code=400, detail="Please state a reason for editing a delivered outbound — this is unusual and gets logged")
    elif d.get("status") != "dispatched":
        raise HTTPException(status_code=400, detail=f"Cannot edit a delivery that is '{d.get('status')}'")

    if payload.items is not None and d.get("project_id"):
        recon = await db.material_reconciliation.find_one({"project_id": d["project_id"]})
        if recon and not payload.confirm_reconciliation_impact:
            return {"status": "needs_confirmation",
                    "message": "This project's material reconciliation has already started — changing quantities here will change its 'issued' figures. Confirm to proceed."}

    now_iso = datetime.now(timezone.utc).isoformat()
    before = {k: d.get(k) for k in ("items", "transporter_name", "vehicle_number", "driver_contact", "dispatch_date", "delivery_date", "notes")}
    update_fields: Dict[str, Any] = {"edited": True, "edited_at": now_iso, "edited_by": current_user["name"]}
    for field in ("items", "transporter_name", "vehicle_number", "driver_contact", "dispatch_date", "delivery_date", "notes"):
        val = getattr(payload, field)
        if val is not None:
            update_fields[field] = val
    if d.get("status") == "delivered":
        update_fields["post_delivery_edit_reason"] = payload.admin_reason
    after = {k: update_fields.get(k, before.get(k)) for k in before}
    edit_entry = {"edited_by": current_user["name"], "edited_at": now_iso, "before": before, "after": after,
                  "reason": payload.admin_reason if d.get("status") == "delivered" else None}
    await db.deliveries.update_one({"_id": ObjectId(delivery_id)}, {"$set": update_fields, "$push": {"edit_history": edit_entry}})
    await create_audit_log(current_user["id"], current_user["name"], "delivery_edited", "delivery", delivery_id, before, after)
    return {"status": "updated", "message": "Delivery updated"}


@api_router.delete("/deliveries/{delivery_id}")
async def cancel_delivery(delivery_id: str, request: Request):
    """Cancel a dispatched-but-not-yet-delivered outbound. No stock is decremented on dispatch
    today, so cancellation has nothing to restore — it just voids the record."""
    current_user = await get_current_user(request)
    d = await db.deliveries.find_one({"_id": ObjectId(delivery_id)})
    if not d:
        raise HTTPException(status_code=404, detail="Delivery not found")
    if d.get("status") != "dispatched":
        raise HTTPException(status_code=400, detail="Only a dispatched (not yet delivered) outbound can be cancelled")

    can_delete = await check_module_permission(current_user, "module_delivery_outbound", "delete")
    now_iso = datetime.now(timezone.utc).isoformat()
    if not can_delete:
        existing = await db.action_requests.find_one({"resource_type": "delivery", "resource_id": delivery_id, "status": "pending"})
        if existing:
            return {"status": "pending_approval", "message": "A cancellation request for this delivery is already awaiting admin approval"}
        await db.action_requests.insert_one({
            "resource_type": "delivery", "resource_id": delivery_id, "action": "cancel",
            "requested_by": current_user["id"], "requested_by_name": current_user["name"],
            "status": "pending", "requested_at": now_iso, "location_id": d.get("location_id"),
            "snapshot": {k: v for k, v in d.items() if k != "_id"},
        })
        await create_audit_log(current_user["id"], current_user["name"], "delivery_cancel_requested", "delivery", delivery_id)
        return {"status": "pending_approval", "message": "You don't have permission to cancel this delivery — request sent to an admin for approval"}

    await db.deliveries.update_one({"_id": ObjectId(delivery_id)}, {"$set": {"status": "cancelled", "cancelled_at": now_iso, "cancelled_by": current_user["name"]}})
    await create_audit_log(current_user["id"], current_user["name"], "delivery_cancelled", "delivery", delivery_id, d.get("items"), None)
    return {"status": "cancelled", "message": "Delivery cancelled"}

# ================== BRAND RETURNS ==================

@api_router.post("/returns")
async def create_return(ret: BrandReturnCreate, request: Request):
    user = await get_current_user(request)
    doc = {
        "project_id": ret.project_id, "supplier_name": ret.supplier_name,
        "item_name": ret.item_name, "quantity": ret.quantity,
        "reason": ret.reason, "notes": ret.notes,
        "status": "pending", "created_by": user["id"], "created_by_name": user["name"],
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    result = await db.brand_returns.insert_one(doc)
    return {"id": str(result.inserted_id), "message": "Return created"}

@api_router.get("/returns")
async def list_returns(request: Request, status: str = None):
    await get_current_user(request)
    query = {}
    if status and status != "all": query["status"] = status
    rets = await db.brand_returns.find(query).sort("created_at", -1).to_list(500)
    pending = {r["resource_id"] async for r in db.action_requests.find({"resource_type": "brand_return", "action": "delete", "status": "pending"}, {"resource_id": 1})}
    for r in rets:
        r["id"] = str(r.pop("_id"))
        r["delete_pending"] = r["id"] in pending
    return rets

@api_router.put("/returns/{return_id}/complete")
async def complete_return(return_id: str, request: Request):
    await get_current_user(request)
    await db.brand_returns.update_one({"_id": ObjectId(return_id)}, {"$set": {"status": "completed", "completed_at": datetime.now(timezone.utc).isoformat()}})
    return {"message": "Return completed"}


async def _brand_return_dependency(return_id: str) -> Optional[str]:
    """Iter 58 — name the downstream record that blocks deleting a brand return, or None."""
    entry = await db.account_entries.find_one({"$or": [{"reference_id": return_id}, {"return_id": return_id}]})
    if entry:
        return f"account entry '{entry.get('description') or entry.get('entry_type') or entry['_id']}' (₹{entry.get('amount', 0):,}) is already posted against this return"
    names = await db.list_collection_names()
    if "supplier_credit_notes" in names:
        cn = await db.supplier_credit_notes.find_one({"return_id": return_id})
        if cn:
            return f"supplier credit note {cn.get('credit_note_number') or cn['_id']} has already been issued against this return"
    po = await db.purchase_orders.find_one({"return_id": return_id})
    if po:
        return f"purchase order {po.get('po_number')} is linked to this return"
    return None


async def _delete_brand_return(return_id: str, user_id: str, user_name: str, reason: str, approved: bool = False):
    doc = await db.brand_returns.find_one({"_id": ObjectId(return_id)})
    if not doc:
        raise HTTPException(status_code=404, detail="Return not found")
    dep = await _brand_return_dependency(return_id)
    if dep:
        raise HTTPException(status_code=409, detail=f"Cannot delete this return: {dep}. Remove that record first.")
    snapshot = {**{k: v for k, v in doc.items() if k != "_id"}, "id": return_id}
    await db.brand_returns.delete_one({"_id": doc["_id"]})
    await db.action_requests.update_many({"resource_type": "brand_return", "resource_id": return_id, "status": "pending"},
                                         {"$set": {"status": "superseded", "resolved_at": datetime.now(timezone.utc).isoformat()}})
    await create_audit_log(user_id, user_name, "brand_return_deleted", "brand_return", return_id, snapshot, None,
                           details=f"{'Approved deletion' if approved else 'Admin deletion'} — reason: {reason}")
    return snapshot


class ReturnDeletePayload(BaseModel):
    reason: str = Field(..., min_length=3)


@api_router.delete("/returns/{return_id}")
async def delete_return(return_id: str, payload: ReturnDeletePayload, request: Request):
    """Iter 58 — admin deletes directly; anyone else files an approval request. Snapshot always kept in the audit log."""
    user = await get_current_user(request)
    if not ObjectId.is_valid(return_id):
        raise HTTPException(status_code=400, detail="Invalid id")
    doc = await db.brand_returns.find_one({"_id": ObjectId(return_id)})
    if not doc:
        raise HTTPException(status_code=404, detail="Return not found")
    dep = await _brand_return_dependency(return_id)
    if dep:
        raise HTTPException(status_code=409, detail=f"Cannot delete this return: {dep}. Remove that record first.")
    if user["role"] == "admin":
        await _delete_brand_return(return_id, user["id"], user["name"], payload.reason)
        return {"status": "deleted", "message": "Return deleted (snapshot kept in audit log)"}
    now_iso = datetime.now(timezone.utc).isoformat()
    if await db.action_requests.find_one({"resource_type": "brand_return", "resource_id": return_id, "status": "pending"}):
        return {"status": "pending_approval", "message": "A deletion request for this return is already awaiting approval"}
    await db.action_requests.insert_one({
        "resource_type": "brand_return", "resource_id": return_id, "action": "delete", "reason": payload.reason,
        "requested_by": user["id"], "requested_by_name": user["name"], "status": "pending", "requested_at": now_iso,
        "location_id": doc.get("location_id"), "snapshot": {k: v for k, v in doc.items() if k != "_id"},
        "title": f"{doc.get('item_name')} × {doc.get('quantity')}" + (f" · {doc.get('supplier_name')}" if doc.get("supplier_name") else ""),
    })
    await create_audit_log(user["id"], user["name"], "brand_return_delete_requested", "brand_return", return_id, None, None, details=payload.reason)
    return {"status": "pending_approval", "message": "Deletion request sent to a manager/admin for approval"}

# ================== HARD DELETE — Direct Sale / Purchase Inbound / Delivery Outbound (Iter 47) ==================
# Admin-only permanent deletion, distinct from cancellation/reversal. Reverses all side effects,
# blocks on dependent records, requires a written reason, and preserves the full record snapshot
# in the audit trail. Never lets stock go negative.

class HardDeletePayload(BaseModel):
    reason: str
    gst_warning_acknowledged: Optional[bool] = False


async def _is_gst_reported(sale: Dict[str, Any]) -> bool:
    """Warn (never block) when a confirmed direct sale has been reported in a GST filing period."""
    if not sale.get("invoice_number") or sale.get("status") not in ("completed", None, "confirmed"):
        return False
    # Naive heuristic: GST filing usually happens the month after the invoice month, so if the
    # invoice is older than 30 days it's very likely already filed.
    try:
        d = datetime.fromisoformat((sale.get("created_at") or "")[:10])
        return (datetime.now(timezone.utc).replace(tzinfo=None) - d).days > 30
    except Exception:
        return False


@api_router.delete("/hard-delete/sale/{sale_id}")
async def hard_delete_sale(sale_id: str, payload: HardDeletePayload, request: Request):
    """Admin-only permanent deletion of a direct sale. Restores stock, removes any customer-credit
    entry it created, blocks if a warranty claim or return is linked. Full snapshot in audit log."""
    user = await require_role("admin")(request)
    if not payload.reason or len(payload.reason.strip()) < 3:
        raise HTTPException(status_code=400, detail="A reason is required for hard deletion")
    sale = await db.sales.find_one({"_id": ObjectId(sale_id)})
    if not sale:
        raise HTTPException(status_code=404, detail="Sale not found")
    # Dependents
    linked_return = await db.brand_returns.find_one({"sale_id": sale_id})
    linked_warranty = await db.warranty_claims.find_one({"sale_id": sale_id}) if "warranty_claims" in await db.list_collection_names() else None
    if linked_return or linked_warranty:
        raise HTTPException(status_code=400,
                             detail="Cannot hard-delete: this sale has a linked return or warranty claim. Delete the dependent first.")
    # GST warning
    if not payload.gst_warning_acknowledged and await _is_gst_reported(sale):
        raise HTTPException(status_code=409,
                             detail="This sale is old enough to have been reported in a GST filing period. Set gst_warning_acknowledged=true to proceed.")
    # Reverse stock (only if still active)
    if sale.get("status") not in ("cancelled", "returned"):
        for line in sale.get("lines", []):
            item_id = line.get("inventory_item_id")
            if not item_id:
                continue
            qty = float(line.get("quantity") or 0)
            await db.inventory_items.update_one({"_id": ObjectId(item_id)}, {"$inc": {"quantity": qty}})
            await db.inventory_movements.insert_one({
                "inventory_item_id": item_id, "movement_type": "hard_delete_restore", "quantity": qty,
                "reference_type": "sale_hard_delete", "reference_id": sale_id,
                "note": f"Hard-delete restore (reason: {payload.reason})",
                "created_by": user["id"], "created_at": datetime.now(timezone.utc).isoformat(),
            })
    # Remove customer credit tied to this sale
    await db.customer_credits.delete_many({"reference_type": "sale", "reference_id": sale_id})
    # Full snapshot in audit log, then delete
    snapshot = {k: v for k, v in sale.items() if k != "_id"}
    snapshot["_id"] = str(sale["_id"])
    await create_audit_log(user["id"], user["name"], "hard_delete", "sale", sale_id,
                            {"reason": payload.reason, "snapshot": snapshot}, None)
    await db.sales.delete_one({"_id": ObjectId(sale_id)})
    return {"status": "deleted", "message": "Sale hard-deleted; stock restored; snapshot preserved in audit log"}


@api_router.delete("/hard-delete/purchase-order/{po_id}")
async def hard_delete_po(po_id: str, payload: HardDeletePayload, request: Request):
    """Admin-only permanent deletion of a purchase inbound. Subtracts exactly what it added to
    stock, blocked if that stock has since been consumed elsewhere (negative-stock guard)."""
    user = await require_role("admin")(request)
    if not payload.reason or len(payload.reason.strip()) < 3:
        raise HTTPException(status_code=400, detail="A reason is required for hard deletion")
    po = await db.purchase_orders.find_one({"_id": ObjectId(po_id)})
    if not po:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    # Only reverse stock if it was ever received
    received = po.get("received_items") or []
    if received:
        blocked = []
        for r in received:
            inv_item = await db.inventory_items.find_one({"_id": ObjectId(r["inventory_item_id"])})
            if inv_item and inv_item.get("quantity", 0) < r.get("qty_received", 0):
                blocked.append(f"{r.get('name')} — only {inv_item.get('quantity', 0)} left, {r.get('qty_received', 0)} was received")
        if blocked:
            raise HTTPException(status_code=400,
                                 detail="Cannot hard-delete — stock has already moved: " + "; ".join(blocked))
        for r in received:
            await db.inventory_items.update_one({"_id": ObjectId(r["inventory_item_id"])}, {"$inc": {"quantity": -r.get("qty_received", 0)}})
            await db.inventory_movements.insert_one({
                "inventory_item_id": r["inventory_item_id"], "movement_type": "hard_delete_reverse",
                "quantity": -r.get("qty_received", 0), "reference_type": "purchase_order_hard_delete",
                "reference_id": po_id, "note": f"Hard-delete reverse (reason: {payload.reason})",
                "created_by": user["id"], "created_at": datetime.now(timezone.utc).isoformat(),
            })
    snapshot = {k: v for k, v in po.items() if k != "_id"}
    snapshot["_id"] = str(po["_id"])
    await create_audit_log(user["id"], user["name"], "hard_delete", "purchase_order", po_id,
                            {"reason": payload.reason, "snapshot": snapshot}, None)
    await db.purchase_orders.delete_one({"_id": ObjectId(po_id)})
    return {"status": "deleted", "message": "Purchase order hard-deleted; stock reverted; snapshot preserved in audit log"}


@api_router.delete("/hard-delete/delivery/{delivery_id}")
async def hard_delete_delivery(delivery_id: str, payload: HardDeletePayload, request: Request):
    """Admin-only permanent deletion of a delivery outbound. Blocked if the delivery is linked to
    an already-submitted project material reconciliation."""
    user = await require_role("admin")(request)
    if not payload.reason or len(payload.reason.strip()) < 3:
        raise HTTPException(status_code=400, detail="A reason is required for hard deletion")
    d = await db.deliveries.find_one({"_id": ObjectId(delivery_id)})
    if not d:
        raise HTTPException(status_code=404, detail="Delivery not found")
    # Dependent: material reconciliation submitted for the linked project
    if d.get("project_id"):
        recon = await db.material_reconciliation.find_one({"project_id": d["project_id"], "status": {"$in": ["submitted", "approved"]}})
        if recon:
            raise HTTPException(status_code=400,
                                 detail="Cannot hard-delete — this delivery's project has an already-submitted material reconciliation. Resolve or delete the reconciliation first.")
    # Note: current codebase doesn't decrement stock at dispatch, so no stock action needed here.
    snapshot = {k: v for k, v in d.items() if k != "_id"}
    snapshot["_id"] = str(d["_id"])
    await create_audit_log(user["id"], user["name"], "hard_delete", "delivery", delivery_id,
                            {"reason": payload.reason, "snapshot": snapshot}, None)
    await db.deliveries.delete_one({"_id": ObjectId(delivery_id)})
    return {"status": "deleted", "message": "Delivery hard-deleted; snapshot preserved in audit log"}


# ================== WEEKLY AUDITS ==================

@api_router.post("/audits")
async def create_audit(audit: AuditCreate, request: Request):
    user = await require_module(request, "module_audits", "create")
    doc = {
        "title": audit.title, "project_id": audit.project_id,
        "auditor_name": audit.auditor_name, "deadline": audit.deadline,
        "checklist": audit.checklist, "notes": audit.notes,
        "issues": [], "status": "open",
        "created_by": user["id"], "created_by_name": user["name"],
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    result = await db.audits.insert_one(doc)
    return {"id": str(result.inserted_id), "message": "Audit created"}

@api_router.get("/audits")
async def list_audits(request: Request, status: str = None):
    await get_current_user(request)
    query = {}
    if status and status != "all": query["status"] = status
    audits = await db.audits.find(query).sort("created_at", -1).to_list(500)
    for a in audits: a["id"] = str(a.pop("_id"))
    return audits

@api_router.put("/audits/{audit_id}")
async def update_audit(audit_id: str, request: Request):
    body = await request.json()
    await require_module(request, "module_audits", "edit")
    update = {}
    if "checklist" in body: update["checklist"] = body["checklist"]
    if "issues" in body: update["issues"] = body["issues"]
    if "status" in body: update["status"] = body["status"]
    if "notes" in body: update["notes"] = body["notes"]
    update["updated_at"] = datetime.now(timezone.utc).isoformat()
    await db.audits.update_one({"_id": ObjectId(audit_id)}, {"$set": update})
    return {"message": "Audit updated"}

@api_router.put("/audits/{audit_id}/issue")
async def add_audit_issue(audit_id: str, request: Request):
    body = await request.json()
    await require_module(request, "module_audits", "edit")
    issue = {"description": body.get("description",""), "severity": body.get("severity","medium"), "owner_name": body.get("owner_name",""), "fix_deadline": body.get("fix_deadline",""), "status": "open", "created_at": datetime.now(timezone.utc).isoformat()}
    await db.audits.update_one({"_id": ObjectId(audit_id)}, {"$push": {"issues": issue}})
    return {"message": "Issue added"}

# Iter 57 — fast weekly-audit flow: auto week audit, point status board, reusable templates
DEFAULT_AUDIT_TEMPLATES = ["Safety: PPE / harness not used", "Housekeeping: site not clean", "Stock accuracy: count mismatch", "Documentation: checklist incomplete",
                          "Installation quality: loose fixing / cabling", "Tools: missing or damaged", "Vehicle: log / condition"]

@api_router.post("/audits/this-week")
async def get_or_create_week_audit(request: Request):
    user = await require_module(request, "module_audits", "create")
    now = datetime.now(timezone.utc)
    title = f"Weekly Audit {now.strftime('%G-W%V')}"
    doc = await db.audits.find_one({"title": title})
    if not doc:
        doc = {"title": title, "project_id": "", "auditor_name": user["name"], "deadline": (now + timedelta(days=7)).date().isoformat(), "checklist": [], "notes": "",
               "issues": [], "status": "open", "created_by": user["id"], "created_by_name": user["name"], "created_at": now.isoformat()}
        res = await db.audits.insert_one(doc)
        doc["_id"] = res.inserted_id
    doc["id"] = str(doc.pop("_id"))
    return doc

@api_router.put("/audits/{audit_id}/issue/{idx}/status")
async def set_audit_issue_status(audit_id: str, idx: int, request: Request):
    body = await request.json()
    user = await require_module(request, "module_audits", "edit")
    status = body.get("status", "resolved")
    if status not in ("open", "resolved"):
        raise HTTPException(status_code=400, detail="status must be open or resolved")
    doc = await db.audits.find_one({"_id": ObjectId(audit_id)})
    if not doc or idx < 0 or idx >= len(doc.get("issues", [])):
        raise HTTPException(status_code=404, detail="Audit point not found")
    upd = {f"issues.{idx}.status": status, f"issues.{idx}.resolved_at": datetime.now(timezone.utc).isoformat() if status == "resolved" else None,
           f"issues.{idx}.resolved_by": user["name"] if status == "resolved" else None}
    await db.audits.update_one({"_id": doc["_id"]}, {"$set": upd})
    return {"message": "Point updated", "status": status}

@api_router.get("/audit-templates")
async def get_audit_templates(request: Request):
    await get_current_user(request)
    doc = await db.settings.find_one({"type": "audit_templates"})
    return {"templates": doc["templates"] if doc else DEFAULT_AUDIT_TEMPLATES}

@api_router.put("/audit-templates")
async def put_audit_templates(request: Request):
    body = await request.json()
    await require_role("admin", "manager")(request)
    templates = [str(t).strip() for t in body.get("templates", []) if str(t).strip()][:40]
    await db.settings.update_one({"type": "audit_templates"}, {"$set": {"templates": templates, "type": "audit_templates"}}, upsert=True)
    return {"templates": templates}

# ================== EMPLOYEE PERFORMANCE — MANUAL SCORES (Iter 44 Batch C) ==================

class EmployeeScoreCreate(BaseModel):
    user_id: str
    period: str  # YYYY-MM
    score: int  # 1-5
    notes: Optional[str] = ""

@api_router.post("/employee-scores")
async def create_employee_score(payload: EmployeeScoreCreate, request: Request):
    user = await require_role("admin", "manager")(request)
    if not (1 <= payload.score <= 5):
        raise HTTPException(status_code=400, detail="Score must be between 1 and 5")
    target = await db.users.find_one({"_id": ObjectId(payload.user_id)})
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    doc = {
        "user_id": payload.user_id, "user_name": target.get("name", ""),
        "period": payload.period, "score": payload.score, "notes": payload.notes,
        "entered_by": user["id"], "entered_by_name": user["name"],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    result = await db.employee_scores.insert_one(doc)
    await create_audit_log(user["id"], user["name"], "create", "employee_score", str(result.inserted_id), None, {"user_name": doc["user_name"], "score": doc["score"]})
    doc.pop("_id", None)
    doc["id"] = str(result.inserted_id)
    return doc

@api_router.get("/employee-scores")
async def list_employee_scores(request: Request, user_id: Optional[str] = None, period: Optional[str] = None):
    await require_role("admin", "manager")(request)
    q: Dict[str, Any] = {}
    if user_id: q["user_id"] = user_id
    if period: q["period"] = period
    docs = await db.employee_scores.find(q).sort("created_at", -1).to_list(500)
    for d in docs: d["id"] = str(d.pop("_id"))
    return docs

# ================== HEALTH CHECK ==================

@api_router.get("/")
async def root():
    return {"message": "Sensoper Solar Estimator API", "status": "healthy"}

@api_router.get("/health")
async def health_check():
    return {"status": "healthy", "timestamp": datetime.now(timezone.utc).isoformat()}

# ================== STARTUP EVENTS ==================

async def seed_admin_user() -> str:
    """The first admin login — made only from ADMIN_PASSWORD, never from a built-in password (the repository is
    public, so a built-in one is known to everyone). An existing admin's password is never overwritten on restart.
    Recovery: set RESET_ADMIN_PASSWORD=true together with ADMIN_PASSWORD for one restart.
    Returns what happened: created / exists / reset / skipped."""
    admin_email = os.environ.get("ADMIN_EMAIL", "admin@sensoper.com")
    env_password = os.environ.get("ADMIN_PASSWORD") or ""
    existing = await db.users.find_one({"email": admin_email})
    if existing is None:
        if not env_password:
            if not await db.users.find_one({"role": "admin"}):
                logger.warning("No admin login exists and ADMIN_PASSWORD is not set, so none was created. Set ADMIN_PASSWORD "
                               "(and ADMIN_EMAIL) in backend/.env and restart to create the first admin.")
            return "skipped"
        await db.users.insert_one({
            "email": admin_email,
            "password_hash": hash_password(env_password),
            "name": "System Admin",
            "role": "admin",
            "must_reset_password": False,
            "created_at": datetime.now(timezone.utc).isoformat()
        })
        logger.info(f"Admin user created: {admin_email}")
        return "created"
    if env_password and os.environ.get("RESET_ADMIN_PASSWORD", "").lower() in ("1", "true", "yes"):
        await db.users.update_one(
            {"email": admin_email},
            {"$set": {"password_hash": hash_password(env_password), "password_changed_at": datetime.now(timezone.utc).isoformat()}}
        )
        logger.warning(f"Admin password reset from ADMIN_PASSWORD (RESET_ADMIN_PASSWORD set): {admin_email}")
        return "reset"
    return "exists"


@app.on_event("startup")
async def startup_event():
    await _seed_kit_categories(db)
    # Site photos / Google Drive
    await db.site_photo_uploads.create_index("id", unique=True)
    # Attendance / customer dashboard
    await db.attendance.create_index([("user_id", 1), ("date", 1)], unique=True)
    await db.attendance.create_index("date")
    await db.amc_contracts.create_index("project_id")
    await db.amc_quotes.create_index("created_at")
    await db.amc_offer_flags.create_index([("source_type", 1), ("source_id", 1)], unique=True)
    # Oct 2026 pages
    await db.brands.create_index("name")
    await db.trademarks.create_index("brand_id")
    await db.inventory_items.create_index("brand_id")
    await db.vendor_ratings.create_index("vendor_id")
    await db.purchase_requests.create_index([("status", 1), ("created_at", -1)])
    await db.purchase_orders.create_index("vendor_id")
    await db.hr_candidates.create_index([("opening_id", 1), ("stage", 1)])
    await db.hr_covers.create_index([("start_date", 1), ("end_date", 1)])
    await db.hr_exits.create_index([("status", 1), ("last_working_day", 1)])
    await db.hr_roster.create_index([("user_id", 1), ("date", 1)], unique=True)
    await db.loan_payments.create_index("loan_id")
    await db.calendar_events.create_index("date")
    await db.notifications.create_index([("kind", 1), ("source_type", 1), ("source_id", 1)])
    await _agents_router.ensure_indexes()
    await _payroll_router.ensure_indexes()
    await _helpdesk_router.ensure_indexes()
    try:
        await _hr_router.close_due_exits()
    except Exception as e:
        logger.warning(f"HR exit check skipped: {e}")
    try:   # direct sales saved before costs were copied in showed a 100% margin — fill the cost once
        from sales import backfill_missing_costs as _sales_costs
        _n = await _sales_costs(db)
        if _n:
            logger.info(f"Direct sales: filled the missing stock cost on {_n} sale(s)")
    except Exception as e:
        logger.warning(f"Direct-sale cost repair skipped: {e}")
    # The AMC joint venture was removed (Oct 2026): erase partner companies, logins and their AMC work, once
    _jv = await _remove_joint_venture(db, delete_file=_delete_stored_file)
    if _jv is not None:
        logger.info("Joint venture removed: %s", _jv)
    await db.customer_portal_links.create_index("token_hash")
    await db.customer_portal_links.create_index("project_id")
    await db.portal_attempts.create_index("at", expireAfterSeconds=24 * 3600)
    from website import ensure_indexes as _website_indexes  # noqa: E402
    await _website_indexes(db)
    from crm import ensure_indexes as _crm_indexes  # noqa: E402
    from material_quotes import ensure_indexes as _mq_indexes  # noqa: E402
    await _crm_indexes(db)
    await _mq_indexes(db)
    from odoo_sync import ensure_indexes as _odoo_indexes  # noqa: E402
    await _odoo_indexes(db)
    await db.offer_interests.create_index([("offer_id", 1), ("project_id", 1)], unique=True)
    # What3words was removed (Oct 2026): clear its cache and the saved (encrypted) API key
    await db.w3w_cache.drop()
    await db.integrations.delete_one({"key": "what3words"})
    await db.oauth_states.create_index("state", unique=True)
    await db.integrations.create_index("key", unique=True)
    await db.projects.create_index("site_photos_pending")
    await db.form_tabs.update_one({"slug": "site_docs", "name": "Site Docs"}, {"$set": {"name": "Site photos"}})
    if os.environ.get("DISABLE_DRIVE_SYNC_LOOP", "").lower() not in ("1", "true", "yes"):
        _drive_sync.start()
    # Create indexes
    await db.users.create_index("email", unique=True)
    await db.login_attempts.create_index("identifier")
    await db.projects.create_index("created_by")
    await db.projects.create_index("status")
    await db.audit_logs.create_index("timestamp")
    await db.audit_logs.create_index("entity_type")
    await db.inventory_items.create_index("sku_code", unique=True)
    await db.inventory_items.create_index("category")
    await db.inventory_categories.create_index("slug", unique=True)
    await db.terms_conditions.create_index([("language", 1), ("is_active", 1)])
    await db.deletion_requests.create_index("project_id")
    await db.deletion_requests.create_index("status")
    await db.approvals.create_index("status")
    await db.approvals.create_index("type")
    await db.form_tabs.create_index("slug", unique=True)
    await db.form_tabs.create_index("order")
    await db.daily_updates.create_index("project_id")
    await db.daily_updates.create_index([("source", 1), ("source_id", 1)])
    await db.daily_reports.create_index([("user_id", 1), ("date", 1)], unique=True)
    await db.daily_reports.create_index("date")
    try:   # one GST invoice per project (a double click used to make two); old duplicates keep the index from forming
        await db.project_invoices.create_index("project_id", unique=True)
    except Exception as e:
        logger.warning(f"Project invoices: some projects already have more than one invoice, so the one-per-project index "
                       f"wasn't added ({e}). New invoices are still made once per project.")
    await db.investors.create_index("email", unique=True)
    await db.investor_ledger.create_index([("investor_id", 1), ("date", -1)])
    await db.investor_logins.create_index([("investor_id", 1), ("at", -1)])
    await db.investor_login_attempts.create_index("at", expireAfterSeconds=24 * 3600)
    await db.site_diaries.create_index([("project_id", 1), ("date", 1)], unique=True)
    await db.site_diaries.create_index("date")
    await db.daily_updates.create_index("created_at")
    await db.payments.create_index("project_id")
    await db.material_usage_logs.create_index("project_id")
    await db.account_entries.create_index([("entry_type", 1), ("entry_date", -1)])
    await db.account_entries.create_index("entry_date")
    await db.readings.create_index("status")
    await db.readings.create_index("start_date")
    await db.customer_credits.create_index("status")
    await db.purchase_orders.create_index("status")
    await db.deliveries.create_index("status")
    await db.brand_returns.create_index("status")
    await db.audits.create_index("status")
    await db.approvals.create_index("requested_by")
    await db.approvals.create_index("timestamp")
    await db.role_permissions.create_index("role_name", unique=True)
    await db.vendors.create_index("name")
    await db.employee_scores.create_index("user_id")
    await db.employee_scores.create_index("period")
    
    await seed_admin_user()

    # Update existing company profiles with new logo
    await db.company_profiles.update_many(
        {"logo_url": {"$regex": "job_solar-estimator|32se8qpu_snspr|x3rj9e2a_slg"}},
        {"$set": {"logo_url": "https://customer-assets.emergentagent.com/job_8c20414a-b147-464e-9c68-aaa2fa40fdbf/artifacts/q52gayft_snspr.png"}}
    )
    
    # Seed default company profile
    company = await db.company_profiles.find_one({})
    if not company:
        await db.company_profiles.insert_one({
            "company_name": "Sensoper Controls & Renewables",
            "tagline": "Solar Solutions Provider",
            "logo_url": "https://customer-assets.emergentagent.com/job_8c20414a-b147-464e-9c68-aaa2fa40fdbf/artifacts/q52gayft_snspr.png",
            "primary_color": "#4ADE40",
            "secondary_color": "#2D9BF0",
            "address": "123 Solar Street, Erode\nTamil Nadu, India - 638001",
            "phone": "+91 98765 43210",
            "email": "info@sensoper.in",
            "website": "www.sensoper.in",
            "gst_number": "33XXXXX1234X1ZX",
            "pan_number": "XXXXX1234X",
            "bank_details": {
                "account_name": "Sensoper Controls & Renewables",
                "account_number": "1234567890123456",
                "ifsc_code": "SBIN0001234",
                "bank_name": "State Bank of India",
                "branch": "Erode Main Branch"
            },
            "is_active": True,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat()
        })
        logger.info("Default company profile created")
    
    # Seed default inventory categories
    default_categories = [
        {"name": "Solar Panels", "slug": "solar_panels", "description": "Photovoltaic solar panels"},
        {"name": "Inverters", "slug": "inverters", "description": "Solar inverters and micro-inverters"},
        {"name": "Batteries", "slug": "batteries", "description": "Battery storage systems"},
        {"name": "Mounting Structures", "slug": "mounting_structures", "description": "Panel mounting and racking"},
        {"name": "Cables & Accessories", "slug": "cables_accessories", "description": "Wiring, connectors, and accessories"},
        {"name": "Pumps", "slug": "pumps", "description": "Solar pumps and pump controllers"},
        {"name": "BOS", "slug": "bos", "description": "Balance of system — DCDB/ACDB, earthing, lightning arrestors, connectors"},
    ]
    for cat in default_categories:
        existing_cat = await db.inventory_categories.find_one({"slug": cat["slug"]})
        if not existing_cat:
            await db.inventory_categories.insert_one({**cat, "created_at": datetime.now(timezone.utc).isoformat()})
    logger.info("Inventory categories seeded")
    
    # Seed role permissions; once, move older matrices to the connected version (never wider than before)
    for role_name in ("admin", "manager", "staff"):
        existing_perm = await db.role_permissions.find_one({"role_name": role_name})
        now_iso = datetime.now(timezone.utc).isoformat()
        if not existing_perm:
            await db.role_permissions.insert_one({"role_name": role_name, "permissions": access_policy.default_permissions(role_name),
                                                  "policy_version": access_policy.POLICY_VERSION, "created_at": now_iso})
        elif (existing_perm.get("policy_version") or 1) < access_policy.POLICY_VERSION:
            migrated = access_policy.migrate_v2(role_name, existing_perm.get("permissions") or {})
            await db.role_permissions.update_one({"role_name": role_name}, {"$set": {
                "permissions": migrated, "policy_version": access_policy.POLICY_VERSION, "updated_at": now_iso,
                "previous_permissions": existing_perm.get("permissions") or {}}})
            logger.info("Permissions for %s moved to policy v%s", role_name, access_policy.POLICY_VERSION)
    _PERM_CACHE.clear()
    logger.info("Role permissions ready")

    # Once: give saved projects the shared money fields (margin_total was read by several screens but never written)
    if not await db.migrations.find_one({"_id": "ce_numbers_v1"}):
        from project_numbers import fill_missing
        n = 0
        async for p in db.projects.find({"cost_estimation": {"$exists": True}, "cost_estimation.margin_total": {"$exists": False}}, {"cost_estimation": 1}):
            ce = fill_missing(p.get("cost_estimation") or {})
            await db.projects.update_one({"_id": p["_id"]}, {"$set": {"cost_estimation.margin_total": ce["margin_total"],
                                                                      "cost_estimation.taxable_total": ce["taxable_total"],
                                                                      "cost_estimation.system_margin": ce["system_margin"]}})
            n += 1
        await db.migrations.update_one({"_id": "ce_numbers_v1"}, {"$set": {"at": datetime.now(timezone.utc).isoformat(), "projects": n}}, upsert=True)
        logger.info("Project money fields filled in for %s projects", n)

    # Seed system form tabs
    system_tabs = [
        {"name": "Customer", "slug": "customer", "system": True, "active": True, "icon": "User", "fields": [], "roles_visible": ["admin", "manager", "staff"]},
        {"name": "Location", "slug": "location", "system": True, "active": True, "icon": "MapPin", "fields": [], "roles_visible": ["admin", "manager", "staff"]},
        {"name": "Site & Electrical", "slug": "site_electrical", "system": True, "active": True, "icon": "Zap", "fields": [], "roles_visible": ["admin", "manager", "staff"]},
        {"name": "Materials", "slug": "materials", "system": True, "active": True, "icon": "Package", "fields": [], "roles_visible": ["admin", "manager", "staff"]},
        {"name": "Site photos", "slug": "site_docs", "system": True, "active": True, "icon": "FolderOpen", "fields": [], "roles_visible": ["admin", "manager", "staff"]},
    ]
    for st in system_tabs:
        existing_tab = await db.form_tabs.find_one({"slug": st["slug"]})
        if not existing_tab:
            await db.form_tabs.insert_one({**st, "order": 0, "created_at": datetime.now(timezone.utc).isoformat(), "updated_at": datetime.now(timezone.utc).isoformat()})
    # Normalize ordering: system tabs first (in defined order), custom tabs next, site_docs last
    system_order = ["customer", "location", "site_electrical", "materials"]
    all_tabs_list = await db.form_tabs.find().to_list(200)
    ordered = []
    for slug in system_order:
        tab = next((t for t in all_tabs_list if t.get("slug") == slug), None)
        if tab:
            ordered.append(tab)
    custom_tabs_sorted = sorted([t for t in all_tabs_list if not t.get("system")], key=lambda x: x.get("order", 999))
    ordered.extend(custom_tabs_sorted)
    site_docs = next((t for t in all_tabs_list if t.get("slug") == "site_docs"), None)
    if site_docs:
        ordered.append(site_docs)
    for idx, tab in enumerate(ordered):
        await db.form_tabs.update_one({"_id": tab["_id"]}, {"$set": {"order": idx + 1}})
    logger.info("System form tabs seeded")
    
    # Iter 52: retire blanket GST/margin + kit rounding → single cash-rounding rule (idempotent)
    await db.pricing_config.update_one({"key": "defaults"}, {"$unset": {"gst_pct": "", "default_margin_pct": "", "kit_rounding_step": "", "kit_rounding_mode": ""},
                                                             "$setOnInsert": {"rounding_step": 1, "rounding_mode": "nearest"}}, upsert=True)
    # Iter 54: T&C templates from before the category field → quotation (so project dropdowns keep showing them)
    _bf = await db.terms_conditions.update_many({"$or": [{"category": {"$exists": False}}, {"category": {"$in": [None, ""]}}]}, {"$set": {"category": "quotation"}})
    if _bf.modified_count:
        logger.info(f"Backfilled category=quotation on {_bf.modified_count} legacy T&C templates")
    # Init object storage
    try:
        init_storage()
        logger.info("Object storage initialized")
    except Exception as e:
        logger.warning(f"Object storage init failed (non-critical): {e}")
    try:
        _log_archive_router.start_scheduler()
        _odoo_router.start_scheduler()
    except Exception as e:
        logger.warning(f"Log archive scheduler not started: {e}")
    try:
        from ecommerce import migrate_ecommerce_v2  # noqa: E402
        _mig = await migrate_ecommerce_v2(db)
        if not _mig.get("already_migrated"):
            logger.info(f"Ecommerce v2 migration applied: {_mig}")
    except Exception as e:
        logger.warning(f"Ecommerce v2 migration failed (non-critical): {e}")

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()

# Include the router in the main app
# ================== ACCOUNTS (Cash on Hand, Meter Readings, Account Balance) ==================

class AccountEntryCreate(BaseModel):
    entry_type: str  # cash_on_hand | account_balance | operational_expense | marketing_expense | gst_input | gst_paid
    entry_date: str  # ISO date YYYY-MM-DD
    amount: float
    description: Optional[str] = ""
    # Marketing-expense-only attribution fields (Iter 39 Change 3)
    marketing_channel: Optional[str] = None       # google_ads|meta|referral|organic|hoardings|local_events|whatsapp|print|tv_radio|other
    campaign_name: Optional[str] = None
    target_district: Optional[str] = None
    paid_by: Optional[str] = None                 # expenses / partner payments: cash|bank|upi|card|cheque — cash ones move cash in hand

class AccountEntryUpdate(BaseModel):
    entry_type: Optional[str] = None
    entry_date: Optional[str] = None
    amount: Optional[float] = None
    description: Optional[str] = None
    marketing_channel: Optional[str] = None
    campaign_name: Optional[str] = None
    target_district: Optional[str] = None
    paid_by: Optional[str] = None

ACCOUNT_TYPES = {"cash_on_hand", "account_balance", "operational_expense", "marketing_expense", "gst_input", "gst_paid", "partner_payment"}

@api_router.get("/accounts")
async def list_accounts(request: Request, entry_type: Optional[str] = None, date_from: Optional[str] = None, date_to: Optional[str] = None):
    user = await get_current_user(request)
    if not role_ok(request, user, "admin","manager","staff"):
        raise HTTPException(status_code=403, detail="Forbidden")
    q = {}
    if entry_type:
        q["entry_type"] = entry_type
    if date_from or date_to:
        q["entry_date"] = {}
        if date_from: q["entry_date"]["$gte"] = date_from
        if date_to: q["entry_date"]["$lte"] = date_to
    cursor = db.account_entries.find(q).sort("entry_date", -1).limit(2000)
    docs = await cursor.to_list(2000)
    return [{
        "id": str(d["_id"]),
        "entry_type": d.get("entry_type"),
        "entry_date": d.get("entry_date"),
        "amount": d.get("amount", 0),
        "description": d.get("description", ""),
        "marketing_channel": d.get("marketing_channel"),
        "campaign_name": d.get("campaign_name"),
        "target_district": d.get("target_district"),
        "paid_by": d.get("paid_by"),
        "entered_by_id": d.get("entered_by_id"),
        "entered_by": d.get("entered_by", ""),
        "created_at": d.get("created_at")
    } for d in docs]

@api_router.post("/accounts")
async def create_account_entry(entry: AccountEntryCreate, request: Request):
    user = await get_current_user(request)
    if entry.entry_type not in ACCOUNT_TYPES:
        raise HTTPException(status_code=400, detail=f"entry_type must be one of {sorted(ACCOUNT_TYPES)}")
    doc = {
        "entry_type": entry.entry_type,
        "entry_date": entry.entry_date,
        "amount": float(entry.amount),
        "description": entry.description or "",
        "entered_by_id": user["id"],
        "entered_by": user.get("name", ""),
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    if entry.entry_type in CASH_OUT_TYPES:
        doc["paid_by"] = _paid_by(entry.paid_by, entry.entry_type)
    if entry.entry_type == "marketing_expense":
        doc["marketing_channel"] = entry.marketing_channel or "other"
        doc["campaign_name"] = entry.campaign_name or ""
        doc["target_district"] = entry.target_district or ""
    result = await db.account_entries.insert_one(doc)
    await create_audit_log(user["id"], user.get("name",""), "create", "account_entry", str(result.inserted_id), None, doc)
    return {"id": str(result.inserted_id), "message": "Account entry created"}

@api_router.put("/accounts/{entry_id}")
async def update_account_entry(entry_id: str, updates: AccountEntryUpdate, request: Request):
    user = await get_current_user(request)
    existing = await db.account_entries.find_one({"_id": ObjectId(entry_id)})
    if not existing:
        raise HTTPException(status_code=404, detail="Entry not found")
    if user["role"] == "staff" and existing.get("entered_by_id") != user["id"]:
        raise HTTPException(status_code=403, detail="Staff can only edit their own entries")
    update_data = {k: v for k, v in updates.dict(exclude_unset=True).items() if v is not None}
    if "entry_type" in update_data and update_data["entry_type"] not in ACCOUNT_TYPES:
        raise HTTPException(status_code=400, detail="Invalid entry_type")
    new_type = update_data.get("entry_type", existing.get("entry_type"))
    if "paid_by" in update_data or (new_type in CASH_OUT_TYPES and not existing.get("paid_by")):
        if new_type in CASH_OUT_TYPES:
            update_data["paid_by"] = _paid_by(update_data.get("paid_by") or existing.get("paid_by"), new_type)
        else:
            update_data.pop("paid_by", None)
    if update_data:
        update_data["updated_at"] = datetime.now(timezone.utc).isoformat()
        await db.account_entries.update_one({"_id": ObjectId(entry_id)}, {"$set": update_data})
    await create_audit_log(user["id"], user.get("name",""), "update", "account_entry", entry_id, None, update_data)
    return {"message": "Account entry updated"}

@api_router.delete("/accounts/{entry_id}")
async def delete_account_entry(entry_id: str, request: Request):
    user = await get_current_user(request)
    existing = await db.account_entries.find_one({"_id": ObjectId(entry_id)})
    if not existing:
        raise HTTPException(status_code=404, detail="Entry not found")
    if not role_ok(request, user, "admin","manager"):
        raise HTTPException(status_code=403, detail="Only admin/manager can delete account entries")
    await db.account_entries.delete_one({"_id": ObjectId(entry_id)})
    await create_audit_log(user["id"], user.get("name",""), "delete", "account_entry", entry_id, existing, None)
    return {"message": "Deleted"}

def _paid_by(value, entry_type):
    """How an expense was paid. Left out → cash for expenses, bank for partner payments (what people usually mean)."""
    v = (value or ("bank" if entry_type == "partner_payment" else "cash")).strip().lower()
    if v not in PAID_BY:
        raise HTTPException(status_code=400, detail="Paid by must be cash, bank, UPI, card or cheque")
    return v


@api_router.get("/accounts/cash-book")
async def accounts_cash_book(request: Request):
    """Cash in hand, worked out: the last cash count, then every cash expense and cash payment received since."""
    user = await get_current_user(request)
    if not role_ok(request, user, "admin", "manager", "staff"):
        raise HTTPException(status_code=403, detail="Forbidden")
    return await cash_book(db, with_lines=True)


@api_router.get("/accounts/summary")
async def accounts_summary(request: Request):
    """Latest snapshot per account type + month-to-date totals for expense types — used by Accounts page + CEO Dashboard."""
    await get_current_user(request)
    summary = {}
    for t in ACCOUNT_TYPES:
        latest = await db.account_entries.find_one({"entry_type": t}, sort=[("entry_date", -1), ("created_at", -1)])
        if latest:
            summary[t] = {
                "amount": latest.get("amount", 0),
                "entry_date": latest.get("entry_date"),
                "description": latest.get("description", ""),
                "entered_by": latest.get("entered_by", ""),
                "updated_at": latest.get("updated_at") or latest.get("created_at")
            }
        else:
            summary[t] = {"amount": 0, "entry_date": None, "description": "", "entered_by": "", "updated_at": None}
    summary["cash_on_hand"] = await cash_summary_card(db)   # last count − cash out + cash in since
    # Month-to-date totals for expense / gst types
    today = datetime.now(timezone.utc)
    month_start = today.strftime("%Y-%m-01")
    for t in ("operational_expense", "gst_input", "gst_paid"):
        cursor = db.account_entries.find({"entry_type": t, "entry_date": {"$gte": month_start}})
        total = 0.0
        async for d in cursor:
            total += float(d.get("amount", 0))
        summary[f"{t}_mtd"] = round(total, 2)
    summary["gst_net_mtd"] = round(summary.get("gst_paid_mtd", 0) - summary.get("gst_input_mtd", 0), 2)
    return summary


# ================== READINGS (Site reading-phase tracker) ==================

class ReadingCreate(BaseModel):
    site_name: str
    site_ref: Optional[str] = ""
    site_address: Optional[str] = ""
    device_id: Optional[str] = ""
    device_type: Optional[str] = ""
    device_serial: Optional[str] = ""
    customer_name: Optional[str] = ""
    customer_phone: Optional[str] = ""
    customer_account: Optional[str] = ""
    start_date: str  # YYYY-MM-DD
    days: int = 30
    status: str = "active"  # active | completed | overdue
    estimated_monthly_kwh: float = 0
    notes: Optional[str] = ""

class ReadingUpdate(BaseModel):
    site_name: Optional[str] = None
    site_ref: Optional[str] = None
    site_address: Optional[str] = None
    device_id: Optional[str] = None
    device_type: Optional[str] = None
    device_serial: Optional[str] = None
    customer_name: Optional[str] = None
    customer_phone: Optional[str] = None
    customer_account: Optional[str] = None
    start_date: Optional[str] = None
    days: Optional[int] = None
    status: Optional[str] = None
    estimated_monthly_kwh: Optional[float] = None
    notes: Optional[str] = None

class GenerationLogCreate(BaseModel):
    date: str  # YYYY-MM
    kwh: float

READING_STATUSES = {"active", "completed", "overdue"}

def _compute_end_date(start_date_str: str, days: int) -> str:
    try:
        d = datetime.strptime(start_date_str, "%Y-%m-%d")
    except (ValueError, TypeError):
        return ""
    return (d + timedelta(days=int(days or 0))).strftime("%Y-%m-%d")

def _serialise_reading(d: dict) -> dict:
    end_date = _compute_end_date(d.get("start_date", ""), d.get("days", 0))
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    raw_status = d.get("status", "active")
    # Auto-classify overdue (without persisting) when end date passed but still active
    derived_status = raw_status
    if raw_status == "active" and end_date and end_date < today:
        derived_status = "overdue"
    return {
        "id": str(d["_id"]),
        "site_name": d.get("site_name", ""),
        "site_ref": d.get("site_ref", ""),
        "site_address": d.get("site_address", ""),
        "device_id": d.get("device_id", ""),
        "device_type": d.get("device_type", ""),
        "device_serial": d.get("device_serial", ""),
        "customer_name": d.get("customer_name", ""),
        "customer_phone": d.get("customer_phone", ""),
        "customer_account": d.get("customer_account", ""),
        "start_date": d.get("start_date", ""),
        "days": d.get("days", 0),
        "end_date": end_date,
        "status": derived_status,
        "notes": d.get("notes", ""),
        "estimated_monthly_kwh": d.get("estimated_monthly_kwh", 0),
        "generation_logs": d.get("generation_logs", []),
        "total_actual_kwh": round(sum((l.get("kwh", 0) or 0) for l in d.get("generation_logs", [])), 1),
        "created_by": d.get("created_by", ""),
        "created_at": d.get("created_at"),
        "updated_at": d.get("updated_at")
    }

@api_router.get("/readings")
async def list_readings(request: Request, status: Optional[str] = None, date_from: Optional[str] = None, date_to: Optional[str] = None):
    user = await get_current_user(request)
    if not role_ok(request, user, "admin","manager","staff"):
        raise HTTPException(status_code=403, detail="Forbidden")
    q = {}
    if date_from or date_to:
        q["start_date"] = {}
        if date_from: q["start_date"]["$gte"] = date_from
        if date_to: q["start_date"]["$lte"] = date_to
    docs = await db.readings.find(q).sort("start_date", -1).to_list(2000)
    rows = [_serialise_reading(d) for d in docs]
    if status and status != "all":
        rows = [r for r in rows if r["status"] == status]
    return rows

@api_router.get("/readings/summary")
async def readings_summary(request: Request):
    await get_current_user(request)
    docs = await db.readings.find({}).to_list(5000)
    rows = [_serialise_reading(d) for d in docs]
    return {
        "total": len(rows),
        "active": sum(1 for r in rows if r["status"] == "active"),
        "completed": sum(1 for r in rows if r["status"] == "completed"),
        "overdue": sum(1 for r in rows if r["status"] == "overdue")
    }

@api_router.post("/readings")
async def create_reading(reading: ReadingCreate, request: Request):
    user = await get_current_user(request)
    if reading.status not in READING_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid status")
    doc = reading.dict()
    doc["created_by"] = user.get("name", "")
    doc["created_by_id"] = user["id"]
    doc["created_at"] = datetime.now(timezone.utc).isoformat()
    doc["updated_at"] = doc["created_at"]
    result = await db.readings.insert_one(doc)
    await create_audit_log(user["id"], user.get("name",""), "create", "reading", str(result.inserted_id), None, doc)
    fresh = await db.readings.find_one({"_id": result.inserted_id})
    return _serialise_reading(fresh)

@api_router.put("/readings/{reading_id}")
async def update_reading(reading_id: str, updates: ReadingUpdate, request: Request):
    user = await get_current_user(request)
    existing = await db.readings.find_one({"_id": ObjectId(reading_id)})
    if not existing:
        raise HTTPException(status_code=404, detail="Reading not found")
    update_data = {k: v for k, v in updates.dict(exclude_unset=True).items() if v is not None}
    if "status" in update_data and update_data["status"] not in READING_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid status")
    if update_data:
        update_data["updated_at"] = datetime.now(timezone.utc).isoformat()
        await db.readings.update_one({"_id": ObjectId(reading_id)}, {"$set": update_data})
    await create_audit_log(user["id"], user.get("name",""), "update", "reading", reading_id, None, update_data)
    fresh = await db.readings.find_one({"_id": ObjectId(reading_id)})
    return _serialise_reading(fresh)

@api_router.delete("/readings/{reading_id}")
async def delete_reading(reading_id: str, request: Request):
    user = await get_current_user(request)
    if not role_ok(request, user, "admin","manager"):
        raise HTTPException(status_code=403, detail="Only admin/manager can delete readings")
    existing = await db.readings.find_one({"_id": ObjectId(reading_id)})
    if not existing:
        raise HTTPException(status_code=404, detail="Reading not found")
    await db.readings.delete_one({"_id": ObjectId(reading_id)})
    await create_audit_log(user["id"], user.get("name",""), "delete", "reading", reading_id, existing, None)
    return {"message": "Deleted"}

@api_router.post("/readings/{reading_id}/generation")
async def log_generation(reading_id: str, payload: GenerationLogCreate, request: Request):
    user = await get_current_user(request)
    existing = await db.readings.find_one({"_id": ObjectId(reading_id)})
    if not existing:
        raise HTTPException(status_code=404, detail="Reading not found")
    entry = {"date": payload.date, "kwh": payload.kwh, "logged_by": user.get("name", ""), "created_at": datetime.now(timezone.utc).isoformat()}
    await db.readings.update_one({"_id": ObjectId(reading_id)}, {"$push": {"generation_logs": entry}})
    await create_audit_log(user["id"], user.get("name",""), "update", "reading_generation", reading_id, None, entry)
    fresh = await db.readings.find_one({"_id": ObjectId(reading_id)})
    return _serialise_reading(fresh)



# ============================================================
# ============ TNEB / SOLAR REPORT MODULE ====================
# ============================================================
# Pluggable bill-fetch provider. Set BILL_FETCH_PROVIDER + BILL_FETCH_API_KEY
# in backend/.env. Currently supports: setu, decentro, signzy (placeholders).
# When unset, returns success=False so frontend falls into manual entry mode.

import math
from io import BytesIO
from pypdf import PdfReader, PdfWriter
from fastapi.responses import StreamingResponse

class TnebFetchRequest(BaseModel):
    service_number: str
    phone: str

class TnebConsumerData(BaseModel):
    consumer_name: Optional[str] = None
    address: Optional[str] = None
    sanctioned_load_kw: Optional[float] = None
    avg_monthly_consumption: Optional[float] = None
    avg_monthly_bill: Optional[float] = None
    tariff_category: Optional[str] = None  # Domestic / Commercial / Industrial
    connection_type: Optional[str] = None  # Single Phase / Three Phase
    historical_12m: Optional[List[dict]] = None  # [{"month":"2025-01","units":350,"amount":2100}]

@api_router.post("/tneb/fetch")
async def tneb_fetch(payload: TnebFetchRequest, current_user: dict = Depends(get_current_user)):
    """Try a configured 3rd-party bill-fetch provider. Falls back to manual entry."""
    # Basic format validation
    svc = (payload.service_number or "").strip()
    phone = (payload.phone or "").strip()
    if not svc or len(svc) < 6:
        raise HTTPException(status_code=400, detail="Invalid TNEB service number format")
    if not phone.isdigit() or len(phone) != 10:
        raise HTTPException(status_code=400, detail="Phone must be a 10-digit Indian mobile number")

    provider = os.environ.get("BILL_FETCH_PROVIDER", "").lower().strip()
    api_key = os.environ.get("BILL_FETCH_API_KEY", "").strip()

    if not provider or not api_key:
        return {
            "success": False,
            "fallback": "manual",
            "message": "TNEB live fetch not configured. Please enter consumer details manually.",
            "data": None,
        }

    # Provider-specific call (stubs — wire real endpoints once user provides key)
    try:
        if provider == "setu":
            # Setu BBPS-style bill fetch (example contract — exact contract per Setu docs)
            r = http_requests.post(
                "https://uat.setu.co/api/bill-fetch/v1/fetch",
                headers={"x-api-key": api_key, "Content-Type": "application/json"},
                json={"biller_id": "TNEB", "service_number": svc, "phone": phone},
                timeout=20,
            )
            r.raise_for_status()
            payload_raw = r.json()
        elif provider == "decentro":
            r = http_requests.post(
                "https://in.decentro.tech/v2/billers/fetch",
                headers={"client_id": api_key.split(":")[0], "client_secret": api_key.split(":")[-1]},
                json={"biller": "TNEB", "consumer_id": svc, "mobile": phone},
                timeout=20,
            )
            r.raise_for_status()
            payload_raw = r.json()
        elif provider == "signzy":
            r = http_requests.post(
                "https://preproduction.signzy.tech/api/v2/patrons/utility/electricity",
                headers={"Authorization": api_key},
                json={"board": "TNEB", "consumerNumber": svc, "phone": phone},
                timeout=20,
            )
            r.raise_for_status()
            payload_raw = r.json()
        else:
            return {"success": False, "fallback": "manual",
                    "message": f"Unknown provider '{provider}'. Set BILL_FETCH_PROVIDER to setu|decentro|signzy.",
                    "data": None}

        # Normalize provider response → TnebConsumerData. Real shapes will need
        # tuning once a contract is locked; we map best-effort common keys.
        d = payload_raw.get("data") or payload_raw.get("result") or payload_raw
        normalized = {
            "consumer_name": d.get("customerName") or d.get("consumer_name") or d.get("name"),
            "address": d.get("address") or d.get("billingAddress"),
            "sanctioned_load_kw": float(d.get("sanctionedLoad") or d.get("sanctioned_load") or 0) or None,
            "avg_monthly_consumption": float(d.get("avgUnits") or d.get("units") or 0) or None,
            "avg_monthly_bill": float(d.get("amount") or d.get("billAmount") or 0) or None,
            "tariff_category": d.get("tariff") or d.get("tariffCategory"),
            "connection_type": d.get("phase") or d.get("connectionType"),
            "historical_12m": d.get("history") or None,
        }
        return {"success": True, "fallback": None,
                "message": f"Fetched from {provider}.",
                "data": normalized, "provider": provider}
    except http_requests.RequestException as e:
        logger.warning(f"TNEB provider {provider} error: {e}")
        return {"success": False, "fallback": "manual",
                "message": f"Provider error: {str(e)[:120]}. Please enter details manually.",
                "data": None}


@api_router.get("/solar/irradiation")
async def solar_irradiation(lat: float, lng: float, current_user: dict = Depends(get_current_user)):
    """Fetch annual avg daily solar irradiation (kWh/m²/day) from NASA POWER. Free, no key."""
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise HTTPException(status_code=400, detail="Invalid coordinates")
    try:
        r = http_requests.get(
            "https://power.larc.nasa.gov/api/temporal/climatology/point",
            params={
                "parameters": "ALLSKY_SFC_SW_DWN",
                "community": "RE",
                "longitude": lng,
                "latitude": lat,
                "format": "JSON",
            },
            timeout=20,
        )
        r.raise_for_status()
        data = r.json()
        monthly = data.get("properties", {}).get("parameter", {}).get("ALLSKY_SFC_SW_DWN", {}) or {}
        # Annual is keyed as "ANN" in NASA POWER climatology
        annual = monthly.get("ANN")
        if annual is None or annual < 0:
            # Fallback to India avg
            annual = 5.0
        # Strip ANN from monthly for cleaner response
        months = {k: v for k, v in monthly.items() if k != "ANN" and isinstance(v, (int, float)) and v >= 0}
        return {
            "annual_avg_kwh_m2_day": round(float(annual), 3),
            "monthly_kwh_m2_day": months,
            "source": "NASA POWER",
            "lat": lat,
            "lng": lng,
        }
    except http_requests.RequestException as e:
        logger.warning(f"NASA POWER fetch failed: {e}. Using India avg fallback.")
        return {
            "annual_avg_kwh_m2_day": 5.0,
            "monthly_kwh_m2_day": {},
            "source": "fallback (India avg)",
            "lat": lat,
            "lng": lng,
            "warning": "NASA POWER unreachable; used 5.0 kWh/m²/day fallback.",
        }


class SolarSizingRequest(BaseModel):
    monthly_consumption_units: float
    sanctioned_load_kw: Optional[float] = None
    tariff_category: str = "Domestic"  # Domestic / Commercial / Industrial
    connection_type: str = "Single Phase"
    avg_monthly_bill: Optional[float] = None
    irradiation_kwh_m2_day: float = 5.0  # India avg fallback
    system_type: Literal["on-grid", "off-grid", "hybrid", "solar-pump"] = "on-grid"
    panel_wattage_w: int = 550
    cost_per_kwp: float = 55000  # ₹/kWp installed (2026 India avg residential on-grid)
    battery_autonomy_days: float = 1.0
    battery_voltage: int = 48
    state: Optional[str] = "Tamil Nadu"

@api_router.post("/solar/sizing")
async def solar_sizing(req: SolarSizingRequest, current_user: dict = Depends(get_current_user)):
    """Pure calculator: produces full solar system sizing + 25-year financial projection."""
    PR = 0.75  # Performance ratio (typical India)
    DEGRADATION_PCT = 0.7  # per year
    TARIFF_ESCALATION_PCT = 2.5  # per year
    GRID_EF_KG_PER_KWH = 0.82  # India grid CO2 emission factor

    monthly_units = max(req.monthly_consumption_units, 1)
    irradiation = max(req.irradiation_kwh_m2_day, 0.1)

    # Tariff (₹/unit) — infer if bill provided else use category default
    if req.avg_monthly_bill and req.avg_monthly_bill > 0:
        tariff_per_unit = req.avg_monthly_bill / monthly_units
    else:
        tariff_per_unit = {"Domestic": 6.5, "Commercial": 9.0, "Industrial": 8.0}.get(req.tariff_category, 7.0)

    # System sizing
    daily_units_needed = monthly_units / 30.0
    kwp_needed = daily_units_needed / (irradiation * PR)
    # Round up to nearest 0.5 kWp; cap at sanctioned load if provided
    kwp_recommended = math.ceil(kwp_needed * 2) / 2
    if req.sanctioned_load_kw and kwp_recommended > req.sanctioned_load_kw:
        kwp_recommended = req.sanctioned_load_kw

    num_panels = math.ceil((kwp_recommended * 1000) / req.panel_wattage_w)
    inverter_capacity_kw = round(kwp_recommended * 1.1, 2)

    # Battery (off-grid/hybrid only)
    battery_ah = 0
    if req.system_type in ("off-grid", "hybrid"):
        daily_wh = daily_units_needed * 1000
        usable_wh = daily_wh * req.battery_autonomy_days / 0.85  # 85% round-trip efficiency
        battery_ah = math.ceil(usable_wh / req.battery_voltage)

    # Monthly generation & savings
    monthly_generation = kwp_recommended * irradiation * 30 * PR
    monthly_savings = monthly_generation * tariff_per_unit
    annual_savings = monthly_savings * 12

    # Cost & subsidy (PM Surya Ghar — residential domestic on-grid only, India 2026)
    total_cost = round(kwp_recommended * req.cost_per_kwp)
    subsidy = 0
    if req.tariff_category == "Domestic" and req.system_type == "on-grid":
        if kwp_recommended <= 1:
            subsidy = 30000
        elif kwp_recommended <= 2:
            subsidy = 60000
        else:
            subsidy = 78000  # cap for ≥3 kW
    net_cost = max(total_cost - subsidy, 0)

    # Payback (simple)
    payback_years = round(net_cost / annual_savings, 2) if annual_savings > 0 else None

    # 25-year savings projection (with tariff escalation + panel degradation)
    yearly_breakdown = []
    cumulative = 0
    for year in range(1, 26):
        degraded_gen = monthly_generation * 12 * ((1 - DEGRADATION_PCT / 100) ** (year - 1))
        escalated_tariff = tariff_per_unit * ((1 + TARIFF_ESCALATION_PCT / 100) ** (year - 1))
        year_savings = degraded_gen * escalated_tariff
        cumulative += year_savings
        yearly_breakdown.append({
            "year": year,
            "generation_units": round(degraded_gen, 1),
            "tariff": round(escalated_tariff, 2),
            "savings": round(year_savings, 2),
            "cumulative": round(cumulative, 2),
        })
    total_25yr_savings = round(cumulative)
    roi_pct = round(((total_25yr_savings - net_cost) / net_cost) * 100, 1) if net_cost > 0 else None

    # Technical KPIs
    annual_generation = monthly_generation * 12
    cuf_pct = round((annual_generation / (kwp_recommended * 8760)) * 100, 2) if kwp_recommended > 0 else 0
    co2_offset_kg = round(annual_generation * GRID_EF_KG_PER_KWH)

    return {
        "sizing": {
            "kwp_recommended": round(kwp_recommended, 2),
            "num_panels": num_panels,
            "panel_wattage_w": req.panel_wattage_w,
            "inverter_capacity_kw": inverter_capacity_kw,
            "battery_ah": battery_ah,
            "battery_voltage": req.battery_voltage if battery_ah else 0,
        },
        "financials": {
            "tariff_per_unit": round(tariff_per_unit, 2),
            "total_cost": total_cost,
            "subsidy": subsidy,
            "net_cost": net_cost,
            "monthly_generation_units": round(monthly_generation, 1),
            "monthly_savings": round(monthly_savings, 2),
            "annual_savings": round(annual_savings, 2),
            "payback_years": payback_years,
            "roi_pct": roi_pct,
            "total_25yr_savings": total_25yr_savings,
            "yearly_breakdown": yearly_breakdown,
        },
        "technical": {
            "performance_ratio": PR,
            "cuf_pct": cuf_pct,
            "annual_generation_units": round(annual_generation),
            "co2_offset_kg_per_year": co2_offset_kg,
            "irradiation_kwh_m2_day": round(irradiation, 3),
            "degradation_pct_per_year": DEGRADATION_PCT,
        },
        "assumptions": {
            "tariff_escalation_pct": TARIFF_ESCALATION_PCT,
            "grid_emission_factor_kg_per_kwh": GRID_EF_KG_PER_KWH,
            "cost_per_kwp_inr": req.cost_per_kwp,
            "subsidy_scheme": "PM Surya Ghar (residential domestic on-grid only)",
        },
    }


@api_router.post("/solar/merge-pdf")
async def solar_merge_pdf(
    generated_pdf: UploadFile = File(...),
    uploaded_pdf: UploadFile = File(...),
    position: Literal["prepend", "append"] = Form("prepend"),
    current_user: dict = Depends(get_current_user),
):
    """Merge frontend-generated report PDF with user-uploaded PDF. Returns merged PDF stream."""
    try:
        gen_bytes = await generated_pdf.read()
        up_bytes = await uploaded_pdf.read()
        if not gen_bytes or not up_bytes:
            raise HTTPException(status_code=400, detail="Both PDF files are required and must be non-empty")

        # Size sanity check (50MB max each)
        if len(gen_bytes) > 50 * 1024 * 1024 or len(up_bytes) > 50 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="PDF file too large (max 50MB each)")

        writer = PdfWriter()
        gen_reader = PdfReader(BytesIO(gen_bytes))
        up_reader = PdfReader(BytesIO(up_bytes))
        first, second = (gen_reader, up_reader) if position == "prepend" else (up_reader, gen_reader)
        for pg in first.pages:
            writer.add_page(pg)
        for pg in second.pages:
            writer.add_page(pg)

        out = BytesIO()
        writer.write(out)
        out.seek(0)

        filename = (uploaded_pdf.filename or "report").rsplit(".", 1)[0] + "_merged.pdf"
        return StreamingResponse(
            out,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"PDF merge failed: {e}")
        raise HTTPException(status_code=500, detail=f"PDF merge failed: {str(e)[:200]}")


# Include the router in the main app
# ═══════════ ACCOUNT SECURITY — 2FA + CREDENTIALS (Iter 53) ═══════════
from security import create_router as _create_security_router, start_preauth as _start_preauth  # noqa: E402
api_router.include_router(_create_security_router(db=db, get_current_user=get_current_user, require_role=require_role, create_audit_log=create_audit_log,
                                                  verify_password=verify_password, hash_password=hash_password, issue_session=_issue_session))

# ═══════════ UNIFIED APPROVALS INBOX (Iter 53) ═══════════
from approvals_inbox import create_router as _create_inbox_router  # noqa: E402

_partner_delete_endpoint = next(r.endpoint for r in _partners_router.routes if r.path == "/partners/{partner_id}" and "DELETE" in r.methods)


async def _approve_generic(item_id: str, request: Request):
    return (await approve_request(item_id, request)).get("execution_result")


async def _reject_generic(item_id: str, request: Request):
    return (await reject_request(item_id, request)).get("message")


async def _approve_project_submission(item_id: str, request: Request):
    return (await approve_project(item_id, request)).get("message")


async def _reject_project_submission(item_id: str, request: Request):
    return (await reject_project(item_id, request)).get("message")


async def _approve_deletion_request(item_id: str, request: Request):
    return (await approve_deletion(item_id, request)).get("message")


async def _reject_deletion_request(item_id: str, request: Request):
    return (await reject_deletion(item_id, request)).get("message")


async def _approve_inbound(item_id: str, request: Request):
    return (await approve_inbound_action_request(item_id, request)).get("message")


async def _reject_inbound(item_id: str, request: Request):
    return (await reject_inbound_action_request(item_id, request)).get("message")


async def _approve_po(item_id: str, request: Request):
    return (await approve_po(item_id, request)).get("message")


async def _reject_po(item_id: str, request: Request):
    return (await reject_po(item_id, request)).get("message")


async def _approve_action_request(item_id: str, request: Request):
    return (await approve_action_request(item_id, request)).get("message")


async def _reject_action_request(item_id: str, request: Request):
    return (await reject_action_request(item_id, request)).get("message")


api_router.include_router(_create_inbox_router(db=db, get_current_user=get_current_user, require_role=require_role, handlers={
    "approve_approval": _approve_generic, "reject_approval": _reject_generic,
    "approve_project_submission": _approve_project_submission, "reject_project_submission": _reject_project_submission,
    "approve_deletion_request": _approve_deletion_request, "reject_deletion_request": _reject_deletion_request,
    "approve_inbound_action": _approve_inbound, "reject_inbound_action": _reject_inbound,
    "approve_purchase_order": _approve_po, "reject_purchase_order": _reject_po,
    "approve_action_request": _approve_action_request, "reject_action_request": _reject_action_request,
}))

app.include_router(api_router)


# Auth cookies get the Secure flag whenever the request came in over HTTPS (directly, or via nginx's
# X-Forwarded-Proto), so they are never sent over plain HTTP. COOKIE_SECURE=true forces it, =false disables it.
_COOKIE_SECURE_MODE = os.environ.get("COOKIE_SECURE", "auto").strip().lower()


def _request_is_https(scope) -> bool:
    if scope.get("scheme") == "https":
        return True
    for k, v in scope.get("headers") or []:
        if k == b"x-forwarded-proto":
            return v.decode("latin-1").split(",")[0].strip().lower() == "https"
    return False


class SecureCookieMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or _COOKIE_SECURE_MODE in ("false", "0", "no") or (
                _COOKIE_SECURE_MODE == "auto" and not _request_is_https(scope)):
            return await self.app(scope, receive, send)

        async def send_secure(message):
            if message["type"] == "http.response.start":
                message["headers"] = [
                    (k, v + b"; Secure") if k.lower() == b"set-cookie" and b"secure" not in v.lower() else (k, v)
                    for k, v in message.get("headers", [])
                ]
            await send(message)

        return await self.app(scope, receive, send_secure)


app.add_middleware(SecureCookieMiddleware)


class _NonFinite(ValueError):
    pass


def _no_constant(name):
    raise _NonFinite(name)


def _finite_float(text):
    v = float(text)
    if not math.isfinite(v):
        raise _NonFinite(text)
    return v


class RejectNonFiniteJSONMiddleware:
    """NaN, Infinity and numbers like 1e400 aren't valid JSON, but Python's parser turns them into nan / inf. They then
    slipped past every "> 0" check, were stored in money fields, and any answer that echoed them failed to encode
    (a 500). JSON bodies carrying them are refused with a 400 before any route sees them."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") not in ("POST", "PUT", "PATCH", "DELETE"):
            return await self.app(scope, receive, send)
        ctype = dict(scope.get("headers") or []).get(b"content-type", b"")
        if b"json" not in ctype.lower():
            return await self.app(scope, receive, send)
        chunks, more, last = [], True, None
        while more:
            last = await receive()
            if last.get("type") != "http.request":
                break
            chunks.append(last.get("body", b""))
            more = last.get("more_body", False)
        body = b"".join(chunks)
        if re.search(rb"NaN|Infinity|[0-9][eE]\+?[0-9]{3}", body):
            try:
                json.loads(body, parse_constant=_no_constant, parse_float=_finite_float)
            except _NonFinite:
                resp = JSONResponse(status_code=400, content={"detail": "Numbers must be plain finite values — NaN, Infinity and out-of-range numbers aren't accepted."})
                return await resp(scope, receive, send)
            except ValueError:
                pass   # malformed JSON: the route answers that itself
        replayed = False

        async def replay():
            nonlocal replayed
            if not replayed:
                replayed = True
                if last is not None and last.get("type") != "http.request":
                    return last
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        return await self.app(scope, replay, send)


app.add_middleware(RejectNonFiniteJSONMiddleware)

# Live refresh — every successful change bumps its area's counter; screens poll /api/sync/version (see live_sync.py)
from live_sync import LiveSyncMiddleware  # noqa: E402
app.add_middleware(LiveSyncMiddleware, db_getter=lambda: db)
app.add_middleware(_agents.AgentActivityMiddleware, db_getter=lambda: db)

def cors_origins(raw: Optional[str]) -> List[str]:
    """The browser origins allowed to call the API with the sign-in cookie. The ERP and the website reach the API on
    their own address through nginx (same-origin) and AI connectors call it from servers, so none are needed by
    default. Unset or "*" used to echo back ANY origin with credentials — any website a signed-in user visited could
    act as them. Now that means none; list specific https origins to allow them."""
    origins = [o.strip().rstrip("/") for o in (raw or "").split(",") if o.strip()]
    return [o for o in origins if o != "*"]


_cors_origins = cors_origins(os.environ.get("CORS_ORIGINS"))
if "*" in (os.environ.get("CORS_ORIGINS") or ""):
    logger.warning("CORS_ORIGINS '*' is ignored: any-origin access with the sign-in cookie isn't allowed. List the exact origins.")
if not _cors_origins:
    logger.info("CORS: no cross-origin browser access (same-origin only). To allow another site, set "
                "CORS_ORIGINS=https://site.example.in (comma-separated, exact origins) in backend/.env.")
app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    allow_origins=_cors_origins,
)
