"""The feature modules that build their own router (sales, HR, payroll, Odoo, the website …). Each is handed what it needs —
the database, the signed-in user, the permission checks — so it never imports the app. server.py includes them in three groups;
a router another part of the ERP uses is also kept on core.features."""
from bson import ObjectId

import agents
import fixed_costs
from adhoc_promotion import create_router as adhoc_router
from amc import create_router as amc_router
from amc_ops import create_router as amc_ops_router
from amc_sales import create_router as amc_sales_router
from approvals_inbox import create_router as approvals_inbox_router
from assets import create_router as assets_router
from attendance import create_router as attendance_router
from brands import create_router as brands_router
from calculators.seed_data import get_default_pincodes
from calendar_events import create_router as calendar_router
from catalogue import attach as attach_catalogue
from ceo_report import create_router as ceo_report_router
from crm import create_router as crm_router
from customer_portal import create_router as customer_portal_router
from daily_reports import create_router as daily_reports_router
from ecommerce import create_router as ecommerce_router
from geo_location import create_router as geo_location_router
from geo_reference import create_router as geo_reference_router
from google_drive import DriveSync, create_router as google_drive_router
from helpdesk import create_router as helpdesk_router
from hr import create_router as hr_router
from internal_teams import create_router as internal_teams_router
from investors import create_router as investors_router
from invoicing import create_router as invoicing_router
from kit_categories import create_router as kit_categories_router
from live_sync import create_router as live_sync_router
from loans import create_router as loans_router
from location_review import create_router as location_review_router
from locations import create_router as locations_router, location_allowed, location_scope_filter
from log_archive import create_router as log_archive_router
from material_quotes import create_router as material_quotes_router
from odoo_sync import create_router as odoo_router
from org_structure import create_router as org_structure_router
from partners import create_router as partners_router
from payroll import create_router as payroll_router
from pricelist import create_router as pricelist_router
from pricing_slabs import create_router as pricing_slabs_router
from procurement import create_router as procurement_router
from quick_calc import create_router as quick_calc_router
from reconciliation import create_router as reconciliation_router
from sales import create_router as sales_router
from security import create_router as security_router
from site_photos import create_router as site_photos_router
from support import create_router as support_router
from vault import create_router as vault_router
from vendors import create_router as vendors_router
from website import create_router as website_router

from core import (
    APP_NAME, JWT_SECRET, _get_active_company_profile, _get_calc_config, _storage_path, _user_out, check_module_permission, create_audit_log,
    daily_report_required, db, features, get_current_user, get_object, get_permissions, has_option, hash_password, put_object, require_module,
    require_role, role_ok, verify_password,
)
from project_pricing import build_cost_estimation
from routes.action_requests import approve_action_request, reject_action_request
from routes.approvals import approve_request, reject_request
from routes.auth import _issue_session
from routes.dashboards import _get_health_config
from routes.project_deletion import approve_deletion, reject_deletion
from routes.projects import approve_project, reject_project
from routes.purchases import approve_inbound_action_request, approve_po, insert_purchase_order, reject_inbound_action_request, reject_po

# what most features are given
BASE = {"db": db, "get_current_user": get_current_user, "require_role": require_role, "create_audit_log": create_audit_log}


def include_main(api, app) -> None:
    """Sales, sites, service, purchases, people, the calendar, AI agents, the website, leads, Odoo, online orders."""
    api.include_router(sales_router(db=db, get_current_user=get_current_user, require_role=require_role,
                                    company_profile_fn=_get_active_company_profile, check_module_permission=check_module_permission))
    api.include_router(reconciliation_router(**BASE))
    api.include_router(assets_router(**BASE, check_module_permission=check_module_permission, put_object=put_object))
    # maintenance contracts (AMC): contracts, visits and scheduling, quotes and offers
    api.include_router(amc_router(**BASE, check_module_permission=check_module_permission))
    api.include_router(amc_ops_router(**BASE))
    features.amc_sales = amc_sales_router(**BASE, role_ok=role_ok)
    api.include_router(features.amc_sales)
    api.include_router(live_sync_router(db, get_current_user))
    api.include_router(locations_router(**BASE))
    attach_catalogue(api, db, get_current_user)
    api.include_router(pricelist_router(db, get_current_user, require_role, create_audit_log))
    api.include_router(invoicing_router(db=db, get_current_user=get_current_user, create_audit_log=create_audit_log))
    api.include_router(vendors_router(**BASE))
    partners = partners_router(**BASE)
    features.delete_partner = next(r.endpoint for r in partners.routes if r.path == "/partners/{partner_id}" and "DELETE" in r.methods)
    api.include_router(partners)
    api.include_router(internal_teams_router(**BASE))
    api.include_router(investors_router(**BASE, jwt_secret=JWT_SECRET, hash_password=hash_password, verify_password=verify_password))
    api.include_router(daily_reports_router(**BASE, has_option=has_option, report_required=daily_report_required))
    # site photos, Google Drive, site GPS
    features.drive_sync = DriveSync(db, get_object)
    api.include_router(site_photos_router(db, get_current_user, require_role, create_audit_log, put_object, APP_NAME, drive=features.drive_sync))
    api.include_router(google_drive_router(db, get_current_user, require_role, create_audit_log, features.drive_sync))
    api.include_router(geo_location_router(db, get_current_user, create_audit_log))
    api.include_router(attendance_router(db, get_current_user, require_role, create_audit_log))
    api.include_router(org_structure_router(db, require_role))
    # brands & trademarks, purchase requests with vendor quotes, HR, loans, the CEO report
    features.brands = brands_router(db, get_current_user, require_role, create_audit_log, get_permissions)
    features.procurement = procurement_router(db, get_current_user, require_role, create_audit_log, require_module, check_module_permission,
                                              insert_purchase_order=insert_purchase_order)
    features.hr = hr_router(db, get_current_user, require_role, create_audit_log, hash_password, get_permissions, check_module_permission)
    features.loans = loans_router(db, get_current_user, require_role, create_audit_log, get_permissions, check_module_permission)
    for router in (features.brands, features.procurement, features.hr, features.loans,
                   ceo_report_router(db, get_current_user, check_module_permission, _get_health_config)):
        api.include_router(router)
    # payroll & benefits, and the staff help desk
    features.payroll = payroll_router(db, get_current_user, create_audit_log, get_permissions, check_module_permission)
    features.helpdesk = helpdesk_router(db, get_current_user, create_audit_log, check_module_permission)
    api.include_router(features.payroll)
    api.include_router(features.helpdesk)
    features.calendar = calendar_router(db, get_current_user, create_audit_log, get_permissions, check_module_permission, providers=[
        ("module_amc", _calendar_amc), ("module_projects", _calendar_projects),
        ("module_purchase_inbound", lambda s, e, u: features.procurement.calendar_items(s, e)),
        ("module_brands", lambda s, e, u: features.brands.calendar_items(s, e)), ("module_loans", lambda s, e, u: features.loans.calendar_items(s, e)),
        ("module_credits", lambda s, e, u: fixed_costs.calendar_items(db, s, e, u)),
        ("", _calendar_hr),
    ])
    api.include_router(features.calendar)
    # AI agents: API keys, the MCP server at /api/mcp and OAuth for Claude / ChatGPT connectors
    features.agents = agents.create_router(db, get_current_user, require_role, create_audit_log, _user_out, get_permissions, lambda: app)
    api.include_router(features.agents)
    app.include_router(features.agents.root_router)
    api.include_router(customer_portal_router(db, get_current_user, require_role, create_audit_log, JWT_SECRET))
    # the public website (sensoper.in / shop.sensoper.in): leads, shop, pop-ups, and customer logins staff make for customers
    api.include_router(website_router(db, get_current_user, require_role, create_audit_log, JWT_SECRET, hash_password, verify_password,
                                      get_permissions, check_module_permission, app_name=APP_NAME, get_object=get_object, storage_path=_storage_path))
    # leads (CRM) and material quotations
    api.include_router(crm_router(db, get_current_user, get_permissions, check_module_permission, create_audit_log))
    api.include_router(material_quotes_router(db, get_current_user, get_permissions, check_module_permission, create_audit_log,
                                              company_profile_fn=_get_active_company_profile))
    # Odoo → Sensoper, one way
    features.odoo = odoo_router(db, get_current_user, get_permissions, check_module_permission, create_audit_log)
    api.include_router(features.odoo)
    api.include_router(ecommerce_router(**BASE))
    api.include_router(support_router(**BASE))


def include_calculators(api) -> None:
    """The activity-log archive, the quick calculator, places, the credential vault, kits' categories and slab prices, location review."""
    features.log_archive = log_archive_router(**BASE, put_object=put_object, get_object=get_object, app_name=APP_NAME)
    api.include_router(features.log_archive)
    api.include_router(quick_calc_router(db=db, get_current_user=get_current_user, get_calc_config=_get_calc_config))
    api.include_router(geo_reference_router(db=db, get_current_user=get_current_user, require_role=require_role, get_default_pincodes=get_default_pincodes))
    features.vault = vault_router(db=db, require_role=require_role, create_audit_log=create_audit_log)
    api.include_router(features.vault)
    api.include_router(adhoc_router(**BASE, build_cost_estimation=build_cost_estimation))
    api.include_router(kit_categories_router(**BASE))
    api.include_router(pricing_slabs_router(**BASE))
    features.location_review = location_review_router(**BASE)
    api.include_router(features.location_review)


def include_security_and_approvals(api) -> None:
    """Two-step sign-in and passwords, and the one inbox for everything that waits for a yes."""
    api.include_router(security_router(**BASE, verify_password=verify_password, hash_password=hash_password, issue_session=_issue_session))
    api.include_router(approvals_inbox_router(db=db, get_current_user=get_current_user, require_role=require_role, handlers={
        "approve_approval": _answer(approve_request, "execution_result"), "reject_approval": _answer(reject_request),
        "approve_project_submission": _answer(approve_project), "reject_project_submission": _answer(reject_project),
        "approve_deletion_request": _answer(approve_deletion), "reject_deletion_request": _answer(reject_deletion),
        "approve_inbound_action": _answer(approve_inbound_action_request), "reject_inbound_action": _answer(reject_inbound_action_request),
        "approve_purchase_order": _answer(approve_po), "reject_purchase_order": _answer(reject_po),
        "approve_action_request": _answer(approve_action_request), "reject_action_request": _answer(reject_action_request),
        "approve_leave": _answer(lambda i, r: features.hr.approve_leave(i, r)), "reject_leave": _answer(lambda i, r: features.hr.reject_leave(i, r)),
    }))


def _answer(handler, key: str = "message"):
    """The inbox shows one line back from the area's own approve / reject."""
    async def call(item_id, request):
        return (await handler(item_id, request)).get(key)
    return call


# ───────────── what each area puts on the calendar ─────────────
async def _calendar_amc(start, end, user):
    out = []
    async for v in db.amc_service_visits.find({"status": "scheduled", "scheduled_date": {"$gte": start.isoformat(), "$lte": end.isoformat()}}):
        c = await db.amc_contracts.find_one({"_id": ObjectId(v["contract_id"])}, {"customer_name": 1, "contract_number": 1, "location_id": 1}) if ObjectId.is_valid(v.get("contract_id") or "") else None
        if not location_allowed(user, (c or {}).get("location_id")):
            continue
        out.append({"date": v["scheduled_date"][:10], "title": f"AMC visit: {(c or {}).get('customer_name', '')}", "detail": ", ".join(x for x in ((c or {}).get("contract_number"), v.get("technician_name")) if x),
                    "source": "amc", "link": f"/dashboard/amc?contract={v['contract_id']}", "id": f"amcv-{v['_id']}"})
    return out


async def _calendar_projects(start, end, user):
    out = []
    async for p in db.projects.find({**location_scope_filter(user), "deleted_at": {"$exists": False}, "status": {"$in": ["approved", "submitted", "draft"]},
                                     "installation_date": {"$gte": start.isoformat(), "$lte": end.isoformat() + "T23:59"}},
                                    {"installation_date": 1, "customer.name": 1, "reference_number": 1}):
        out.append({"date": str(p["installation_date"])[:10], "title": f"Installation: {(p.get('customer') or {}).get('name', '')}", "detail": p.get("reference_number"),
                    "source": "projects", "link": f"/dashboard/projects/{p['_id']}", "id": f"inst-{p['_id']}"})
    crews = {str(x["_id"]): x.get("name") async for x in db.partners.find({}, {"name": 1})}
    refs = {}
    async for a in db.partner_assignments.find({"status": {"$nin": ["completed", "cancelled"]}, "expected_completion": {"$gte": start.isoformat(), "$lte": end.isoformat()}}):
        pid = a.get("project_id")
        if pid and pid not in refs and ObjectId.is_valid(pid):
            pr = await db.projects.find_one({"_id": ObjectId(pid)}, {"reference_number": 1, "customer.name": 1, "location_id": 1})
            refs[pid] = None if not location_allowed(user, (pr or {}).get("location_id")) else ", ".join(x for x in ((pr or {}).get("reference_number"), ((pr or {}).get("customer") or {}).get("name")) if x)
        if pid in refs and refs[pid] is None:
            continue
        out.append({"date": str(a["expected_completion"])[:10], "title": f"Crew work due: {crews.get(a.get('partner_id')) or 'subcontractor'}", "detail": refs.get(pid),
                    "source": "projects", "link": f"/dashboard/partners/{a.get('partner_id')}", "id": f"asg-{a['_id']}"})
    return out


async def _calendar_hr(start, end, user):
    sees_hr = user["role"] == "admin" or await check_module_permission(user, "module_hr", "view")
    sees_exits = user["role"] == "admin" or (sees_hr and bool((await get_permissions(user["role"])).get("can_manage_exits")))
    return await features.hr.calendar_items(start, end, user, sees_hr, sees_exits)
