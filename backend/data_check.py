"""Data check: older records that make the figures wrong, each with the way to put it right. Nothing is changed until someone
says so. (Corrections that can't be wrong are made at start-up — migrations.py.)

A check returns its rows; `fix` corrects one or more of them; `ok` hides a row someone looked at and found right.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import timedelta
from typing import Any, Awaitable, Callable, Dict, List, Optional

from bson import ObjectId
from fastapi import HTTPException

import branch_profit
import categories
import money
import gst_check
import odoo_items
import project_costs
import serials
import twice
from business_numbers import is_stock_item, person_key, sell_price
from buying import is_placed, line_amounts, pair_duplicates, po_day, po_total
from dates import ist_day, now_iso, today_ist
from gst_state import pan_of, pan_problem
from project_numbers import FIELDS, WON, _f, price_problems, project_kw, project_price

OLD_LEVEL = 10          # what every new item's low-stock warning used to be set to


def _inr(v: float) -> str:
    return money.money(v)


def _words(v: Any) -> set:
    skip = {"balance", "amount", "received", "site", "payment", "paid", "from", "for", "the", "and", "solar", "project", "interest", "intrest", "advance", "cash", "bank", "mr", "mrs"}
    return {x for x in re.findall(r"[a-z]{3,}", str(v or "").lower())} - skip


async def _open_bills(db) -> List[Dict[str, Any]]:
    return [d for d in await money.dues(db) if d.get("payer") != "subsidy"]


# ───────────── money ─────────────
async def old_receipts(db) -> List[Dict[str, Any]]:
    from routes.accounts import _old_balance_entries
    bills = await _open_bills(db)
    out = []
    for e in await _old_balance_entries():
        said = _words(e.get("description"))
        near = sorted((b for b in bills if said & _words(b["customer"])), key=lambda b: (-len(said & _words(b["customer"])), abs(b["balance"] - _f(e.get("amount")))))
        out.append({"id": str(e["_id"]), "title": f"{_inr(_f(e.get('amount')))}: {e.get('description') or 'no note'}", "detail": f"Typed as a {'cash count' if e['entry_type'] == 'cash_on_hand' else 'bank balance'} on {e.get('entry_date')}",
                    "amount": _f(e.get("amount")), "day": e.get("entry_date"), "mode": "cash" if e["entry_type"] == "cash_on_hand" else "bank", "interest": "intere" in str(e.get("description")).lower() or "intre" in str(e.get("description")).lower(),
                    "suggest": [{"against": b["type"], "id": b["id"], "label": f"{b['customer']}: {_inr(b['balance'])} due"} for b in near[:4]]})
    return out


async def bank_today(db) -> List[Dict[str, Any]]:
    last = await money.latest_count(db, "bank")
    if last and not any(w in str(last.get("description") or "").lower() for w in ("received", "balance amount", "site amount")) and ist_day(last.get("entry_date")) >= (today_ist() - timedelta(days=45)).isoformat():
        return []
    return [{"id": "bank", "title": "Enter what the bank account holds today", "detail": f"The last balance typed was {_inr(_f(last.get('amount')))} on {last.get('entry_date')}" if last else "No bank balance was ever entered",
             "link": "/dashboard/credits?section=overview&enter=account_balance"}]


async def no_mode(db) -> List[Dict[str, Any]]:
    q = {"entry_type": {"$in": ["operational_expense", "marketing_expense", "partner_payment", "vendor_payment", "gst_payment", "other_payment"]}, "paid_by": {"$in": [None, "", "other"]}}
    return [{"id": str(e["_id"]), "title": f"{_inr(_f(e.get('amount')))}: {e.get('description') or money.ENTRY_LABEL.get(e['entry_type'], 'Payment')}", "detail": f"{e.get('entry_date')}, {money.ENTRY_LABEL.get(e['entry_type'], '')}"}
            async for e in db.account_entries.find(q).sort("entry_date", -1)]


async def _fix_mode(db, user, ids, body) -> int:
    mode = body.get("value")
    if mode not in ("cash", "bank", "upi", "cheque", "card", "od"):
        raise HTTPException(status_code=400, detail="Say how it was paid: cash, bank, UPI, cheque, card or the overdraft")
    if mode == "od" and not await money.open_overdrafts(db):
        raise HTTPException(status_code=400, detail="No overdraft is set up. Add it on the Loans page first")
    return (await db.account_entries.update_many({"_id": {"$in": ids}, "paid_by": {"$in": [None, "", "other"]}}, {"$set": {"paid_by": mode}})).modified_count


async def entered_twice(db) -> List[Dict[str, Any]]:
    """Payments, sales and purchases that look like one entered twice. A payment can be taken off here (it stays on the record,
    crossed out); a sale or an order is opened, because its goods have to go back as well."""
    def when(r: Dict[str, Any]) -> str:
        d = money.to_day(r["day"])
        return (d.strftime("%d %b") if d else "no date") + (f" by {r['by']}" if r.get("by") else "")

    paid_there = {str(e["_id"]) async for e in db.account_entries.find({"partner_id": {"$nin": [None, ""]}}, {"_id": 1})}       # paid on the Subcontractors page: taken off there
    out = []
    for p in await twice.among(db):
        a, b = p["first"], p["second"]
        only_open = b["id"] in paid_there
        out.append({"id": f"{b['kind']}:{b['id']}:{'' if b.get('item') is None else b['item']}", "title": f"{_inr(b['amount'])} {'from' if p['kind'] == 'in' else 'for'} {b['what']}",
                    "detail": f"Entered for {when(a)}, and again for {when(b)}." + (" Both have the same reference." if twice.ref_key(a.get("reference")) and twice.ref_key(a.get("reference")) == twice.ref_key(b.get("reference")) else ""),
                    "link": "/dashboard/partners" if only_open else b["link"], "open_only": only_open})
    for p in await twice.bills_among(db):
        a, b = p["first"], p["second"]
        if p["kind"] == "sale":
            out.append({"id": f"bill:{b['_id']}", "title": f"{b.get('invoice_number')} and {a.get('invoice_number')}: {(b.get('customer') or {}).get('name')}", "detail": f"Both {_inr(_f(b.get('grand_total')))}, billed on {a.get('sale_date')} and {b.get('sale_date')}. If it is one sale, cancel the second.",
                        "link": f"/dashboard/sales?sale={b['_id']}", "open_only": True})
        else:
            out.append({"id": f"order:{b['_id']}", "title": f"{b.get('po_number')} and {a.get('po_number')}: {b.get('supplier_name')}", "detail": f"Both {_inr(po_total(b))}, ordered on {po_day(a)} and {po_day(b)}. If it is one purchase, cancel the second.",
                        "link": f"/dashboard/purchase-inbound?tab=orders&po={b['_id']}", "open_only": True})
    return out


async def _fix_twice(db, user, ids, body) -> int:
    from money_moves import _log, void_payment
    known, n = {r["id"]: r for r in await entered_twice(db)}, 0
    for i in ids:
        row = known.get(i)
        if not row or row["open_only"]:
            continue
        kind, id_, item = i.split(":")
        if kind in ("sale", "project", "credit", "amc"):
            await void_payment(db, user, kind, id_, int(item) if item else None, "Entered twice", lambda where: True)
        else:
            e = await db.account_entries.find_one({"_id": ObjectId(id_)})
            await db.account_entries.delete_one({"_id": e["_id"]})
            await _log(db, user, "delete", "account_entry", id_, e, None, "Entered twice")
        n += 1
    return n


async def report_payments(db) -> List[Dict[str, Any]]:
    """Payments people wrote in their daily report. The report is a note: the money counts only once it is entered in Accounts."""
    since = (today_ist() - timedelta(days=120)).isoformat()
    got = [r for r in await money.receipts(db, {}, since, None)]
    out = []
    async for d in db.daily_reports.find({"date": {"$gte": since}, "payments.0": {"$exists": True}}, {"payments": 1, "date": 1, "user_name": 1}).sort("date", -1):
        for n, p in enumerate(d.get("payments") or []):
            amt = _f(p.get("amount"))
            if amt <= 0 or any(abs(r["amount"] - amt) < 1 and abs((money.days_between(r["day"], d["date"]))) <= 5 for r in got):
                continue
            out.append({"id": f"{d['_id']}:{n}", "title": f"{_inr(amt)} from {p.get('customer') or 'a customer'}", "detail": f"In {d.get('user_name')}'s report of {d['date']}, by {str(p.get('method') or '').replace('_', ' ')}",
                        "link": f"/dashboard/projects/{p['project_id']}" if p.get("project_id") else "/dashboard/credits?section=in"})
    return out


async def finished_unpaid(db) -> List[Dict[str, Any]]:
    ps = await db.projects.find({"status": "completed", "deleted_at": {"$exists": False}}, FIELDS).to_list(None)
    paid = await money.paid_by_project(db, [str(p["_id"]) for p in ps])
    return [{"id": str(p["_id"]), "title": f"{(p.get('customer') or {}).get('name')}: {_inr(project_price(p))}", "detail": f"{p.get('reference_number')} is finished, and no payment is recorded, so the whole price shows as owed",
             "link": f"/dashboard/projects/{p['_id']}"} for p in ps if project_price(p) > 0 and not sum((paid.get(str(p["_id"])) or {}).values())]


async def due_is_project(db) -> List[Dict[str, Any]]:
    """A due typed by hand for someone who also has a project here: usually the same money, listed twice."""
    bills = [d for d in await _open_bills(db)]
    projects = [p for p in await db.projects.find({"status": {"$in": list(WON)}, "deleted_at": {"$exists": False}}, FIELDS).to_list(None)]
    out = []
    for d in bills:
        if d["type"] != "credit" or d.get("from_sale"):
            continue
        near = []
        for p in projects:
            c = p.get("customer") or {}
            same_phone = money.phone_key(d["phone"]) and money.phone_key(d["phone"]) == money.phone_key(c.get("phone"))
            if same_phone or len(_words(d["customer"]) & _words(c.get("name"))) >= max(1, min(len(_words(c.get("name"))), 2)):
                near.append({"id": str(p["_id"]), "label": f"{c.get('name')}, {p.get('reference_number')}, {_inr(project_price(p))}"})
        if near:
            out.append({"id": d["id"], "title": f"{d['customer']} owes {_inr(d['balance'])}", "detail": "They also have a project here. If this is the project's money, move it there so it is counted once.", "options": near[:4]})
    return out


async def _fix_move(db, user, ids, body) -> int:
    from money_moves import move_credit_to_project
    credit = await db.customer_credits.find_one({"_id": ids[0]})
    project = await db.projects.find_one({"_id": ObjectId(str(body.get("value")))}) if ObjectId.is_valid(str(body.get("value") or "")) else None
    if not credit or not project:
        raise HTTPException(status_code=400, detail="Pick the project this due belongs to")
    await move_credit_to_project(db, user, credit, project)
    return 1


async def od_full(db) -> List[Dict[str, Any]]:
    return [{"id": x["id"], "title": f"{x['name']}. Limit {_inr(x['limit'])}", "detail": "The whole limit counts as used. Enter the balance on today's bank statement.", "link": f"/dashboard/loans?loan={x['id']}"}
            for x in await money.overdrafts(db) if not x["entered"]]


async def site_costs(db) -> List[Dict[str, Any]]:
    """Transport, labour and other running costs that name a customer with a project, but aren't entered for that project."""
    out = []
    for r in await project_costs.unlinked(db):
        e = r["entry"]
        out.append({"id": str(e["_id"]), "title": f"{_inr(_f(e.get('amount')))}: {e.get('description')}", "detail": f"{e.get('entry_date')}, {project_costs.COST_TYPES[project_costs.guess_type(e.get('description'))][0].lower()}",
                    "options": [{"id": str(p["_id"]), "label": project_costs.label(p)} for p in r["projects"]]})
    return out


async def ndcr_subsidy(db) -> List[Dict[str, Any]]:
    """NDCR panels on a project with a subsidy."""
    out = []
    for r in await serials.ndcr_on_subsidy(db):
        p = r["project"]
        out.append({"id": str(p["_id"]), "title": project_costs.label(p), "detail": f"{r['numbers']} NDCR panel{'s' if r['numbers'] != 1 else ''} at the site" if r["numbers"] else f"The quotation has {r['panel']}", "link": f"/dashboard/projects/{p['_id']}?tab=work"})
    return out


async def _fix_site_costs(db, user, ids, body) -> int:
    """`value` is the project for all of them; without it each goes to the first one suggested."""
    known, n = {r["id"]: r for r in await site_costs(db)}, 0
    for i in ids:
        row = known.get(str(i))
        want = str(body.get("value") or "") or (row["options"][0]["id"] if row else "")
        p = await db.projects.find_one({"_id": ObjectId(want)}, {"location_id": 1}) if row and ObjectId.is_valid(want) else None
        e = await db.account_entries.find_one({"_id": i}) if p else None
        if not e:
            continue
        await db.account_entries.update_one({"_id": i}, {"$set": {"project_id": want, "cost_type": project_costs.guess_type(e.get("description")), **({"location_id": p["location_id"]} if p.get("location_id") else {}), "updated_at": now_iso()}})
        n += 1
    return n


# ───────────── costs and purchases ─────────────
async def cost_gst(db) -> List[Dict[str, Any]]:
    """Stock items whose cost was typed from the bill's total. Quotations then add GST on top of GST, and sales show a loss."""
    items = {str(i["_id"]): i for i in await db.inventory_items.find({"unit_price": {"$gt": 0}, "gst_percentage": {"$gt": 0}}).to_list(None)}
    pos = await db.purchase_orders.find({}).to_list(None)
    by = {str(p["_id"]): p for p in pos}
    twin = {mine: by[o] for o, mine in pair_duplicates(pos).items() if o in by}
    out: Dict[str, Dict[str, Any]] = {}
    for po in sorted(pos, key=po_day):
        if po.get("source") == "odoo" or not is_placed(po):
            continue
        for ln in po.get("items") or []:
            it = items.get(str(ln.get("inventory_item_id") or ""))
            if not it or ln.get("gst_pct") is not None or abs(_f(ln.get("unit_price")) - _f(it.get("unit_price"))) > 0.01:
                continue
            cost, pct = _f(it["unit_price"]), _f(it["gst_percentage"])
            net = cost / (1 + pct / 100)
            other = twin.get(str(po["_id"]))
            proof = other and any(abs(line_amounts(x)["net"] / (_f(x.get("qty") or x.get("quantity")) or 1) - net) < max(net * 0.002, 0.5) for x in other.get("items") or [])
            whole = abs(net - round(net)) < 0.02
            sale = sell_price(it)
            out[str(it["_id"])] = {"id": str(it["_id"]), "title": f"{it.get('name')}. Cost {_inr(cost)}", "sure": bool(proof), "likely": bool(proof or whole), "gst_pct": pct, "cost": cost, "new_cost": round(net, 2), "sells_at": sale,
                                   "margin_pct": _f(it.get("margin_pct")), "new_margin_pct": round((sale / net - 1) * 100, 2) if net else 0,
                                   "detail": (f"{po.get('po_number')} is {other.get('po_number')} in Odoo, where it is {_inr(round(net, 2))} + {pct:g}% GST" if proof else
                                              f"Same as the price typed on {po.get('po_number')}, which has no GST rate" + (f". Without {pct:g}% GST it is exactly {_inr(round(net, 2))}" if whole else ". Check the bill"))}
    return sorted(out.values(), key=lambda r: (not r["sure"], not r["likely"], -r["cost"]))


async def _fix_cost_gst(db, user, ids, body) -> int:
    """The cost loses its GST. The selling price stays (the margin % is worked out again) unless `value` is "margin"."""
    from sales import _compute_line
    n = 0
    for item in await db.inventory_items.find({"_id": {"$in": ids}}).to_list(None):
        cost, pct = _f(item.get("unit_price")), _f(item.get("gst_percentage"))
        if cost <= 0 or pct <= 0:
            continue
        net = round(cost / (1 + pct / 100), 2)
        upd = {"unit_price": net, "updated_at": now_iso(), "cost_gst_removed": True}
        if body.get("value") != "margin":
            upd["margin_pct"] = round((sell_price(item) / net - 1) * 100, 4)
        r = await db.inventory_items.update_one({"_id": item["_id"], "unit_price": item["unit_price"]}, {"$set": upd})
        if not r.matched_count:
            continue
        iid = str(item["_id"])
        await db.price_history.insert_one({"cat": "pricelist", "product_id": iid, "item_name": item.get("name"), "action": "gst_taken_off_cost", "old_price": cost, "new_price": net, "note": f"{pct:g}% GST taken off the cost",
                                           "changed_by": user.get("name"), "changed_at": now_iso()})
        async for s in db.sales.find({"source": {"$ne": "odoo"}, "lines": {"$elemMatch": {"inventory_item_id": iid, "cost_price": item["unit_price"]}}}):
            lines = [_compute_line({**ln, "cost_price": net}) if str(ln.get("inventory_item_id")) == iid and abs(_f(ln.get("cost_price")) - cost) < 0.01 else ln for ln in s["lines"]]
            await db.sales.update_one({"_id": s["_id"]}, {"$set": {"lines": lines}})
        n += 1
    return n


async def no_cost(db) -> List[Dict[str, Any]]:
    """Items that are in stock or were sold, with no cost: their profit can't be worked out and stock value leaves them out."""
    sold: Dict[str, float] = defaultdict(float)
    async for s in db.sales.find({"status": {"$nin": ["cancelled", "returned"]}}, {"lines.inventory_item_id": 1, "lines.quantity": 1, "lines.cost_price": 1}):
        for ln in s.get("lines") or []:
            if ln.get("inventory_item_id") and not _f(ln.get("cost_price")):
                sold[str(ln["inventory_item_id"])] += _f(ln.get("quantity"))
    out = []
    async for i in db.inventory_items.find({"unit_price": {"$in": [0, None, 0.0]}, "active": {"$ne": False}}):
        if is_stock_item(i) and (_f(i.get("quantity")) > 0 or sold.get(str(i["_id"]))):
            parts = [f"{_f(i.get('quantity')):g} in stock"] + ([f"{sold[str(i['_id'])]:g} sold without a cost"] if sold.get(str(i["_id"])) else [])
            out.append({"id": str(i["_id"]), "title": i.get("name"), "detail": ", ".join(parts), "gst_pct": _f(i.get("gst_percentage"))})
    return out


async def _fix_no_cost(db, user, ids, body) -> int:
    from routes.inventory import change_item
    from models import InventoryItemUpdate
    from sales import backfill_missing_costs
    cost = _f(body.get("value"))
    if not 0 < cost <= 1e8:
        raise HTTPException(status_code=400, detail="Enter what one costs before GST")
    await change_item(user, str(ids[0]), InventoryItemUpdate(unit_price=cost))
    await backfill_missing_costs(db)
    return 1


async def below_cost(db) -> List[Dict[str, Any]]:
    """A negative margin: every quotation and sale of the item loses money. Costs that simply have GST in them are listed under
    cost_gst, where taking it off puts the margin right too."""
    known = {r["id"] for r in await cost_gst(db) if r["likely"]}
    return [{"id": str(i["_id"]), "title": i.get("name"), "detail": f"Costs {_inr(_f(i.get('unit_price')))}, sells for {_inr(sell_price(i))} before GST", "link": f"/dashboard/inventory?item={i['_id']}"}
            async for i in db.inventory_items.find({"margin_pct": {"$lt": 0}, "unit_price": {"$gt": 0}, "active": {"$ne": False}}).sort("name", 1) if str(i["_id"]) not in known]


async def same_purchase(db) -> List[Dict[str, Any]]:
    pos = await db.purchase_orders.find({}).to_list(None)
    by = {str(p["_id"]): p for p in pos}
    out = []
    for o, mine in pair_duplicates(pos).items():
        a, b = by.get(mine), by.get(o)
        if a and b and str(a.get("same_as_po_id") or "") != o:
            out.append({"id": mine, "odoo_id": o, "title": f"{a.get('po_number')} and {b.get('po_number')}: {a.get('supplier_name')}", "detail": f"{_inr(po_total(a))} here on {po_day(a)}, {_inr(po_total(b))} in Odoo on {po_day(b)}. Counted once for now."})
    return out


async def _fix_same(db, user, ids, body) -> int:
    pairs = {r["id"]: r["odoo_id"] for r in await same_purchase(db)}
    n = 0
    for i in ids:
        if str(i) in pairs:
            await db.purchase_orders.update_one({"_id": i}, {"$set": {"same_as_po_id": pairs[str(i)]}})
            n += 1
    return n


async def _ok_same(db, user, id_) -> None:
    pairs = {r["id"]: r["odoo_id"] for r in await same_purchase(db)}
    if id_ in pairs:
        await db.purchase_orders.update_one({"_id": ObjectId(id_)}, {"$addToSet": {"not_same_as": pairs[id_]}})


# ───────────── projects, stock, people ─────────────
async def project_price_missing(db) -> List[Dict[str, Any]]:
    out = []
    async for p in db.projects.find({"status": {"$in": list(WON)}, "deleted_at": {"$exists": False}}, {**FIELDS}):
        why = price_problems(p)
        if why:
            out.append({"id": str(p["_id"]), "title": f"{(p.get('customer') or {}).get('name')}: {p.get('reference_number')}", "detail": ", ".join(why), "link": f"/dashboard/projects/{p['_id']}"})
    return out


async def project_size_missing(db) -> List[Dict[str, Any]]:
    return [{"id": str(p["_id"]), "title": f"{(p.get('customer') or {}).get('name')}: {p.get('reference_number')}", "detail": "No system size, so its kW is missing from the reports", "link": f"/dashboard/projects/{p['_id']}"}
            async for p in db.projects.find({"status": {"$in": list(WON)}, "deleted_at": {"$exists": False}}, FIELDS) if project_kw(p) <= 0]


async def same_item(db) -> List[Dict[str, Any]]:
    """An item of ours and the one the Odoo sync made for the same thing."""
    out = []
    for r in await odoo_items.twice(db):
        i, best = r["item"], r["near"][0][1]
        busy = await odoo_items.used_here(db, r["id"])
        count = lambda x: f"{_f(x.get('quantity')):g} in stock"  # noqa: E731
        out.append({"id": r["id"], "title": f"{i.get('name')} ({i.get('sku_code')})", "detail": f"From Odoo, {count(i)}. Ours: {best.get('name')}, {count(best)}" + (". People have worked with both, so one has to be cleared by hand" if busy else ""),
                    "options": odoo_items.options(r), **({"open_only": True, "link": "/dashboard/inventory"} if busy else {})})
    return out


async def _fix_same_item(db, user, ids, body) -> int:
    known, n = {r["id"]: odoo_items.options(r) for r in await odoo_items.twice(db)}, 0
    for i in map(str, ids):
        want = str(body.get("value") or "") or (known[i][0]["id"] if i in known else "")
        if i in known and any(o["id"] == want for o in known[i]):
            n += await odoo_items.join(db, user, i, want)
    return n


async def category(db) -> List[Dict[str, Any]]:
    out = []
    async for i in db.inventory_items.find({"active": {"$ne": False}}, {"name": 1, "category": 1}):
        want = categories.guess(i.get("name"))
        if want and i.get("category") in ("other", "", None):
            out.append({"id": str(i["_id"]), "title": i.get("name"), "detail": f"Looks like {want.replace('_', ' ')}", "value": want})
    return out


async def _fix_category(db, user, ids, body) -> int:
    want = {r["id"]: r["value"] for r in await category(db)}
    n = 0
    for i in ids:
        if str(i) in want:
            n += (await db.inventory_items.update_one({"_id": i}, {"$set": {"category": want[str(i)], "updated_at": now_iso()}})).modified_count
    return n


async def low_level(db) -> List[Dict[str, Any]]:
    return [{"id": str(i["_id"]), "title": i.get("name"), "detail": f"{_f(i.get('quantity')):g} in stock, warns at 10"} async for i in
            db.inventory_items.find({"reorder_level": OLD_LEVEL, "quantity": {"$lte": OLD_LEVEL}, "active": {"$ne": False}}, {"name": 1, "quantity": 1, "category": 1, "is_service": 1}).sort("name", 1) if is_stock_item(i)]


async def _fix_level(db, user, ids, body) -> int:
    level = _f(body.get("value"))
    if not 0 <= level <= 1e6:
        raise HTTPException(status_code=400, detail="Enter the number to warn at, or 0 for no warning")
    return (await db.inventory_items.update_many({"_id": {"$in": ids}}, {"$set": {"reorder_level": level, "updated_at": now_iso()}})).modified_count


async def same_person(db) -> List[Dict[str, Any]]:
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    async for u in db.users.find({"active": {"$ne": False}, "role": {"$ne": "customer"}}, {"name": 1, "email": 1, "role": 1}):
        name = person_key(u.get("name"))
        groups[person_key(str(u.get("email") or "").split("@")[0]) if "@" in str(u.get("name")) else name].append(u)
    return [{"id": str(us[0]["_id"]), "title": " and ".join(str(u.get("email")) for u in us), "detail": f"{us[0].get('name')} seems to have {len(us)} logins. Keep one and switch the other off, so their work isn't split.", "link": "/dashboard/users"}
            for k, us in groups.items() if k and len(us) > 1]


async def company_details(db) -> List[Dict[str, Any]]:
    """The GSTIN and PAN printed on invoices and quotations."""
    out = []
    async for c in db.company_profiles.find({}, {"company_name": 1, "gst_number": 1, "pan_number": 1}):
        inside = pan_of(c.get("gst_number"))
        why = "The GSTIN is missing or mistyped, and every GST invoice prints it" if not inside else pan_problem(c.get("pan_number"), c.get("gst_number"))
        if why:
            out.append({"id": str(c["_id"]), "title": c.get("company_name") or "Company", "detail": why + (f". The right one is inside the GSTIN: {inside}" if inside else ""), "value": inside, "link": "/dashboard/company-profile"})
    return out


async def _fix_company(db, user, ids, body) -> int:
    n = 0
    for r in await company_details(db):
        if r["value"] and ObjectId(r["id"]) in ids:
            n += (await db.company_profiles.update_one({"_id": ObjectId(r["id"])}, {"$set": {"pan_number": r["value"], "updated_at": now_iso()}})).modified_count
    if not n:
        raise HTTPException(status_code=400, detail="Correct the GSTIN on the Company profile page first")
    return n


# ───────────── the list ─────────────
class Check:
    def __init__(self, key: str, group: str, title: str, why: str, find: Callable[[Any], Awaitable[List[Dict[str, Any]]]], fix: Optional[Callable] = None, action: Optional[Dict[str, Any]] = None, ok: Optional[Callable] = None,
                 plain_ids: bool = False):
        self.key, self.group, self.title, self.why, self.find, self.fix, self.action, self.ok = key, group, title, why, find, fix, action, ok
        self.plain_ids = plain_ids          # its rows aren't one record each, so `fix` gets their ids as they are


CHECKS = [
    Check("old_receipts", "money", "Money received, typed as a balance", "It set the bank or cash balance instead of being added to it, and the customer still shows as owing it.", old_receipts, action={"kind": "receipt", "label": "Record as received"}),
    Check("bank_today", "money", "Bank balance", "Enter it once from your bank app. After that it follows every receipt and payment by itself.", bank_today),
    Check("entered_twice", "money", "Looks entered twice", "The same customer or supplier, the same amount, a few days apart. Take the second one off, or say it is another one.", entered_twice, _fix_twice,
          {"kind": "button", "label": "Take the second off"}, plain_ids=True),
    Check("no_mode", "money", "Payments that don't say how they were paid", "Cash in hand and the bank balance leave these out.", no_mode, _fix_mode,
          {"kind": "choose", "label": "Paid by", "choices": [["cash", "Cash"], ["bank", "Bank transfer"], ["upi", "UPI"], ["cheque", "Cheque"], ["card", "Card"], ["od", "Overdraft account"]], "all": True}),
    Check("finished_unpaid", "money", "Finished projects with no payment", "Record what the customer paid, and the rest shows as due.", finished_unpaid),
    Check("due_is_project", "money", "A due and a project for the same customer", "If it is the same money it is counted twice in what customers owe.", due_is_project, _fix_move, {"kind": "option", "label": "Move to this project"}),
    Check("report_payments", "money", "Payments written only in a daily report", "A daily report is a note. The money counts once it is entered in Accounts or on the project.", report_payments),
    Check("od_full", "money", "Overdraft counted as fully used", "Loans show the whole limit as owed.", od_full),
    Check("site_costs", "projects", "Site costs that aren't on their project", "Transport and labour count in a project's real profit only when they are entered for it.", site_costs, _fix_site_costs, {"kind": "option", "label": "Put on this project", "all": True}),
    Check("cost_gst", "costs", "Item costs that include GST", "Quotations add GST again on top, and sales show a loss that isn't there.", cost_gst, _fix_cost_gst, {"kind": "cost", "label": "Take GST off", "all": True}),
    Check("no_cost", "costs", "Items without a cost", "Their profit and stock value can't be worked out. Older sales of the item get this cost too.", no_cost, _fix_no_cost, {"kind": "amount", "label": "Save cost", "hint": "Cost of one, before GST"}),
    Check("below_cost", "costs", "Items that sell for less than they cost", "Their margin is below zero, so every sale of them loses money. Correct the cost or the margin.", below_cost),
    Check("same_purchase", "costs", "The same purchase here and in Odoo", "Spending would count it twice.", same_purchase, _fix_same, {"kind": "button", "label": "Same purchase", "all": True}, _ok_same),
    Check("gst_item_rate", "gst", "Items without a GST rate", "Quotations and bills can't work out the tax on them.", gst_check.item_rate, gst_check.fix_rate, {"kind": "option", "label": "Set the rate", "many": "Set the usual rates", "all": True}),
    Check("gst_item_old", "gst", "Items at a rate that isn't there any more", "12% and 28% ended on 22 September 2025. Bills made with them are wrong.", gst_check.item_rate_old, gst_check.fix_rate, {"kind": "option", "label": "Set the rate", "many": "Set the usual rates", "all": True}),
    Check("gst_item_code", "gst", "Rates that don't fit the HSN code", "One of the two is probably wrong. Ask the accountant when you aren't sure.", gst_check.item_rate_code, gst_check.fix_rate, {"kind": "option", "label": "Set the rate"}),
    Check("gst_item_hsn", "gst", "Items without a proper HSN code", "Bills to a business must print it.", gst_check.item_hsn, gst_check.fix_hsn, {"kind": "option", "label": "Use this code", "many": "Use the codes suggested", "all": True}),
    Check("gst_purchases", "gst", "Purchases whose GST can't be claimed", "They have no GST rate, or one that has ended.", gst_check.purchases),
    Check("gst_bills", "gst", "Bills with something wrong in the tax", "A line without GST, a rate that has ended, or CGST and SGST where IGST belongs.", gst_check.bills),
    Check("gst_numbers", "gst", "GSTINs that are missing or mistyped", "Input credit is lost when the number on a bill is wrong.", gst_check.gstins),
    Check("gst_odoo", "gst", "Bills in Odoo without GST", "They are matched here as they are, so correct them in Odoo.", gst_check.in_odoo),
    Check("project_price", "projects", "Won projects without a full price or GST", "Their GST invoice can't be made and the sales figures are too low.", project_price_missing),
    Check("ndcr_subsidy", "projects", "NDCR panels where a subsidy was promised", "PM Surya Ghar and PM-KUSUM pay only for DCR panels. Mark the panels right, or take the subsidy out.", ndcr_subsidy),
    Check("project_size", "projects", "Won projects without a system size", "The kW figures leave them out.", project_size_missing),
    Check("same_item", "stock", "The same item, ours and Odoo’s", "Its stock, cost and sales are split over two. Joined, ours stays with its stock and cost, and Odoo’s orders point to it.", same_item, _fix_same_item, {"kind": "option", "label": "It is this one"}),
    Check("category", "stock", "Items without a proper category", "The calculator and kits look for panels, inverters and batteries in their own category.", category, _fix_category, {"kind": "button", "label": "Move", "all": True}),
    Check("low_level", "stock", "Low-stock warnings still at the old 10", "Every new item used to warn at 10, so real shortages were hard to see.", low_level, _fix_level, {"kind": "number", "label": "Set", "hint": "Warn at (0 = never)", "all": True}),
    Check("no_branch", "company", "Records without a branch", "Branch profit leaves them out. What every branch shares can stay without one: tap “It’s right”.", branch_profit.without_branch, branch_profit.give_branch, {"kind": "option", "label": "Give this branch", "many": "Give the branches suggested", "all": True}, plain_ids=True),
    Check("company", "company", "Company details", "These are printed on every invoice and quotation.", company_details, _fix_company, {"kind": "button", "label": "Use the PAN in the GSTIN"}),
    Check("same_person", "people", "One person, two logins", "Their sales, reports and attendance are split.", same_person),
]
BY_KEY = {c.key: c for c in CHECKS}


async def hidden(db) -> Dict[str, set]:
    out: Dict[str, set] = defaultdict(set)
    async for d in db.data_check_ok.find({}, {"check": 1, "id": 1}):
        out[d["check"]].add(str(d["id"]))
    return out


async def run(db) -> Dict[str, Any]:
    seen, out, has_od = await hidden(db), [], bool(await money.open_overdrafts(db))
    for c in CHECKS:
        rows = [r for r in await c.find(db) if str(r["id"]) not in seen[c.key]]
        action = c.action if has_od or not (c.action or {}).get("choices") else {**c.action, "choices": [x for x in c.action["choices"] if x[0] != "od"]}
        out.append({"key": c.key, "group": c.group, "title": c.title, "why": c.why, "action": action, "count": len(rows), "rows": rows[:300]})
    return {"checks": out, "total": sum(c["count"] for c in out), "checked_at": now_iso()}


async def fix(db, user: Dict[str, Any], key: str, body: Dict[str, Any]) -> int:
    c = BY_KEY.get(key)
    if not c or not c.fix:
        raise HTTPException(status_code=404, detail="Nothing to correct here by itself")
    ids = [str(i) for i in body.get("ids") or []] if c.plain_ids else [ObjectId(str(i)) for i in body.get("ids") or [] if ObjectId.is_valid(str(i))]
    if not ids:
        raise HTTPException(status_code=400, detail="Pick at least one row")
    return await c.fix(db, user, ids, body)
