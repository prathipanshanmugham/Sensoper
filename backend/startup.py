"""Once, when the server starts: indexes, the first admin, seeds and one-time repairs of older records."""

import os
from datetime import datetime, timezone

import access_policy
import collect
import daily_summary
import fixed_costs
import follow_ups
import paperwork
import wa_inbox
import wa_reminders
from amc_sales import remove_joint_venture as _remove_joint_venture
from companies import OWN_LOGO
from kit_categories import ensure_seed as _seed_kit_categories
from core import _PERM_CACHE, _delete_stored_file, client, db, features, get_permissions, hash_password, init_storage, logger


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


async def startup_event() -> None:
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
    await features.agents.ensure_indexes()
    await features.payroll.ensure_indexes()
    await features.helpdesk.ensure_indexes()
    try:
        await features.hr.close_due_exits()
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
    import serials  # noqa: E402
    await serials.ensure_indexes(db)
    await wa_inbox.ensure_indexes(db)
    await db.offer_interests.create_index([("offer_id", 1), ("project_id", 1)], unique=True)
    # What3words was removed (Oct 2026): clear its cache and the saved (encrypted) API key
    await db.w3w_cache.drop()
    await db.integrations.delete_one({"key": "what3words"})
    await db.oauth_states.create_index("state", unique=True)
    await db.integrations.create_index("key", unique=True)
    await db.projects.create_index("site_photos_pending")
    await db.form_tabs.update_one({"slug": "site_docs", "name": "Site Docs"}, {"$set": {"name": "Site photos"}})
    if os.environ.get("DISABLE_DRIVE_SYNC_LOOP", "").lower() not in ("1", "true", "yes"):
        features.drive_sync.start()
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
    # one GST invoice in force per project (a double click used to make two). Cancelled ones stay on record beside it.
    await db.project_invoices.update_many({"live": {"$exists": False}, "status": {"$ne": "cancelled"}}, {"$set": {"live": True}})
    try:
        old = (await db.project_invoices.index_information()).get("project_id_1") or {}
        if old.get("unique"):
            await db.project_invoices.drop_index("project_id_1")
        await db.project_invoices.create_index("project_id", unique=True, name="one_live_invoice", partialFilterExpression={"live": True})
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
    await db.account_entries.create_index("fixed_cost_id", sparse=True)
    await db.readings.create_index("status")
    await db.readings.create_index("start_date")
    await db.customer_credits.create_index("status")
    await db.purchase_orders.create_index("status")
    await db.deliveries.create_index("status")
    await db.brand_returns.create_index("status")
    await db.due_calls.create_index("at")
    await db.audits.create_index("status")
    await db.approvals.create_index("requested_by")
    await db.approvals.create_index("timestamp")
    await db.role_permissions.create_index("role_name", unique=True)
    await db.vendors.create_index("name")
    await db.employee_scores.create_index("user_id")
    await db.employee_scores.create_index("period")
    
    await seed_admin_user()

    # Seed default company profile
    company = await db.company_profiles.find_one({})
    if not company:
        await db.company_profiles.insert_one({
            "company_name": "Sensoper Controls & Renewables",
            "tagline": "Solar Solutions Provider",
            "logo_url": OWN_LOGO,
            "primary_color": "#4ADE40",
            "secondary_color": "#2D9BF0",
            "website": "www.sensoper.in",          # the address, GSTIN and bank account are left for the company to fill in: made-up ones were printed on papers
            "state": "Tamil Nadu",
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
        {"name": "BOS", "slug": "bos", "description": "Balance of system. DCDB/ACDB, earthing, lightning arrestors, connectors"},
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

    # Once: corrections to stored records (won dates, prices, one word per status …)
    from migrations import run as run_migrations
    await run_migrations(db)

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
    from routes.form_tabs import put_in_order
    await put_in_order()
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
        import daily_jobs
        features.odoo_task = features.odoo.start_scheduler()
        features.daily_jobs = daily_jobs.start(db, [("leavers", features.hr.close_due_exits), ("event reminders", features.calendar.remind_repeating),
                                                    ("passwords", features.vault.sync_rotation_alerts), ("activity log", features.log_archive.run_due),
                                                    ("late follow-ups", lambda: follow_ups.remind(db, get_permissions)),
                                                    ("money to ask for", lambda: collect.remind(db, get_permissions)),
                                                    ("fixed costs", lambda: fixed_costs.remind(db, get_permissions)),
                                                    ("subsidy and net meter papers", lambda: paperwork.remind(db, get_permissions))],
                                             timed=[("whatsapp reminders", lambda: wa_reminders.hour(db), lambda: wa_reminders.send_now(db)),
                                                    ("summary of the day", lambda: daily_summary.hour(db), lambda: daily_summary.run(db, get_permissions))])
    except Exception as e:
        logger.warning(f"The daily jobs were not started: {e}")
    try:
        from ecommerce import migrate_ecommerce_v2  # noqa: E402
        _mig = await migrate_ecommerce_v2(db)
        if not _mig.get("already_migrated"):
            logger.info(f"Ecommerce v2 migration applied: {_mig}")
    except Exception as e:
        logger.warning(f"Ecommerce v2 migration failed (non-critical): {e}")


async def shutdown_db_client() -> None:
    for task in (getattr(features, "odoo_task", None), getattr(features, "daily_jobs", None)):
        if task and not task.done():
            task.cancel()
    client.close()
