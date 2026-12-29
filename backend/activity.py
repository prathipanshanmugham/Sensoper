"""The activity log in plain words: which part of the business a line belongs to, what it is about and what changed."""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

AREAS = {
    "projects": ("Projects", ("project", "project_status", "project_margin", "project_reference", "project_location", "project_payment", "project_invoice", "approval", "site_photo", "site_diary",
                              "daily_report", "partner", "partner_assignment", "partner_payment", "partner_rate_card", "partner_rate_card_edit", "partner_retention_release", "speciality_tag",
                              "internal_team", "reading", "reading_generation", "audit")),
    "money": ("Money", ("account_entry", "client_account", "balance", "customer_credit", "customer_credit_rate", "investor", "investor_ledger", "loan", "sale", "sales", "data_check", "money_in", "expense")),
    "stock": ("Stock and purchases", ("inventory_item", "material_kit", "kit_category", "delivery", "brand_return", "purchase_order", "purchase_request", "procurement_settings", "vendor", "brand",
                                      "trademark", "asset", "pricing_slabs", "stock_adjustment", "inventory_adjustment")),
    "customers": ("Customers and service", ("lead", "material_quote", "support_ticket", "amc_contract", "amc_quote", "customer_portal_link", "website_lead", "ecommerce_order", "ecommerce_order_import",
                                            "ecommerce_listing", "ecommerce_listing_bulk", "ecommerce_product", "ecommerce_platform", "shop_product", "website_popup", "website_testimonial", "website_video", "pickup_store")),
    "people": ("People and pay", ("user", "attendance", "hr_candidate", "hr_cover", "hr_opening", "hr_roster", "hr_settings", "hr_shift", "payroll_run", "payroll_settings", "pay_advance", "pay_extra",
                                  "commission_rule", "insurance_policy", "employee_score", "helpdesk_ticket", "calendar_event")),
    "settings": ("Settings", ("permissions", "company_profile", "location", "form_tab", "terms_conditions", "health_config", "security_config", "support_sla_config", "amc_settings", "helpdesk_settings",
                              "log_retention_config", "audit_logs", "credential_vault", "google_client_secret", "google_drive", "odoo_connection", "odoo_settings", "odoo_sync", "odoo_table",
                              "ai_agent", "ai_agent_approval", "ai_agent_settings", "website_settings")),
}
AREA_OF = {e: a for a, (_, kinds) in AREAS.items() for e in kinds}
THING = {
    "user": "Person", "form_tab": "Form step", "terms_conditions": "Terms", "inventory_item": "Stock item", "purchase_order": "Purchase", "vendor": "Supplier", "hr_cover": "Leave or cover", "hr_opening": "Job opening",
    "hr_candidate": "Candidate", "hr_roster": "Shift plan", "hr_shift": "Shift", "hr_settings": "HR settings", "payroll_run": "Payroll", "pay_extra": "Extra pay", "pay_advance": "Salary advance", "account_entry": "Account entry",
    "client_account": "Customer account", "customer_credit": "Credit", "customer_credit_rate": "Credit interest", "partner": "Subcontractor", "partner_assignment": "Subcontractor's work", "partner_payment": "Subcontractor payment",
    "partner_rate_card": "Work rate", "partner_rate_card_edit": "Work rate", "partner_retention_release": "Retention", "ecommerce_order": "Online order", "ecommerce_order_import": "Online orders", "ecommerce_listing": "Online product",
    "ecommerce_listing_bulk": "Online products", "ecommerce_product": "Online product", "ecommerce_platform": "Online shop", "amc_contract": "Maintenance contract", "amc_quote": "Maintenance offer", "amc_settings": "Maintenance settings",
    "support_ticket": "Support request", "helpdesk_ticket": "Help request", "customer_portal_link": "Customer's page", "credential_vault": "Company login", "audit": "Weekly audit", "audit_logs": "Activity log",
    "log_retention_config": "Activity log settings", "ai_agent": "AI connection", "ai_agent_approval": "AI request", "ai_agent_settings": "AI settings", "location": "Branch", "health_config": "Health targets", "internal_team": "Team",
    "material_quote": "Material quotation", "material_kit": "Kit", "brand_return": "Return", "speciality_tag": "Skill", "reading": "Reading", "reading_generation": "Reading", "data_check": "Data check", "amc": "Maintenance", "investor_ledger": "Investor money",
    "project_status": "Project", "project_margin": "Project", "project_reference": "Project", "project_location": "Project", "approval": "Approval", "pricing_slabs": "Work rates", "site_diary": "Site diary", "website_lead": "Website enquiry",
}
DID = {"create": "Added", "update": "Changed", "delete": "Deleted", "approve": "Approved", "reject": "Refused", "submit": "Sent for approval", "complete": "Completed", "cancel": "Cancelled", "import": "Imported",
       "connect": "Connected", "disconnect": "Disconnected", "archive": "Put into a file", "purge": "Cleared", "force_delete": "Deleted for good", "deletion_request": "Asked to delete", "deletion_approved": "Delete approved",
       "deletion_rejected": "Delete refused", "generate_invoice": "GST invoice made", "cancel_invoice": "GST invoice cancelled", "append_note": "Note added", "close_short": "Closed with items missing", "inbound_partial": "Part received",
       "inbound_edited": "Receipt changed", "inbound_reversed": "Receipt taken back", "inbound_reversal_requested": "Asked to take back a receipt", "inbound_reversal_approved": "Taking back approved", "login_2fa": "Signed in with a code",
       "2fa_enabled": "Sign-in code switched on", "2fa_disabled": "Sign-in code switched off", "2fa_disabled_by_admin": "Sign-in code switched off by an admin", "vault_reveal": "Password seen", "vault_rotate": "Password changed",
       "location_auto_resolve": "Branch found", "cost_recomputed": "Cost worked out again"}
NAMES = ("reference_number", "invoice_number", "po_number", "order_number", "number", "ticket_number", "contract_number", "quote_number", "name", "customer_name", "customer", "title", "mark", "service_name", "item_name", "month", "user", "email")
SECRET = re.compile(r"password|secret|token|hash|api_?key|otp|totp", re.I)
HIDE = {"_id", "id", "updated_at", "created_at", "updated_by", "created_by", "created_by_id", "updated_by_id"}


def _load(v: Any) -> Any:
    if not isinstance(v, str):
        return v
    try:
        return json.loads(v)
    except ValueError:
        return v


def label_of(log: Dict[str, Any]) -> str:
    """What the line is about: a number or a name found in the record."""
    for side in (_load(log.get("new_data")), _load(log.get("old_data"))):
        if not isinstance(side, dict):
            continue
        for k in NAMES:
            v = side.get(k)
            v = v.get("name") if isinstance(v, dict) else v
            if isinstance(v, (str, int)) and str(v).strip():
                return str(v).strip()[:80]
    return ""


def did(action: str, entity: str) -> str:
    if action in DID:
        return DID[action]
    skip = set(entity.split("_")) | {"hr", "amc", "vault"}
    words = [w for w in str(action or "").split("_") if w not in skip] or str(action or "").split("_")
    return " ".join(words).capitalize()


def line(log: Dict[str, Any]) -> Dict[str, Any]:
    e = log.get("entity_type") or ""
    return {"id": str(log["_id"]), "user_id": log.get("user_id"), "user_name": log.get("user_name") or "", "action_type": log.get("action_type"), "entity_type": e, "entity_id": log.get("entity_id"),
            "details": log.get("details"), "timestamp": log.get("timestamp"), "area": AREA_OF.get(e, "other"), "thing": THING.get(e) or e.replace("_", " ").capitalize(), "label": label_of(log),
            "did": did(log.get("action_type") or "", e), "has_changes": bool(log.get("old_data") or log.get("new_data"))}


def _flat(v: Any, top: str = "") -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if not isinstance(v, dict):
        return {top or "value": v} if v not in (None, "") else {}
    for k, x in v.items():
        if k in HIDE or SECRET.search(str(k)):
            continue
        name = f"{top} {k}".strip().replace("_", " ")
        if isinstance(x, dict) and not top:
            out.update(_flat(x, k))
        else:
            out[name] = x
    return out


def _text(v: Any) -> Optional[str]:
    if v in (None, "", [], {}):
        return None
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, list):
        return ", ".join(t for t in (_text(x.get("name") or x.get("title") or f"{len(x)} details") if isinstance(x, dict) else _text(x) for x in v[:12]) if t)[:400] + (" and more" if len(v) > 12 else "")
    if isinstance(v, dict):
        return ", ".join(f"{str(k).replace('_', ' ')} {_text(x)}" for k, x in list(v.items())[:8] if _text(x) and not SECRET.search(str(k)))[:400]
    return str(v)[:400]


def changes(log: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Field by field, before and after; what stayed the same is left out."""
    old, new = _flat(_load(log.get("old_data")) or {}), _flat(_load(log.get("new_data")) or {})
    out = []
    for k in list(dict.fromkeys([*old, *new])):
        a, b = _text(old.get(k)), _text(new.get(k))
        if a == b:
            continue
        out.append({"field": k[:1].upper() + k[1:], "before": a, "after": b if k in new or not new else a})
    return [c for c in out if c["before"] != c["after"]][:80]
