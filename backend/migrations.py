"""One-time corrections to stored records, run once at start-up and noted in `db.migrations`. Only changes that can't be wrong
belong here; anything that needs a person to look at it is on the Data check page (data_check.py)."""
from __future__ import annotations

import json
import logging
from typing import Any, Awaitable, Callable, Dict, List, Tuple

from categories import MAIN, NOT_GOODS, canonical
from companies import OWN_LOGO
from dates import now_iso
from project_numbers import _f, fill_missing, package_price

logger = logging.getLogger("migrations")


async def _won_dates(db) -> Dict[str, int]:
    """The day each order was won and finished, from the activity log. Reports used "last edited" where these were missing, so an
    old sale moved to the month someone last opened it."""
    first: Dict[str, Dict[str, str]] = {}
    async for a in db.audit_logs.find({"entity_type": {"$in": ["project", "project_status"]}, "action_type": {"$in": ["approve", "complete", "update"]}},
                                      {"entity_id": 1, "entity_type": 1, "action_type": 1, "new_data": 1, "timestamp": 1}).sort("timestamp", 1):
        to = {"approve": "approved", "complete": "completed"}.get(a.get("action_type"))
        if a.get("entity_type") == "project_status":
            try:
                to = (json.loads(a.get("new_data") or "{}") or {}).get("status")
            except (TypeError, ValueError):
                to = None
        if to in ("approved", "completed"):
            row = first.setdefault(str(a.get("entity_id")), {})
            if to == "approved":
                row.setdefault("approved", str(a.get("timestamp")))
            else:
                row["completed"] = str(a.get("timestamp"))      # the latest time it was finished
    n = 0
    async for p in db.projects.find({"status": {"$in": ["approved", "completed"]}, "won_at": {"$exists": False}}, {"status": 1, "approved_at": 1, "completed_at": 1, "submitted_at": 1}):
        log = first.get(str(p["_id"])) or {}
        won = min([x for x in (log.get("approved"), p.get("approved_at")) if x] or [p.get("completed_at") or log.get("completed") or p.get("submitted_at") or ""])
        upd = {"won_at": won} if won else {}
        if p["status"] == "completed" and not p.get("completed_at") and log.get("completed"):
            upd["completed_at"] = log["completed"]
        if upd:
            await db.projects.update_one({"_id": p["_id"]}, {"$set": upd})
            n += 1
    return {"projects": n}


async def _estimates(db) -> Dict[str, int]:
    """Saved estimates get the full price (`payable_total`) and the profit worked out from their own lines."""
    n = 0
    async for p in db.projects.find({"cost_estimation": {"$type": "object"}, "cost_estimation.payable_total": {"$exists": False}}, {"cost_estimation": 1, "custom_fields.proposed_solution._quick": 1}):
        ce = fill_missing(p.get("cost_estimation") or {})
        await db.projects.update_one({"_id": p["_id"]}, {"$set": {**{f"cost_estimation.{k}": ce[k] for k in ("payable_total", "taxable_total", "system_margin", "margin_total")},
                                                                  "cost_estimation.system_package": package_price(p)}})
        n += 1
    return {"projects": n}


async def _due_words(db) -> Dict[str, int]:
    """Customer dues had three words for "still to be paid" (active, outstanding, overdue): one now, and overdue is worked out."""
    r = await db.customer_credits.update_many({"status": {"$in": ["active", "outstanding", "overdue"]}}, {"$set": {"status": "open"}})
    async for c in db.customer_credits.find({"amount_paid": {"$exists": False}}, {"paid_amount": 1}):
        await db.customer_credits.update_one({"_id": c["_id"]}, {"$set": {"amount_paid": _f(c.get("paid_amount"))}})
    return {"dues": r.modified_count}


async def _deletion_flag(db) -> Dict[str, int]:
    """Projects whose deletion is only being asked for get their own status back (they had dropped out of the sales figures)."""
    n = 0
    async for p in db.projects.find({"status": "deletion_requested"}, {"completed_at": 1, "approved_at": 1, "submitted_at": 1}):
        st = "completed" if p.get("completed_at") else "approved" if p.get("approved_at") else "submitted" if p.get("submitted_at") else "draft"
        await db.projects.update_one({"_id": p["_id"]}, {"$set": {"status": st, "deletion_requested": True}})
        n += 1
    return {"projects": n}


async def _categories(db) -> Dict[str, int]:
    """"solar_panel", "lithium_battery" and "cables" (from Odoo) join the categories the calculators and kits look in."""
    n = 0
    for raw in await db.inventory_items.distinct("category"):
        to = canonical(raw)
        if raw and to != raw and to in MAIN + NOT_GOODS:
            n += (await db.inventory_items.update_many({"category": raw}, {"$set": {"category": to, "category_was": raw}})).modified_count
    return {"items": n}


async def _placeholders(db) -> Dict[str, int]:
    """The project form used to save made-up values for what wasn't typed yet: phone 0000000000, "Draft - Address TBD", "TBD"."""
    n = 0
    for field, fake in (("customer.phone", "0000000000"), ("customer.address", "Draft - Address TBD"), ("mounting.roof_type", "TBD"), ("mounting.structure_type", "TBD")):
        n += (await db.projects.update_many({field: fake}, {"$set": {field: ""}})).modified_count
    n += (await db.customers.update_many({"phone": "0000000000"}, {"$set": {"phone": ""}})).modified_count
    return {"values": n}


async def _asset_people(db) -> Dict[str, int]:
    """Who has a tool was kept as a typed name, so it never showed when that person left. A name that is one of our people becomes
    that person. The bell is also set for the papers that run out."""
    from assets import PAPERS, plan_paper_notes
    letters = lambda v: "".join(c for c in str(v or "").lower() if c.isalnum())  # noqa: E731
    people: Dict[str, List[str]] = {}
    async for u in db.users.find({"active": {"$ne": False}}, {"name": 1}):
        people.setdefault(letters(u.get("name")), []).append(str(u["_id"]))
    n = 0
    async for a in db.assets.find({"active": {"$ne": False}}):
        ids = people.get(letters(a.get("assigned_to_name"))) or []
        if a.get("status") == "issued" and len(ids) == 1 and a.get("assigned_to") != ids[0]:
            await db.assets.update_one({"_id": a["_id"]}, {"$set": {"assigned_to": ids[0]}})
            n += 1
        if any(a.get(k) for k in PAPERS):
            await plan_paper_notes(db, a)
    return {"assets": n}


async def _calc_table(db) -> Dict[str, int]:
    """The calculator settings page used to save the subsidy table as {"0": …, "1": …} once a figure in it was changed, and the
    calculator then couldn't read it."""
    n = 0
    async for c in db.calc_config.find({}, {"pm_surya_ghar": 1}):
        rows = (c.get("pm_surya_ghar") or {}).get("slabs")
        if isinstance(rows, dict):
            await db.calc_config.update_one({"_id": c["_id"]}, {"$set": {"pm_surya_ghar.slabs": [rows[k] for k in sorted(rows, key=str)]}})
            n += 1
    return {"settings": n}


async def _odoo_books(db) -> Dict[str, int]:
    """Where Odoo is connected already, its bills and payments start coming in with the next sync. Its products are read once more,
    because those that share a code used to fold into one item; its leads, orders and purchases too, so that each gets the branch of
    its Odoo company and its own items."""
    s = await db.odoo_settings.find_one({"_id": "main", "key_enc": {"$nin": [None, ""]}}, {"syncs": 1})
    if not s:
        return {"syncs": 0}
    syncs = s.get("syncs") or {}
    upd = {f"syncs.{k}.enabled": True for k in ("invoices", "payments") if "enabled" not in (syncs.get(k) or {})}
    upd |= {f"syncs.{k}.cursor": None for k in ("products", "leads", "orders", "purchases") if (syncs.get(k) or {}).get("enabled")}
    if upd:
        await db.odoo_settings.update_one({"_id": "main"}, {"$set": upd})
    return {"syncs": len(upd)}


async def _logo_home(db) -> Dict[str, int]:
    """The logo was a picture on the server of the tool the first version was made with, fetched again for every PDF."""
    r = await db.company_profiles.update_many({"logo_url": {"$regex": "emergentagent\\.com"}}, {"$set": {"logo_url": OWN_LOGO}})
    return {"companies": r.modified_count}


async def _fixed_costs(db) -> Dict[str, int]:
    """The list of fixed costs starts with the rent, EB, software and the like that are in the expenses already."""
    import fixed_costs
    return {"costs": await fixed_costs.begin(db)}


ALL: List[Tuple[str, Callable[[Any], Awaitable[Dict[str, int]]]]] = [
    ("won_dates_v1", _won_dates), ("ce_numbers_v2", _estimates), ("due_words_v1", _due_words), ("deletion_flag_v1", _deletion_flag), ("categories_v1", _categories),
    ("placeholders_v1", _placeholders), ("calc_table_v1", _calc_table), ("asset_people_v1", _asset_people), ("logo_home_v1", _logo_home), ("odoo_books_v1", _odoo_books),
    ("fixed_costs_v1", _fixed_costs)]


async def run(db) -> Dict[str, Any]:
    """Runs what hasn't run yet. One that fails is logged and tried again at the next start; the others still run."""
    done = {}
    for key, fix in ALL:
        if await db.migrations.find_one({"_id": key}):
            continue
        try:
            counts = await fix(db)
        except Exception:
            logger.exception("correction %s didn't finish. It will run again at the next start", key)
            continue
        await db.migrations.update_one({"_id": key}, {"$set": {"at": now_iso(), **counts}}, upsert=True)
        done[key] = counts
        logger.info("correction %s: %s", key, counts)
    return done
