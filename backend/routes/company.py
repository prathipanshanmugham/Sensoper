"""Company profiles, their logo."""

import base64
import re
from datetime import datetime, timezone
from typing import Optional

from bson import ObjectId
from fastapi import APIRouter, File, HTTPException, Request, UploadFile

from companies import company_of, logo_picture
from core import create_audit_log, db, get_current_user, require_role
from gst_state import clean_gstin, pan_problem
from guard import oid
from models import CompanyProfileCreate, CompanyProfileUpdate

router = APIRouter()

# What a profile holds, and what anyone may see of it (the rest — bank account, PAN — is for people who are signed in).
FIELDS = ("company_name", "tagline", "logo_url", "primary_color", "secondary_color", "address", "phone", "email", "website", "gst_number", "pan_number", "state", "location_id", "bank_details",
          "authorized_signatory", "designation", "founded_year", "certifications", "warranty_headline", "financing_options", "sales_contact_phone")
OPEN = ("company_name", "tagline", "logo_url", "primary_color", "secondary_color", "address", "phone", "email", "website", "state")
EMPTY = {"primary_color": "#4ADE40", "secondary_color": "#2D9BF0", "certifications": [], "financing_options": []}
NOT_SET_UP = {"company_name": "Sensoper Controls & Renewables", "tagline": "Solar Solutions Provider", "address": "Tamil Nadu, India", "phone": "", "email": "info@sensoper.in", "website": "www.sensoper.in", "state": "Tamil Nadu"}


def _view(p, fields=FIELDS):
    return {"id": str(p["_id"]) if p.get("_id") else None, **{k: p.get(k) if p.get(k) is not None else EMPTY.get(k) for k in fields}}


def _tax_ids(gstin, pan):
    """Both, checked: they are printed on every invoice."""
    try:
        g = clean_gstin(gstin)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    p = "".join(str(pan or "").split()).upper()
    why = pan_problem(p, g)
    if why:
        raise HTTPException(status_code=400, detail=why)
    return g, p


def _bank(d):
    """The bank details printed for customers to pay into, checked; None when nothing is filled in."""
    d = {k: str(v or "").strip() for k, v in (d or {}).items()}
    if not any(d.values()):
        return None
    d["account_number"], d["ifsc_code"] = re.sub(r"[\s-]", "", d.get("account_number") or ""), re.sub(r"\s", "", d.get("ifsc_code") or "").upper()
    if d["account_number"] and not re.fullmatch(r"\d{6,20}", d["account_number"]):
        raise HTTPException(status_code=400, detail="The account number should be digits only, as on the cheque book")
    if d["ifsc_code"] and not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", d["ifsc_code"]):
        raise HTTPException(status_code=400, detail=f"“{d['ifsc_code']}” isn't an IFSC code. It has 11 characters, like SBIN0001234")
    if d.get("upi_id") and not re.fullmatch(r"[\w.\-]+@[\w.\-]+", d["upi_id"]):
        raise HTTPException(status_code=400, detail=f"“{d['upi_id']}” isn't a UPI ID. It looks like name@bank")
    return d


@router.get("/company")
async def get_company_profiles(request: Request):
    """Every company profile. `is_active` marks the one the papers go out under."""
    await get_current_user(request)
    rows, now = await db.company_profiles.find().sort("created_at", 1).to_list(100), await company_of(db)
    return [{**_view(p), "is_active": p["_id"] == now["_id"], "created_at": p.get("created_at")} for p in rows]


@router.get("/company/active")
async def get_active_company(request: Request, location_id: Optional[str] = None):
    """The company our papers go out under (a branch's own when it has one). Someone who isn't signed in sees only what is on the letterhead: this used to hand out
    the bank account and the PAN to anybody who opened the address."""
    p = await company_of(db, location_id) or NOT_SET_UP
    try:
        await get_current_user(request)
    except HTTPException:
        return _view(p, OPEN)
    return _view(p)


@router.post("/company")
async def create_company_profile(profile: CompanyProfileCreate, request: Request):
    """A new company profile. The first one is used on the papers straight away."""
    user = await require_role("admin")(request)
    doc = profile.model_dump()
    doc["gst_number"], doc["pan_number"] = _tax_ids(profile.gst_number, profile.pan_number)
    doc["bank_details"] = _bank(doc.get("bank_details"))
    now = datetime.now(timezone.utc).isoformat()
    doc = {**{k: doc.get(k) for k in FIELDS}, "is_active": not await db.company_profiles.count_documents({}), "created_at": now, "updated_at": now}
    result = await db.company_profiles.insert_one(doc)
    await create_audit_log(user["id"], user["name"], "create", "company_profile", str(result.inserted_id), None, {"company_name": profile.company_name})
    return {"id": str(result.inserted_id), "message": "Company profile created successfully"}


@router.put("/company/{profile_id}")
async def update_company_profile(profile_id: str, updates: CompanyProfileUpdate, request: Request):
    """Change a profile; what isn't sent stays. Tax numbers and bank details are checked when they change."""
    user = await require_role("admin")(request)
    pid = oid(profile_id, "Company profile")
    p = await db.company_profiles.find_one({"_id": pid})
    if not p:
        raise HTTPException(status_code=404, detail="Company profile not found")
    upd = {k: v for k, v in updates.model_dump(exclude_unset=True).items() if v is not None}
    g, pan = upd.get("gst_number", p.get("gst_number")), upd.get("pan_number", p.get("pan_number"))
    if (g or "") != (p.get("gst_number") or "") or (pan or "") != (p.get("pan_number") or ""):
        g, pan = _tax_ids(g, pan)
        upd.update({k: v for k, v in (("gst_number", g), ("pan_number", pan)) if k in upd})
    if "bank_details" in upd and upd["bank_details"] != p.get("bank_details"):
        upd["bank_details"] = _bank(upd["bank_details"])
    if upd.pop("is_active", None):
        upd["is_active"] = True          # choosing one takes the papers off the others; a company can't simply be switched off, something has to be printed
        await db.company_profiles.update_many({"_id": {"$ne": pid}}, {"$set": {"is_active": False}})
    if not upd:
        raise HTTPException(status_code=400, detail="Nothing to change")
    await db.company_profiles.update_one({"_id": pid}, {"$set": {**upd, "updated_at": datetime.now(timezone.utc).isoformat()}})
    await create_audit_log(user["id"], user["name"], "update", "company_profile", profile_id, {k: p.get(k) for k in upd if k != "logo_url"}, {k: v for k, v in upd.items() if k != "logo_url"})
    return {"message": "Company profile updated successfully"}


@router.delete("/company/{profile_id}")
async def delete_company_profile(profile_id: str, request: Request):
    user = await require_role("admin")(request)
    p, now = await db.company_profiles.find_one({"_id": oid(profile_id, "Company profile")}), await company_of(db)
    if not p:
        raise HTTPException(status_code=404, detail="Company profile not found")
    if p["_id"] == now["_id"]:
        raise HTTPException(status_code=400, detail="The papers go out under this company. Choose another one first.")
    await db.company_profiles.delete_one({"_id": p["_id"]})
    await db.amc_settings.update_one({"key": "defaults", "brand_company_id": profile_id}, {"$set": {"brand_company_id": None}})   # AMC documents fall back to the main company
    await create_audit_log(user["id"], user["name"], "delete", "company_profile", profile_id, {k: p.get(k) for k in FIELDS if k != "logo_url"})
    return {"message": "Company profile deleted successfully"}


@router.post("/company/upload-logo")
async def upload_company_logo(request: Request, file: UploadFile = File(...)):
    """Upload a logo image and return a base64 data URL"""
    await require_role("admin")(request)
    if file.content_type not in ("image/png", "image/jpeg", "image/webp"):          # what the PDFs can print
        raise HTTPException(status_code=400, detail="The logo must be a PNG or JPG picture")
    contents = await file.read()
    if len(contents) > 2 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="The logo must be smaller than 2 MB")
    b64 = base64.b64encode(contents).decode("utf-8")
    data_url = f"data:{file.content_type};base64,{b64}"
    
    return {"logo_url": data_url}


@router.get("/company/logo-base64")
async def get_logo_base64(company_id: Optional[str] = None):
    """The logo for a PDF: of the company the paper goes out under, else of the main one."""
    company = await db.company_profiles.find_one({"_id": ObjectId(company_id)}) if company_id and ObjectId.is_valid(company_id) else None
    return {"logo_base64": await logo_picture(company or await company_of(db))}
