"""Serial numbers: every panel, inverter and battery from the supplier's bill to the roof it ends up on, and its warranty claims.

One record per piece in `serials`. `at` says where it is: store, project, sale (sold to a customer), brand (gone back for good),
replaced (another piece took its place), gone (lost, broken, scrapped). "Installed" isn't stored: it is a piece at a finished project,
and its warranty starts on that day. The count in stock isn't touched here; receipts, deliveries and sales change that.

DCR / NDCR is said on the stock item (or its name says it). A subsidy is paid only for DCR panels, so an NDCR one on a subsidy
project is pointed out wherever it turns up.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple

from bson import ObjectId
from fastapi import HTTPException

import categories
from business_numbers import sale_day
from buying import pair_duplicates, po_day
from dates import add_months, days_between, ist_day, now_iso, to_day, today_ist
from project_items import quoted_items
from project_numbers import _f, installed_day, project_subsidy
from quick_calc import looks_non_dcr

KINDS = {"solar_panels": "panel", "inverters": "inverter", "batteries": "battery"}
KIND_LABEL = {"panel": "Panels", "inverter": "Inverters", "battery": "Batteries", "other": "Other"}
AT_LABEL = {"store": "In the store", "project": "At the site", "sale": "Sold", "brand": "Went back to the brand", "replaced": "Replaced", "gone": "Lost or scrapped"}
PLACES = {"po": ("purchase_orders", "po_id"), "delivery": ("deliveries", "delivery_id"), "sale": ("sales", "sale_id"), "project": ("projects", "project_id"), "store": (None, None)}
LOOK_BACK = 90          # how far back receipts, deliveries and sales without numbers are listed
SOON = 60               # a warranty that ends within so many days


# ───────────── reading what was typed or scanned ─────────────
def key(serial: Any) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(serial or "").upper())


def clean(raw: Any) -> Tuple[List[str], List[Dict[str, str]], int]:
    """(numbers, [{serial, why}] that can't be one, how many were there twice). A list, or text with one number after another."""
    words = raw if isinstance(raw, list) else re.split(r"[\s,;|]+", str(raw or ""))
    good, bad, seen, twice = [], [], set(), 0
    for w in words:
        s = str(w or "").strip().upper().strip(".:'\"")
        k = key(s)
        if not k:
            continue
        if k in seen:
            twice += 1
            continue
        seen.add(k)
        if not 5 <= len(k) <= 40 or sum(c.isdigit() for c in k) < 3:
            bad.append({"serial": s[:60], "why": "doesn’t look like a serial number"})
        else:
            good.append(s[:60])
    return good, bad, twice


def kind_of(item: Dict[str, Any], name: Any = "") -> Optional[str]:
    """panel, inverter or battery; None for everything else (cables have no serial number)."""
    cat = item.get("category") if item else None
    return KINDS.get(categories.canonical(cat)) if cat else KINDS.get(categories.guess(name or (item or {}).get("name")) or "")


def dcr_of(item: Optional[Dict[str, Any]]) -> Optional[bool]:
    """True = DCR, False = NDCR, None = nobody said."""
    if not item:
        return None
    flag = (item.get("specs") or {}).get("is_dcr")
    if flag in (True, "true", "yes", "Yes", 1):
        return True
    if looks_non_dcr(item):
        return False
    return True if re.search(r"\bdcr\b", str(item.get("name") or ""), re.I) else None


def _years(item: Optional[Dict[str, Any]], what: str = "warranty_years") -> Optional[float]:
    v = _f(((item or {}).get("specs") or {}).get(what))
    return v if v > 0 else None


def wants_dcr(project: Optional[Dict[str, Any]]) -> bool:
    return bool(project) and project_subsidy(project) > 0


# ───────────── the pieces a receipt, delivery, sale or project should have numbers for ─────────────
def _lines_of(place: str, doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    if place == "po":
        return [{"item_id": i.get("inventory_item_id"), "name": i.get("name"), "qty": _f(i.get("received_qty")) or _f(i.get("qty_received")) or (_f(i.get("qty")) if doc.get("status") == "completed" else 0)} for i in doc.get("items") or [] if not i.get("service")]
    if place == "delivery":
        return [{"item_id": i.get("inventory_item_id"), "name": i.get("name"), "qty": _f(i.get("qty"))} for i in doc.get("items") or []] if doc.get("status") != "cancelled" else []
    if place == "sale":
        return [{"item_id": i.get("inventory_item_id"), "name": i.get("name"), "qty": _f(i.get("quantity"))} for i in doc.get("lines") or []] if doc.get("status") not in ("cancelled", "returned") else []
    return []


async def _items(db, ids: Iterable[Any]) -> Dict[str, Dict[str, Any]]:
    ids = [ObjectId(str(i)) for i in set(ids) if i and ObjectId.is_valid(str(i))]
    return {str(i["_id"]): i async for i in db.inventory_items.find({"_id": {"$in": ids}}, {"name": 1, "category": 1, "specs": 1, "sku_code": 1, "quantity": 1})} if ids else {}


async def lines(db, place: str, doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    """[{item_id, name, kind, dcr, qty, have}] — only panels, inverters and batteries. For a project, what its quotation needs."""
    raw = [{"item_id": i["inventory_item_id"], "name": i["name"], "qty": i["qty"]} for i in await quoted_items(db, doc)] if place == "project" else _lines_of(place, doc)
    stock = await _items(db, [x["item_id"] for x in raw])
    out: Dict[str, Dict[str, Any]] = {}
    for x in raw:
        item = stock.get(str(x["item_id"] or ""))
        kind = kind_of(item or {}, x["name"])
        if not kind or x["qty"] <= 0:
            continue
        k = str(x["item_id"]) if item else f"name:{' '.join(str(x['name'] or '').lower().split())}"
        row = out.setdefault(k, {"key": k, "item_id": str(x["item_id"]) if item else None, "name": (item or {}).get("name") or x["name"], "kind": kind, "dcr": dcr_of(item or {"name": x["name"]}) if kind == "panel" else None, "qty": 0.0, "have": 0})
        row["qty"] = round(row["qty"] + x["qty"], 3)
    return list(out.values())


def _is(line: Dict[str, Any], s: Dict[str, Any]) -> bool:
    return s.get("item_id") == line["item_id"] if line["item_id"] and s.get("item_id") else " ".join(str(s.get("item_name") or "").lower().split()) == " ".join(str(line["name"] or "").lower().split())


async def at_place(db, place: str, ref: str) -> List[Dict[str, Any]]:
    """The numbers entered there. For a purchase: what came with it, wherever it is now."""
    q = {PLACES[place][1]: ref} if place != "project" else {"project_id": ref, "at": "project"}
    return await db.serials.find(q).sort([("item_name", 1), ("serial", 1)]).to_list(5000)


# ───────────── entering them ─────────────
def _note(user: Dict[str, Any], what: str, now: str) -> Dict[str, Any]:
    return {"at": now, "by": user.get("name") or "", "what": what[:300]}


async def _who(db, s: Dict[str, Any]) -> str:
    """Where a piece is, in words for a message."""
    row = (await view(db, [s]))[0]
    return f"{row['state'][0].lower()}{row['state'][1:]}" + (f": {row['where']}" if row["where"] else "")


async def enter(db, user: Dict[str, Any], raw: Any, place: str, doc: Optional[Dict[str, Any]], line: Dict[str, Any], dcr: Optional[bool] = None) -> Dict[str, Any]:
    """Numbers for one item: `line` = {item_id, name, kind, qty?}, `doc` = the purchase, delivery, sale or project (None = just in the
    store). New ones are added, ones in the store move there, anything that can't be right is told and left alone."""
    good, problems, twice = clean(raw)
    if not good and not problems:
        raise HTTPException(status_code=400, detail="Type, paste or scan the serial numbers")
    ref = str(doc["_id"]) if doc else None
    project = doc if place == "project" else None
    if place == "delivery" and ObjectId.is_valid(str(doc.get("project_id") or "")):
        project = await db.projects.find_one({"_id": ObjectId(str(doc["project_id"]))})
    known = {s["key"]: s async for s in db.serials.find({"key": {"$in": [key(s) for s in good]}})}
    here = await at_place(db, place, ref) if doc else []
    mine = {s["key"] for s in here}
    item = (await _items(db, [line.get("item_id")])).get(str(line.get("item_id") or ""))
    if place in ("po", "delivery", "sale"):
        room = int(line["qty"] - sum(1 for s in here if _is(line, s)))
        more = sum(1 for s in good if key(s) not in mine)
        if more > room:
            raise HTTPException(status_code=400, detail=f"{line['name']}: there are {line['qty']:g}" + (f" and {line['qty'] - room:g} have a number already" if room < line["qty"] else "") + f", so {max(room, 0)} more fit{'s' if room == 1 else ''}. You gave {more}.")
    now, today = now_iso(), today_ist().isoformat()
    out_on = {"delivery": lambda: ist_day(doc.get("dispatch_date") or doc.get("created_at")), "sale": lambda: sale_day(doc), "project": lambda: installed_day(doc) or None}.get(place, lambda: None)()
    kind = line.get("kind") or kind_of(item or {}, line.get("name")) or "other"
    says = dcr if dcr is not None else dcr_of(item or {"name": line.get("name")})
    words = {"po": lambda: f"Came from {doc.get('supplier_name') or 'the supplier'}, {doc.get('po_number') or ''}".strip(", "), "store": lambda: "Added to the store", "sale": lambda: f"Sold to {(doc.get('customer') or {}).get('name') or 'a customer'}, {doc.get('invoice_number') or ''}".strip(", "),
             "delivery": lambda: f"Sent to {doc.get('customer_name') or 'the site'}, {doc.get('number') or ''}".strip(", "), "project": lambda: f"At {(doc.get('customer') or {}).get('name') or 'the site'}, {doc.get('reference_number') or ''}".strip(", ")}[place]()
    to = {"po": {"at": "store", "po_id": ref, "supplier": (doc or {}).get("supplier_name"), "in_on": ist_day(((doc or {}).get("receipts") or [{}])[-1].get("at") or (doc or {}).get("completed_at")) or po_day(doc or {}) or today}, "store": {"at": "store", "in_on": today},
          "delivery": {"at": "project" if project else "sale", "project_id": str(project["_id"]) if project else None, "delivery_id": ref, "out_on": out_on, "customer": None if project else (doc or {}).get("customer_name")},
          "sale": {"at": "sale", "sale_id": ref, "out_on": out_on}, "project": {"at": "project", "project_id": ref, "out_on": out_on}}[place]
    where = (doc or {}).get("location_id") or (item or {}).get("location_id") or user.get("default_location_id") or None
    saved, moved, same, docs, ndcr = 0, 0, 0, [], False
    for s in good:
        old = known.get(key(s))
        if not old:
            docs.append({"serial": s, "key": key(s), "kind": kind, "item_id": line.get("item_id"), "item_name": (item or {}).get("name") or line.get("name"), "dcr": says if kind == "panel" else None, "project_id": None, "sale_id": None, "delivery_id": None, "po_id": None,
                         "warranty_years": _years(item), "power_years": _years(item, "power_warranty_years"), "location_id": where, **to, "history": [_note(user, words, now)], "created_at": now, "created_by": user.get("name"), "updated_at": now})
            ndcr = ndcr or kind == "panel" and says is False
            saved += 1
            continue
        if old["key"] in mine:
            same += 1
            continue
        if old.get("item_id") and line.get("item_id") and old["item_id"] != line["item_id"]:
            problems.append({"serial": s, "why": f"is a {old.get('item_name')}"})
        elif place == "po" and old["at"] == "store" and not old.get("po_id"):          # typed into the store first, and now its purchase is known
            await db.serials.update_one({"_id": old["_id"]}, {"$set": {"po_id": ref, "supplier": to["supplier"], "in_on": to["in_on"], "updated_at": now}, "$push": {"history": _note(user, words, now)}})
            moved += 1
        elif place in ("po", "store") or old["at"] != "store" and not (place == "delivery" and project and old["at"] == "project" and old.get("project_id") == str(project["_id"]) and not old.get("delivery_id")):
            problems.append({"serial": s, "why": f"is already {await _who(db, old)}"})
        elif old.get("claim"):
            problems.append({"serial": s, "why": "has a warranty claim open"})
        else:
            r = await db.serials.update_one({"_id": old["_id"], "at": old["at"], "updated_at": old.get("updated_at")}, {"$set": {**to, "location_id": where or old.get("location_id"), "updated_at": now}, "$push": {"history": _note(user, words, now)}})
            moved += r.modified_count
            ndcr = ndcr or old.get("dcr") is False
            if not r.modified_count:
                problems.append({"serial": s, "why": "was just moved by someone else. Look it up again"})
    if docs:
        await db.serials.insert_many(docs)
    warnings = [f"These are NDCR panels, and {(project.get('customer') or {}).get('name') or 'this customer'} is getting a subsidy. It is paid only for DCR panels."] if ndcr and wants_dcr(project) else []
    return {"saved": saved, "moved": moved, "same": same, "twice": twice, "problems": problems, "warnings": warnings}


# ───────────── when goods come back ─────────────
async def back(db, user: Dict[str, Any], field: str, ref: str, why: str) -> int:
    """A delivery or a sale was undone: its pieces are in the store again."""
    now = now_iso()
    r = await db.serials.update_many({field: ref, "at": {"$in": ["project", "sale"]}}, {"$set": {"at": "store", "project_id": None, "sale_id": None, "delivery_id": None, "customer": None, "out_on": None, "updated_at": now}, "$push": {"history": _note(user, why, now)}})
    return r.modified_count


async def sale_undone(db, user: Dict[str, Any], sale_id: str) -> None:
    """Goods of a sale came back. The pieces of an item that came back whole are in the store again; which of them came when only
    some did is for a person to say."""
    s = await db.sales.find_one({"_id": ObjectId(sale_id)}, {"lines": 1, "status": 1, "invoice_number": 1})
    left = {str(x.get("inventory_item_id") or x.get("name")) for x in (s or {}).get("lines") or [] if _f(x.get("quantity")) > 0} if s and s.get("status") not in ("cancelled", "returned") else set()
    now = now_iso()
    async for p in db.serials.find({"sale_id": sale_id, "at": "sale"}, {"item_id": 1, "item_name": 1}):
        if str(p.get("item_id") or p.get("item_name")) not in left:
            await db.serials.update_one({"_id": p["_id"], "at": "sale"}, {"$set": {"at": "store", "sale_id": None, "delivery_id": None, "customer": None, "out_on": None, "updated_at": now}, "$push": {"history": _note(user, f"Came back from {(s or {}).get('invoice_number') or 'the customer'}", now)}})


async def unreceive(db, user: Dict[str, Any], po_id: str, why: str) -> int:
    """A receipt was reversed: the pieces still in the store went back to the supplier."""
    now = now_iso()
    r = await db.serials.update_many({"po_id": po_id, "at": "store"}, {"$set": {"at": "brand", "updated_at": now}, "$push": {"history": _note(user, why, now)}})
    return r.modified_count


async def free(db, serial: Any) -> str:
    """A number for one new piece, refused when it isn't one or is known already."""
    good, bad, _ = clean([serial])
    if not good:
        raise HTTPException(status_code=400, detail=f"“{str(serial)[:40]}” {bad[0]['why'] if bad else 'is empty'}")
    old = await db.serials.find_one({"key": key(good[0])})
    if old:
        raise HTTPException(status_code=409, detail=f"{good[0]} is already {await _who(db, old)}")
    return good[0]


async def settled(db, user: Dict[str, Any], ret: Dict[str, Any], outcome: str, new_serial: Optional[str] = None) -> None:
    """What came of a warranty claim (a brand return with a serial number): the piece is replaced, back, or gone for good."""
    s = await db.serials.find_one({"_id": ObjectId(ret["serial_id"])}) if ObjectId.is_valid(str(ret.get("serial_id") or "")) else None
    if not s:
        return
    now, done = now_iso(), {"claim": None, "updated_at": now_iso()}
    claims = {"claims": {**(s.get("claim") or {}), "settled_on": today_ist().isoformat(), "outcome": outcome}}
    if outcome == "replaced":
        note = _note(user, f"Replaced by the brand{f' with {new_serial}' if new_serial else ''}", now)
        await db.serials.update_one({"_id": s["_id"]}, {"$set": {**done, "at": "replaced", "replaced_by": new_serial or None}, "$push": {"history": note, **claims}})
        if new_serial:          # it takes the old one's place, and the rest of its warranty
            keep = {k: s.get(k) for k in ("kind", "item_id", "item_name", "dcr", "at", "project_id", "sale_id", "delivery_id", "customer", "out_on", "location_id", "warranty_years", "power_years", "supplier")}
            await db.serials.insert_one({**keep, "serial": new_serial, "key": key(new_serial), "po_id": None, "in_on": today_ist().isoformat(), "replaces": s["serial"], "warranty_from": (await view(db, [s]))[0]["warranty"].get("from") if s["at"] in ("project", "sale") else None,
                                         "history": [_note(user, f"Came from the brand for {s['serial']}", now)], "created_at": now, "created_by": user.get("name"), "updated_at": now})
    elif outcome in ("refunded", "credit_note"):
        await db.serials.update_one({"_id": s["_id"]}, {"$set": {**done, "at": "brand"}, "$push": {"history": _note(user, "The brand kept it and gave the money back" if outcome == "refunded" else "The brand kept it and gave a credit note", now), **claims}})
    else:
        await db.serials.update_one({"_id": s["_id"]}, {"$set": done, "$push": {"history": _note(user, "Repaired and back" if outcome == "repaired" else "The brand refused the claim", now), **claims}})


# ───────────── reading them ─────────────
def warranty(s: Dict[str, Any], start: str) -> Dict[str, Any]:
    years, first = _f(s.get("warranty_years")), to_day(s.get("warranty_from") or start)
    until = add_months(first, round(years * 12)) - timedelta(days=1) if first and years else None
    return {"years": years or None, "power_years": s.get("power_years"), "from": first.isoformat() if first else None, "until": until.isoformat() if until else None, "left_days": days_between(today_ist(), until) if until else None}


async def view(db, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The records with where they are and their warranty in words."""
    from money import _by_id
    projects = await _by_id(db.projects, [r.get("project_id") for r in rows], {"customer": 1, "reference_number": 1, "status": 1, "commissioning_date": 1, "completed_at": 1, "installation_date": 1, "won_at": 1, "approved_at": 1, "created_at": 1, "cost_estimation": 1})
    sales = await _by_id(db.sales, [r.get("sale_id") for r in rows], {"customer": 1, "invoice_number": 1, "sale_date": 1, "created_at": 1})
    pos = await _by_id(db.purchase_orders, [r.get("po_id") for r in rows], {"po_number": 1, "supplier_name": 1, "bill_number": 1})
    out = []
    for r in rows:
        p, s, po = projects.get(str(r.get("project_id") or "")), sales.get(str(r.get("sale_id") or "")), pos.get(str(r.get("po_id") or ""))
        done = installed_day(p) if p else ""
        start = done or r.get("out_on") or (sale_day(s) if s else "")
        who = p or s or {}
        name = (who.get("customer") or {}).get("name") or r.get("customer") or ""
        state = "Installed" if r["at"] == "project" and done else AT_LABEL.get(r["at"], r["at"])
        out.append({"id": str(r["_id"]), **{k: r.get(k) for k in ("serial", "kind", "item_id", "item_name", "dcr", "at", "project_id", "sale_id", "po_id", "delivery_id", "claim", "claims", "replaces", "replaced_by", "history", "location_id", "in_on", "out_on", "created_by")},
                    "state": state, "where": ", ".join(x for x in (name, (p or {}).get("reference_number") or (s or {}).get("invoice_number")) if x) if r["at"] in ("project", "sale") else "",
                    "phone": (who.get("customer") or {}).get("phone") or "", "installed_on": done or None, "warranty": warranty(r, start if r["at"] in ("project", "sale") else ""), "supplier": r.get("supplier") or (po or {}).get("supplier_name"), "po_number": (po or {}).get("po_number"), "bill_number": (po or {}).get("bill_number"),
                    "link": f"/dashboard/projects/{r['project_id']}?tab=work" if r["at"] == "project" and p else f"/dashboard/sales?sale={r['sale_id']}" if r["at"] == "sale" and s else None, "needs_dcr": bool(r.get("dcr") is False and r["at"] == "project" and wants_dcr(p))})
    return out


async def counts(db, scope: Dict[str, Any]) -> Dict[str, Any]:
    """How many pieces are where, and in the store by item."""
    n, by, claims = defaultdict(int), {}, 0
    async for s in db.serials.find(scope, {"at": 1, "item_id": 1, "item_name": 1, "kind": 1, "dcr": 1, "claim": 1}):
        n[s["at"]] += 1
        claims += bool(s.get("claim"))
        if s["at"] == "store":
            row = by.setdefault(s.get("item_id") or s.get("item_name"), {"item_id": s.get("item_id"), "name": s.get("item_name"), "kind": s.get("kind"), "dcr": s.get("dcr"), "numbers": 0})
            row["numbers"] += 1
    stock = await _items(db, [r["item_id"] for r in by.values()])
    for r in by.values():
        r["in_stock"] = _f((stock.get(r["item_id"] or "") or {}).get("quantity"))
    return {**{k: n.get(k, 0) for k in AT_LABEL}, "claims": claims, "store_items": sorted(by.values(), key=lambda r: (r["kind"] or "", r["name"] or ""))}


async def missing(db, scope: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Receipts, deliveries and sales of the last three months with fewer numbers than panels, inverters and batteries."""
    since = (today_ist() - timedelta(days=LOOK_BACK)).isoformat()
    skipped = {(s["place"], s["ref"]) async for s in db.serial_skips.find({})}
    have: Dict[Tuple[str, str], int] = defaultdict(int)
    async for s in db.serials.find({}, {"po_id": 1, "delivery_id": 1, "sale_id": 1}):
        for place in ("po", "delivery", "sale"):
            if s.get(PLACES[place][1]):
                have[(place, s[PLACES[place][1]])] += 1
    out = []
    twins = set(pair_duplicates(await db.purchase_orders.find({"status": {"$nin": ["rejected", "cancelled"]}}).to_list(None)))          # the Odoo copy of a purchase entered here

    async def look(place, coll, q, day, who, number, link):
        async for d in db[coll].find({**scope, **q}).sort("created_at", -1).limit(400):
            ref = str(d["_id"])
            if (place, ref) in skipped or (day(d) or "") < since or place == "po" and ref in twins:
                continue
            want = await lines(db, place, d)
            need = int(sum(x["qty"] for x in want))
            if need > have[(place, ref)]:
                out.append({"place": place, "ref": ref, "day": day(d), "who": who(d), "number": number(d), "what": ", ".join(f"{x['qty']:g} {x['name']}" for x in want), "need": need, "have": have[(place, ref)], "link": link(ref)})
    await look("po", "purchase_orders", {"status": {"$in": ["part_received", "completed"]}}, lambda d: ist_day(((d.get("receipts") or [{}])[-1]).get("at") or d.get("completed_at")) or po_day(d), lambda d: d.get("supplier_name") or "Supplier", lambda d: d.get("po_number") or "", lambda r: f"/dashboard/purchase-inbound?tab=orders&po={r}")
    await look("delivery", "deliveries", {"status": {"$ne": "cancelled"}}, lambda d: ist_day(d.get("dispatch_date") or d.get("created_at")), lambda d: d.get("customer_name") or "Site", lambda d: d.get("number") or "", lambda r: f"/dashboard/delivery-outbound?delivery={r}")
    await look("sale", "sales", {"source": {"$ne": "odoo"}, "status": {"$nin": ["cancelled", "returned"]}}, sale_day, lambda d: (d.get("customer") or {}).get("name") or "Customer", lambda d: d.get("invoice_number") or "", lambda r: f"/dashboard/sales?sale={r}")
    return sorted(out, key=lambda r: r["day"], reverse=True)


async def ndcr_on_subsidy(db) -> List[Dict[str, Any]]:
    """Projects with a subsidy whose panels are NDCR, by the numbers at the site or by the panel in the quotation."""
    from project_numbers import FIELDS, WON
    ps = [p async for p in db.projects.find({"status": {"$in": list(WON)}, "deleted_at": {"$exists": False}}, {**FIELDS, "custom_fields.proposed_solution.panel_item_id": 1, "custom_fields.proposed_solution.panel_custom": 1}) if wants_dcr(p)]
    at_site = defaultdict(int)
    async for s in db.serials.find({"at": "project", "kind": "panel", "dcr": False}, {"project_id": 1}):
        at_site[s["project_id"]] += 1
    of = lambda p: (p.get("custom_fields") or {}).get("proposed_solution") or {}  # noqa: E731
    stock, out = await _items(db, [of(p).get("panel_item_id") for p in ps]), []
    for p in ps:
        panel = stock.get(str(of(p).get("panel_item_id") or "")) or ({"name": (of(p).get("panel_custom") or {}).get("name")} if (of(p).get("panel_custom") or {}).get("name") else None)
        n = at_site.get(str(p["_id"]), 0)
        dcr_entered = not n and await db.serials.count_documents({"project_id": str(p["_id"]), "at": "project", "kind": "panel", "dcr": True}, limit=1)
        if n or (panel and dcr_of(panel) is False and not dcr_entered):
            out.append({"project": p, "numbers": n, "panel": (panel or {}).get("name")})
    return out


async def ensure_indexes(db) -> None:
    for keys, opts in ((("key", 1), {"unique": True}), (("project_id", 1), {}), (("sale_id", 1), {}), (("delivery_id", 1), {}), (("po_id", 1), {}), (("item_id", 1), {}), (("at", 1), {})):
        await db.serials.create_index([keys], **opts)
