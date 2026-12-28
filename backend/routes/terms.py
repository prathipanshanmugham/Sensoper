"""Terms & conditions templates."""

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request

from core import create_audit_log, db, get_current_user, require_role
from models import TermsConditionsCreate, TermsConditionsUpdate

router = APIRouter()

KINDS = ("quotation", "invoice", "amc", "material")


def _kind(category: str) -> Any:
    """Templates from before the kinds existed are quotation terms."""
    return {"$in": ["quotation", None, ""]} if category == "quotation" else category


async def in_use(category: str = "quotation", language: str = "en") -> Optional[Dict[str, Any]]:
    return await db.terms_conditions.find_one({"is_active": True, "language": language, "category": _kind(category)})


async def _next_version(category: str, language: str) -> int:
    latest = await db.terms_conditions.find_one({"language": language, "category": _kind(category)}, sort=[("version", -1)])
    return int((latest or {}).get("version") or 0) + 1


async def _printed_on(terms_id: str) -> int:
    """Quotations already given to customers (or invoices) that carry these terms."""
    return await db.projects.count_documents({"$or": [{"terms_id": terms_id}, {"invoice_terms_id": terms_id}], "status": {"$in": ["submitted", "approved", "completed"]}, "deleted_at": {"$exists": False}})


def _check(title: Optional[str], content: Optional[str], category: Optional[str]) -> None:
    if title is not None and not title.strip():
        raise HTTPException(status_code=400, detail="Give the terms a name")
    if content is not None and not content.strip():
        raise HTTPException(status_code=400, detail="Write the terms")
    if category is not None and category not in KINDS:
        raise HTTPException(status_code=400, detail="Choose what the terms are for")


# ================== TERMS & CONDITIONS ==================

@router.get("/terms")
async def get_all_terms(request: Request, category: Optional[str] = None):
    await get_current_user(request)
    
    query: Dict[str, Any] = {}
    if category:
        # Iter 54: templates created before the category field existed are quotation templates
        query = {"category": _kind(category)}
    terms = await db.terms_conditions.find(query).sort("version", -1).to_list(100)
    return [
        {
            "id": str(t["_id"]),
            "title": t["title"],
            "content": t["content"],
            "version": t["version"],
            "is_active": t.get("is_active", False),
            "language": t.get("language", "en"),
            "category": t.get("category") or "quotation",
            "created_by": t.get("created_by"),
            "created_by_name": t.get("created_by_name"),
            "created_at": t["created_at"],
            "updated_at": t.get("updated_at")
        }
        for t in terms
    ]


@router.get("/terms/active")
async def get_active_terms(language: str = "en", category: str = "quotation"):
    """Get the active terms & conditions for PDF generation"""
    terms = await in_use(category, language)
    if not terms:
        # a quotation always goes out with terms, so until somebody writes them these are printed. They speak of a quotation ("valid for 30 days",
        # "50% advance"), so they never stand on an invoice, which is printed without terms until its own are written
        return {
            "id": None,
            "title": "Standard Terms & Conditions",
            "content": "" if category != "quotation" else """<ol>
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


@router.get("/terms/{terms_id}")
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


@router.post("/terms")
async def create_terms(terms_data: TermsConditionsCreate, request: Request):
    current_user = await require_role("admin", "manager")(request)
    
    _check(terms_data.title, terms_data.content, terms_data.category)
    next_version = await _next_version(terms_data.category, terms_data.language)
    first = await in_use(terms_data.category, terms_data.language) is None          # the first of its kind is the one to use

    terms_doc = {
        "title": terms_data.title,
        "content": terms_data.content,
        "version": next_version,
        "is_active": first,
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


@router.put("/terms/{terms_id}")
async def update_terms(terms_id: str, updates: TermsConditionsUpdate, request: Request):
    current_user = await require_role("admin", "manager")(request)
    terms = await db.terms_conditions.find_one({"_id": ObjectId(terms_id)})
    if not terms:
        raise HTTPException(status_code=404, detail="Terms not found")
    _check(updates.title, updates.content, updates.category)
    now = datetime.now(timezone.utc).isoformat()
    new: Dict[str, Any] = {k: v for k, v in {"title": updates.title, "content": updates.content, "language": updates.language, "category": updates.category}.items() if v is not None}
    language, category = new.get("language") or terms.get("language") or "en", new.get("category") or terms.get("category") or "quotation"
    printed = await _printed_on(terms_id) if new.get("content", terms["content"]) != terms["content"] else 0
    if printed:          # what those customers were given stays as it was; the new wording is the next version
        doc = {**{k: v for k, v in terms.items() if k != "_id"}, **new, "version": await _next_version(category, language), "is_active": bool(terms.get("is_active")),
               "created_by": current_user["id"], "created_by_name": current_user["name"], "created_at": now, "updated_at": now}
        res = await db.terms_conditions.insert_one(doc)
        await db.terms_conditions.update_one({"_id": terms["_id"]}, {"$set": {"is_active": False}})
        await create_audit_log(current_user["id"], current_user["name"], "create", "terms_conditions", str(res.inserted_id), None, {"title": doc["title"], "version": doc["version"], "instead_of": terms.get("version")})
        return {"id": str(res.inserted_id), "version": doc["version"], "message": f"Saved as version {doc['version']}: {printed} quotation{'s' if printed != 1 else ''} keep the wording they were given"}
    if updates.is_active is not None:
        new["is_active"] = updates.is_active
    if new.get("is_active") or (terms.get("is_active") and (language, category) != (terms.get("language") or "en", terms.get("category") or "quotation")):
        await db.terms_conditions.update_many({"language": language, "category": _kind(category), "_id": {"$ne": terms["_id"]}}, {"$set": {"is_active": False}})          # one in use of each kind
    await db.terms_conditions.update_one({"_id": terms["_id"]}, {"$set": {**new, "updated_at": now}})
    await create_audit_log(current_user["id"], current_user["name"], "update", "terms_conditions", terms_id, {k: terms.get(k) for k in new}, new)
    return {"id": terms_id, "version": terms.get("version"), "message": "Terms saved"}

@router.delete("/terms/{terms_id}")
async def delete_terms(terms_id: str, request: Request):
    current_user = await require_role("admin")(request)
    
    terms = await db.terms_conditions.find_one({"_id": ObjectId(terms_id)})
    if not terms:
        raise HTTPException(status_code=404, detail="Terms not found")
    
    if terms.get("is_active"):
        raise HTTPException(status_code=409, detail="These are the terms in use. Choose other ones first, then delete these.")
    printed = await _printed_on(terms_id)
    if printed:
        raise HTTPException(status_code=409, detail=f"{printed} quotation{'s' if printed != 1 else ''} already given to customers carry these terms, so they stay.")
    await db.terms_conditions.delete_one({"_id": ObjectId(terms_id)})
    await db.projects.update_many({"terms_id": terms_id}, {"$unset": {"terms_id": ""}})
    
    await create_audit_log(
        current_user["id"], current_user["name"], "delete", "terms_conditions", terms_id, {"title": terms.get("title"), "version": terms.get("version")}
    )
    
    return {"message": "Terms deleted successfully"}
