"""Odoo against Sensoper: which bill, payment, credit note, purchase and item there is which one here, and where they differ.

Worked out from the records each time it is read. A pair is found by what someone said (odoo_links), then the number on the bill,
the Odoo order it was made from, then the same customer and amount within 45 days. Only the same amount is a "maybe": people decide.

States of a row: same, differs, maybe, only_odoo, only_here, order (the bill of an Odoo order that shows here already), not_billed.
Nothing here changes a figure. With "count Odoo's money" on (Match with Odoo), money.py adds what is only in Odoo to the dues, the
money received and the money paid, each once.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import timedelta
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

import money
from buying import is_placed, pair_duplicates, po_day, po_net, po_total
from business_numbers import AMC_FIELDS, amc_gst_pct, contract_value, sale_day
from dates import days_between, fy_start, ist_day, now_iso, to_day, today_ist
from odoo_books import KIND_LABEL, names_in
from project_numbers import FIELDS, WON, _f, project_price, project_taxable, won_day
from twice import bill_key, ref_key, same_name

SECTIONS = {"sales": "Customer bills", "received": "Money received", "returns": "Credit notes", "purchases": "Supplier bills", "paid": "Paid to suppliers", "items": "Items and prices"}
OPEN = ("differs", "maybe", "only_odoo", "only_here", "not_billed")
NEAR, BILL_NEAR, OFF = 7, 45, 2.0          # days for payments, days for bills, rupees that are only rounding


async def settings(db) -> Dict[str, Any]:
    """{on: Odoo's books are synced, count, from, companies, synced_at}"""
    s = await db.odoo_settings.find_one({"_id": "main"}, {"key_enc": 0}) or {}
    syncs = s.get("syncs") or {}
    on = {k: bool((syncs.get(k) or {}).get("enabled")) for k in ("invoices", "payments", "orders", "purchases", "products")}
    return {"on": on, "count": bool(s.get("count_books")), "from": s.get("match_from") or fy_start(today_ist()).isoformat(), "url": s.get("url") or None,
            "synced_at": {k: (syncs.get(k) or {}).get("last_synced_at") or ((syncs.get(k) or {}).get("last_run") or {}).get("at") for k in on}}


# ───────────── finding the pairs ─────────────
def _keys(*values: Any) -> set:
    """A bill number however it was typed: its parts without leading zeros, and all its letters and digits run together."""
    out = set()
    for v in values:
        flat = re.sub(r"[^a-z0-9]", "", str(v or "").lower())
        if sum(ch.isdigit() for ch in flat) >= 3:
            out |= {bill_key(v), flat}
    return out


def _who(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    x, y = money.phone_key(a.get("phone")), money.phone_key(b.get("phone"))
    g, h = str(a.get("gstin") or "").upper(), str(b.get("gstin") or "").upper()
    return bool(x and x == y) or bool(g and g == h) or same_name(a.get("who"), b.get("who"))


def _gap(a: Dict[str, Any], b: Dict[str, Any]) -> int:
    return abs(days_between(a.get("day"), b.get("day")))


class Said:
    """What people decided: these two are the same, these two aren't, this one is fine as it is."""

    def __init__(self, rows: Iterable[Dict[str, Any]]):
        self.same: Dict[str, str] = {}
        self.apart, self.fine = set(), {}
        for r in rows:
            if r["say"] == "same":
                self.same[r["odoo"]] = r["here"]
            elif r["say"] == "not_same":
                self.apart.add((r["odoo"], r["here"]))
            else:
                self.fine[(r.get("odoo") or "", r.get("here") or "")] = r


def pair(odoo: List[Dict[str, Any]], here: List[Dict[str, Any]], said: Said, sure: Callable, days: int, maybe_days: int, least: float = 1000.0) -> Tuple[List[tuple], List[tuple]]:
    """([(odoo, here)] that are the same, [(odoo, here)] that may be). Each record is used once. `sure(o, h)` finds a pair by
    number or link whatever the amounts are."""
    by_id, out, maybe, used_o, used_h = {h["id"]: h for h in here}, [], [], set(), set()

    def take(o, h, into):
        into.append((o, h))
        used_o.add(o["id"])
        used_h.add(h["id"])
    for o in odoo:
        h = by_id.get(said.same.get(o["id"], ""))
        if h and h["id"] not in used_h:
            take(o, h, out)
    key_index: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for h in here:
        for k in h.get("keys") or ():
            key_index[k].append(h)
    for o in odoo:
        if o["id"] in used_o:
            continue
        near = {h["id"]: h for k in o.get("keys") or () for h in key_index.get(k, []) if h["id"] not in used_h and (o["id"], h["id"]) not in said.apart and sure(o, h)}
        if near:
            take(o, min(near.values(), key=lambda h: (abs(h["amount"] - o["amount"]), _gap(o, h))), out)
    amounts: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    for h in here:
        amounts[round(h["amount"])].append(h)

    def alike(o, off):
        a = round(o["amount"])
        return [h for n in range(a - 2, a + 3) for h in amounts.get(n, []) if h["id"] not in used_h and abs(h["amount"] - o["amount"]) <= OFF and _gap(o, h) <= off and (o["id"], h["id"]) not in said.apart]
    found = sorted(((_gap(o, h), n, m, o, h) for n, o in enumerate(odoo) if o["id"] not in used_o and o["amount"] > 0 for m, h in enumerate(alike(o, days)) if _who(o, h)), key=lambda x: x[:3])
    for _, _, _, o, h in found:
        if o["id"] not in used_o and h["id"] not in used_h:
            take(o, h, out)
    found = sorted(((_gap(o, h), n, m, o, h) for n, o in enumerate(odoo) if o["id"] not in used_o and o["amount"] >= least and not o.get("order") for m, h in enumerate(alike(o, maybe_days))), key=lambda x: x[:3])
    for _, _, _, o, h in found:
        if o["id"] not in used_o and h["id"] not in used_h:
            take(o, h, maybe)
    return out, maybe


# ───────────── the two sides ─────────────
def _bill(b: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": f"bill:{b['odoo']['id']}", "odoo_id": b["odoo"]["id"], "kind": b["kind"], "label": KIND_LABEL[b["kind"]], "number": b.get("number") or "", "who": b.get("partner") or "No name", "phone": b.get("phone"), "gstin": b.get("gstin"), "day": b.get("day") or "",
            "amount": b["total"], "tax": b["tax"], "paid": b["paid"], "left": b["left"], "due_on": b.get("due_on"), "keys": _keys(b.get("number"), b.get("pay_ref"), *([b.get("ref")] if b["kind"] != "invoice" else [])),
            "order": b.get("origin") or "", "reverses": b.get("reverses"), "reverses_number": b.get("reverses_number"), "location_id": b.get("location_id"), "ref": b.get("ref") or "", "pay_state": b.get("pay_state")}


def _paid(p: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": f"pay:{p['odoo']['id']}", "odoo_id": p["odoo"]["id"], "kind": "payment", "label": "Payment", "number": p.get("number") or "", "who": p.get("partner") or "No name", "phone": p.get("phone"), "gstin": "", "day": p.get("day") or "", "amount": p["amount"],
            "keys": {k for k in (ref_key(p.get("ref")), ref_key(p.get("memo"))) if k}, "ref": p.get("ref") or p.get("memo") or "", "wallet": p.get("wallet"), "bills": p.get("bills") or [], "location_id": p.get("location_id"), "journal": p.get("journal") or ""}


async def _links(db) -> Said:
    return Said(await db.odoo_links.find({}).to_list(None))


async def _our_bills(db, since: str) -> List[Dict[str, Any]]:
    """Every customer bill entered here: direct sales, projects, dues typed by hand, maintenance contracts. A returned or cancelled
    sale is among them (`gone`): its bill in Odoo is still that sale's."""
    out = []

    def add(kind, id_, number, who, phone, day, total, tax, paid, link, where, keys=(), **more):
        if total > 0 and (day or "9") >= since:
            out.append({"id": f"{kind}:{id_}", "kind": kind, "ref_id": str(id_), "number": number or "", "who": (who or "Customer").strip(), "phone": phone, "day": day, "amount": round(total, 2), "tax": None if tax is None else round(tax, 2), "paid": round(paid, 2),
                        "left": round(max(total - paid, 0), 2), "link": link, "location_id": where, "keys": _keys(number, *keys), **more})
    async for s in db.sales.find({"source": {"$ne": "odoo"}}, {"lines": 0}):
        c = s.get("customer") or {}
        add("sale", s["_id"], s.get("invoice_number"), c.get("name"), c.get("phone"), sale_day(s), _f(s.get("grand_total")), _f(s.get("gst_total")), _f(s.get("amount_paid")), f"/dashboard/sales?sale={s['_id']}", s.get("location_id"), gstin=c.get("gstin"), label="Direct sale",
            gone=s.get("status") if s.get("status") in ("cancelled", "returned") else None)
    ps = await db.projects.find({"status": {"$in": list(WON)}, "deleted_at": {"$exists": False}}, FIELDS).to_list(None)
    got = await money.paid_by_project(db, [str(p["_id"]) for p in ps])
    for p in ps:
        c, pid = p.get("customer") or {}, str(p["_id"])
        price = project_price(p)
        add("project", pid, p.get("invoice_number") or p.get("reference_number"), c.get("name"), c.get("phone"), ist_day(p.get("invoice_date")) or won_day(p), price, price - project_taxable(p), sum((got.get(pid) or {}).values()), f"/dashboard/projects/{pid}", p.get("location_id"),
            (p.get("reference_number"),), gstin=c.get("gstin"), label="Project")
    async for c in db.customer_credits.find({"reference_type": {"$ne": "sale"}, "status": {"$nin": ["cancelled", "moved"]}}):
        add("credit", c["_id"], c.get("invoice_ref") or c.get("invoice_number"), c.get("customer_name"), c.get("customer_phone"), money.credit_billed_on(c), _f(c.get("total_amount")), None, money.credit_paid(c) + _f(c.get("written_off")),
            f"/dashboard/credits?section=dues&due={c['_id']}", c.get("location_id"), (c.get("notes"),) if sum(ch.isdigit() for ch in str(c.get("notes") or "")) >= 5 else (), label="Due typed by hand")
    gst = await amc_gst_pct(db)
    contracts = await db.amc_contracts.find({"status": {"$ne": "cancelled"}}, AMC_FIELDS).to_list(None)
    got = await money.paid_by_contract(db, [str(c["_id"]) for c in contracts])
    for c in contracts:
        v = contract_value(c, gst)
        add("amc", c["_id"], c.get("contract_number"), c.get("customer_name"), c.get("contact"), ist_day(c.get("start_date")), v["total"], v["total"] - v["net"] if "net" in v else None, got.get(str(c["_id"]), 0.0), f"/dashboard/amc?contract={c['_id']}", c.get("location_id"), label="Maintenance contract")
    return out


def _row(section: str, state: str, odoo: Optional[Dict[str, Any]], here: Optional[Dict[str, Any]], said: Said, diffs: Iterable[Dict[str, Any]] = (), **more) -> Dict[str, Any]:
    ok = said.fine.get(((odoo or {}).get("id") or "", (here or {}).get("id") or ""))
    show = lambda x: {k: v for k, v in x.items() if k not in ("keys", "bills", "gstin", "order")} if x else None  # noqa: E731
    return {"section": section, "state": state, "odoo": show(odoo), "here": show(here), "diffs": list(diffs), "fine": {"by": ok.get("by"), "note": ok.get("note") or ""} if ok else None, **more}


def _from(r: Dict[str, Any], start: str) -> bool:
    return ((r["odoo"] or r["here"])["day"] or "") >= start or ((r["here"] or r["odoo"])["day"] or "") >= start


def _compare(section: str, o: Dict[str, Any], h: Dict[str, Any], said: Said, paid: bool = True) -> Dict[str, Any]:
    """`credited`: the credit notes on Odoo's bill. Goods that came back lower the bill itself here, so either total is right."""
    diffs, back = [], _f(o.get("credited"))
    if h.get("gone"):
        diffs = [] if back > 0 else [{"what": h["gone"], "odoo": o["amount"], "here": 0.0}]
        return _row(section, "differs" if diffs else "same", o, h, said, diffs)
    if abs(o["amount"] - h["amount"]) > OFF and not (back and abs(o["amount"] - back - h["amount"]) <= OFF):
        diffs.append({"what": "total", "odoo": o["amount"], "here": h["amount"]})
    elif h.get("tax") is not None and o.get("tax") is not None and abs(o["tax"] - h["tax"]) > OFF:
        diffs.append({"what": "gst", "odoo": o["tax"], "here": h["tax"]})
    if paid and abs(o["paid"] - h["paid"]) > OFF:
        diffs.append({"what": "paid", "odoo": o["paid"], "here": h["paid"]})
    return _row(section, "differs" if diffs else "same", o, h, said, diffs)


async def _sales(db, since: str, said: Said, start: str) -> Tuple[List[Dict[str, Any]], Dict[int, str]]:
    """The rows of customer bills, and {Odoo invoice id: our bill's id}."""
    bills = [_bill(b) async for b in db.odoo_bills.find({"kind": "invoice", "state": "posted", "day": {"$gte": since}}, {"lines": 0})]
    credited: Dict[int, float] = defaultdict(float)
    async for c in db.odoo_bills.find({"kind": "credit_note", "state": "posted", "reverses": {"$ne": None}}, {"reverses": 1, "total": 1, "left": 1}):
        credited[c["reverses"]] += c["total"]
    for o in bills:          # Odoo counts a credit note as paid; what the customer paid is the rest
        o["credited"] = round(credited.get(o["odoo_id"], 0.0), 2)
        o["paid"] = round(max(o["paid"] - o["credited"], 0), 2)
    ours = await _our_bills(db, since)
    same, maybe = pair(bills, ours, said, lambda o, h: _who(o, h) or abs(o["amount"] - h["amount"]) <= max(OFF, o["amount"] * 0.25), BILL_NEAR, 10)
    orders = {str(s.get("invoice_number") or "").lower(): s async for s in db.sales.find({"source": "odoo", "status": {"$ne": "cancelled"}}, {"lines": 0})}
    rows, mine, done = [], {o["odoo_id"]: h["id"] for o, h in same}, {o["id"] for o, _ in same}
    rows += [_compare("sales", o, h, said) for o, h in same]
    billed: Dict[str, float] = defaultdict(float)
    for o in bills:
        its = [orders[n.lower()] for n in names_in(o["order"]) if n.lower() in orders]
        for s in its:
            billed[str(s["_id"])] += o["amount"] / len(its)
        if o["id"] in done:
            continue
        if its:          # it bills an Odoo order that already shows in Direct sales here
            s = its[0]
            here = {"id": f"order:{s['_id']}", "kind": "order", "label": "Order from Odoo", "number": s.get("invoice_number"), "who": (s.get("customer") or {}).get("name"), "day": sale_day(s), "amount": _f(s.get("grand_total")), "paid": 0.0, "link": f"/dashboard/sales?sale={s['_id']}", "location_id": s.get("location_id")}
            rows.append(_row("sales", "order", o, here, said))
            done.add(o["id"])
    unsure = {o["id"] for o, h in maybe if o["id"] not in done and not h.get("gone")}
    rows += [_row("sales", "maybe", o, h, said) for o, h in maybe if o["id"] in unsure]
    rows += [_row("sales", "only_odoo", o, None, said) for o in bills if o["id"] not in done | unsure]
    held = {h["id"] for _, h in same} | {h["id"] for o, h in maybe if o["id"] in unsure}
    rows += [_row("sales", "only_here", None, h, said) for h in ours if h["id"] not in held and not h.get("gone")]
    for s in orders.values():
        day, total, got = sale_day(s), _f(s.get("grand_total")), billed.get(str(s["_id"]), 0.0)
        here = {"id": f"order:{s['_id']}", "kind": "order", "label": "Order from Odoo", "number": s.get("invoice_number"), "who": (s.get("customer") or {}).get("name"), "day": day, "amount": total, "paid": 0.0, "link": f"/dashboard/sales?sale={s['_id']}", "location_id": s.get("location_id")}
        if day >= since and not got:
            rows.append(_row("sales", "not_billed", None, here, said))
        elif got and abs(got - total) > OFF and day >= since:
            rows.append(_row("sales", "differs", {"id": f"billed:{s['_id']}", "label": "Billed in Odoo", "number": ", ".join(((s.get("odoo_bill") or {}).get("numbers") or [])[:4]), "who": here["who"], "day": day, "amount": round(got, 2), "location_id": s.get("location_id")}, here, said, [{"what": "order", "odoo": round(got, 2), "here": total}]))
    return [r for r in rows if _from(r, start)], mine


async def _payments(db, since: str, said: Said, start: str, way: str, rows_of: Callable, bills: Iterable[Dict[str, Any]] = ()) -> List[Dict[str, Any]]:
    """`bills`: the rows of the bills they pay. A payment on the bill of an Odoo order is Odoo's own (order), nothing to settle here."""
    section, other = ("received", "customer") if way == "in" else ("paid", "supplier")
    own = {r["odoo"]["odoo_id"] for r in bills if r["state"] == "order" and r["odoo"]}
    theirs = [_paid(p) async for p in db.odoo_payments.find({"way": way, "with": other, "done": True, "transfer": {"$ne": True}, "day": {"$gte": since}})]
    ours = await rows_of(db, since)
    for o in theirs:
        o["order"] = bool(o["bills"]) and all(b in own for b in o["bills"])          # never a "maybe" by its amount alone
    same, maybe = pair(theirs, ours, said, lambda o, h: True, NEAR, 3)
    rows = [_row(section, "differs" if abs(o["amount"] - h["amount"]) > OFF else "same", o, h, said, [{"what": "total", "odoo": o["amount"], "here": h["amount"]}] if abs(o["amount"] - h["amount"]) > OFF else []) for o, h in same]
    rows += [_row(section, "maybe", o, h, said) for o, h in maybe]
    a, b = {o["id"] for o, _ in same + maybe}, {h["id"] for _, h in same + maybe}
    rows += [_row(section, "order" if o["order"] else "only_odoo", o, None, said, on=o["bills"]) for o in theirs if o["id"] not in a]
    rows += [_row(section, "only_here", None, h, said) for h in ours if h["id"] not in b]
    return [r for r in rows if (r["odoo"] or r["here"])["day"] >= start]


async def our_receipts(db, since: str) -> List[Dict[str, Any]]:
    out = []
    for r in await money.receipts(db, {}, since, None, ours_only=True):
        if r["kind"] in ("sale", "project", "credit", "amc") or (r["kind"] == "other_in" and r.get("category") in ("advance", "other")):
            out.append({"id": f"in:{r['kind']}:{r['id']}:{'' if r.get('item') is None else r['item']}", "kind": r["kind"], "label": money.KIND_LABEL.get(r["kind"], "Received"), "number": r.get("ref") or "", "who": r["what"], "day": r["day"], "amount": r["amount"],
                        "keys": {k for k in (ref_key(r.get("reference")), f"odoo{r['odoo_payment']}" if r.get("odoo_payment") else "") if k}, "ref": r.get("reference") or "", "link": r["link"], "location_id": r["location_id"], "mode": r["mode"]})
    return out


async def our_supplier_payments(db, since: str) -> List[Dict[str, Any]]:
    out = []
    async for e in db.account_entries.find({"entry_type": "vendor_payment", "entry_date": {"$gte": since}}):
        out.append({"id": f"out:{e['_id']}", "kind": "vendor_payment", "label": "Supplier payment", "number": e.get("po_number") or "", "who": e.get("vendor_name") or e.get("description") or "Supplier", "day": e.get("entry_date") or "", "amount": round(_f(e.get("amount")), 2),
                    "keys": {k for k in (ref_key(e.get("description")),) if k}, "ref": e.get("description") or "", "link": "/dashboard/credits?section=out", "location_id": e.get("location_id"), "mode": money.entry_mode(e)})
    return out


async def _returns(db, since: str, said: Said, start: str, mine: Dict[int, str]) -> List[Dict[str, Any]]:
    notes = [_bill(b) async for b in db.odoo_bills.find({"kind": "credit_note", "state": "posted", "day": {"$gte": since}}, {"lines": 0})]
    ours, orders = [], {}
    async for s in db.sales.find({"$or": [{"status": {"$in": ["returned", "cancelled"]}}, {"returns.0": {"$exists": True}}]}, {"lines": 0}):
        c = s.get("customer") or {}
        if s.get("source") == "odoo":
            continue
        base = {"kind": "return", "label": "Return" if s.get("status") != "cancelled" else "Cancelled sale", "number": s.get("invoice_number") or "", "who": c.get("name") or "Customer", "phone": c.get("phone"), "gstin": c.get("gstin"), "tax": None, "link": f"/dashboard/sales?sale={s['_id']}", "location_id": s.get("location_id"),
                "of": f"sale:{s['_id']}", "keys": _keys(s.get("invoice_number")), "paid": 0.0, "cancelled": s.get("status") == "cancelled"}
        parts = s.get("returns") or []
        if s.get("status") in ("returned", "cancelled"):
            ours.append({**base, "id": f"return:{s['_id']}", "day": ist_day(s.get("returned_at") or s.get("updated_at")) or sale_day(s), "amount": _f(s.get("grand_total"))})
        for n, r in enumerate(parts if s.get("status") not in ("returned", "cancelled") else []):
            ours.append({**base, "id": f"return:{s['_id']}:{n}", "day": ist_day(r.get("at")), "amount": round(sum(_f(x.get("value")) for x in r.get("lines") or []), 2)})
    async for s in db.sales.find({"source": "odoo"}, {"invoice_number": 1}):
        orders[str(s.get("invoice_number") or "").lower()] = str(s["_id"])
    for o in notes:          # a credit note belongs to the bill it takes back
        o["keys"] = _keys(o.get("reverses_number"), o["ref"])
    by_sale: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for h in ours:
        by_sale[h["of"]].append(h)
    for o in notes:
        for h in by_sale.get(mine.get(o.get("reverses") or -1, ""), []):
            h["keys"] = h["keys"] | {f"note{o['odoo_id']}"}
            o["keys"] = o["keys"] | {f"note{o['odoo_id']}"}
    same, maybe = pair(notes, ours, said, lambda o, h: True, BILL_NEAR, 10)
    rows = [_compare("returns", o, h, said, paid=False) for o, h in same] + [_row("returns", "maybe", o, h, said) for o, h in maybe]
    a, b = {o["id"] for o, _ in same + maybe}, {h["id"] for _, h in same + maybe}
    for o in notes:
        if o["id"] not in a:
            rows.append(_row("returns", "order" if any(n.lower() in orders for n in names_in(o["order"])) else "only_odoo", o, None, said))
    rows += [_row("returns", "only_here", None, h, said) for h in ours if h["id"] not in b and not h["cancelled"] and h["day"] >= since]
    return [r for r in rows if (r["odoo"] or r["here"])["day"] >= start]


async def _purchases(db, since: str, said: Said, start: str) -> List[Dict[str, Any]]:
    bills = [_bill(b) async for b in db.odoo_bills.find({"kind": "bill", "state": "posted", "day": {"$gte": since}}, {"lines": 0})]
    pos = await db.purchase_orders.find({"status": {"$nin": ["rejected", "cancelled", "reversed"]}}).to_list(None)
    twins, by = pair_duplicates(pos), {str(p["_id"]): p for p in pos}
    of = {mine: o for o, mine in twins.items()}

    def as_row(p):
        total = po_total(p)
        return {"id": f"po:{p['_id']}", "kind": "purchase", "label": "Purchase", "number": p.get("po_number") or "", "who": p.get("supplier_name") or "Supplier", "phone": None, "gstin": None, "day": po_day(p), "amount": round(total, 2), "tax": round(total - po_net(p), 2), "paid": 0.0, "left": 0.0,
                "link": f"/dashboard/purchase-inbound?tab=orders&po={p['_id']}", "location_id": p.get("location_id"), "keys": _keys(p.get("bill_number")), "ref": p.get("bill_number") or "", "got_goods": p.get("status") in ("completed", "part_received", "arrived", "qc_done")}
    ours = [as_row(p) for p in pos if p.get("source") != "odoo" and is_placed(p)]
    theirs = {str(p.get("po_number") or "").lower(): p for p in pos if p.get("source") == "odoo"}
    index = {h["id"]: h for h in ours}
    for o in bills:          # the bill of an Odoo order that is one of ours is ours too
        for n in names_in(o["order"]):
            p = theirs.get(n.lower())
            mine = index.get(f"po:{twins.get(str(p['_id']))}") if p else None
            if mine:
                mine["keys"] = mine["keys"] | {f"order{n.lower()}"}
                o["keys"] = o["keys"] | {f"order{n.lower()}"}
    same, maybe = pair(bills, ours, said, lambda o, h: True, BILL_NEAR, 10)
    rows, done = [_compare("purchases", o, h, said, paid=False) for o, h in same], {o["id"] for o, _ in same}
    billed: Dict[str, float] = defaultdict(float)
    for o in bills:
        its = [theirs[n.lower()] for n in names_in(o["order"]) if n.lower() in theirs]
        for p in its:
            billed[str(p["_id"])] += o["amount"] / len(its)
        if o["id"] not in done and its:
            rows.append(_row("purchases", "order", o, as_row(its[0]), said))
            done.add(o["id"])
    unsure = {o["id"] for o, _ in maybe if o["id"] not in done}
    rows += [_row("purchases", "maybe", o, h, said) for o, h in maybe if o["id"] in unsure]
    rows += [_row("purchases", "only_odoo", o, None, said) for o in bills if o["id"] not in done | unsure]
    held = {h["id"] for _, h in same} | {h["id"] for o, h in maybe if o["id"] in unsure}
    rows += [_row("purchases", "only_here", None, h, said, twin=by[of[h["id"][3:]]].get("po_number") if h["id"][3:] in of else None) for h in ours if h["id"] not in held]
    for p in theirs.values():
        h = as_row(p)
        got = billed.get(str(p["_id"]), 0.0)
        if is_placed(p) and h["got_goods"] and not got and str(p["_id"]) not in twins and h["day"] >= since:
            rows.append(_row("purchases", "not_billed", None, h, said))
        elif got and abs(got - h["amount"]) > OFF and h["day"] >= since:
            rows.append(_row("purchases", "differs", {"id": f"billed:{p['_id']}", "label": "Billed in Odoo", "number": ", ".join(((p.get("odoo_bill") or {}).get("numbers") or [])[:4]), "who": h["who"], "day": h["day"], "amount": round(got, 2), "location_id": h["location_id"]}, h, said, [{"what": "order", "odoo": round(got, 2), "here": h["amount"]}]))
    return [r for r in rows if _from(r, start)]


async def _items(db, said: Said) -> List[Dict[str, Any]]:
    """Items that are in both: the GST rate, the cost, the selling price and the stock, where they aren't the same."""
    from business_numbers import sell_price
    rows = []
    async for i in db.inventory_items.find({"odoo.model": "product.product", "odoo.removed": {"$ne": True}, "active": {"$ne": False}, "is_service": {"$ne": True}}):
        v, diffs = (i.get("odoo") or {}).get("values") or {}, []
        if v.get("gst_percentage") is not None and abs(_f(v["gst_percentage"]) - _f(i.get("gst_percentage"))) > 0.01:
            diffs.append({"what": "gst_rate", "odoo": _f(v["gst_percentage"]), "here": _f(i.get("gst_percentage"))})
        if _f(v.get("unit_price")) > 0 and abs(_f(v["unit_price"]) - _f(i.get("unit_price"))) > 0.01:
            diffs.append({"what": "cost", "odoo": _f(v["unit_price"]), "here": _f(i.get("unit_price"))})
        theirs = _f(v.get("unit_price")) * (1 + _f(v.get("margin_pct")) / 100) if v.get("margin_pct") is not None and _f(v.get("unit_price")) > 0 else 0
        if theirs > 0 and abs(theirs - sell_price(i)) > max(1.0, theirs * 0.002):
            diffs.append({"what": "price", "odoo": round(theirs, 2), "here": round(sell_price(i), 2)})
        stock = (i.get("odoo") or {}).get("stock")
        if stock is not None and abs(_f(stock) - _f(i.get("quantity"))) > 0.001:
            diffs.append({"what": "stock", "odoo": _f(stock), "here": _f(i.get("quantity"))})
        here = {"id": f"item:{i['_id']}", "kind": "item", "label": i.get("sku_code") or "", "number": i.get("sku_code") or "", "who": i.get("name") or "Item", "day": "", "amount": 0, "link": f"/dashboard/inventory?item={i['_id']}", "location_id": None}
        rows.append(_row("items", "differs" if diffs else "same", {**here, "id": f"product:{i['odoo']['id']}", "odoo_id": i["odoo"]["id"], "kind": "product"}, here, said, diffs))
    return rows


# ───────────── the whole comparison ─────────────
async def compare(db, start: Optional[str] = None, sections: Iterable[str] = tuple(SECTIONS)) -> Dict[str, List[Dict[str, Any]]]:
    """{section: rows} for bills and payments from `start` on. Records a little older are looked at too, so a pair on both sides of
    that day is still found."""
    s = await settings(db)
    start = start or s["from"]
    since = ((to_day(start) or today_ist()) - timedelta(days=BILL_NEAR)).isoformat()
    said, want, out = await _links(db), set(sections), {}
    mine: Dict[int, str] = {}
    if {"sales", "returns", "received"} & want and s["on"]["invoices"]:
        out["sales"], mine = await _sales(db, since, said, since)
    if "received" in want and s["on"]["payments"]:
        out["received"] = await _payments(db, since, said, start, "in", our_receipts, out.get("sales") or ())
    if "returns" in want and s["on"]["invoices"]:
        out["returns"] = await _returns(db, since, said, start, mine)
    if {"purchases", "paid"} & want and s["on"]["invoices"]:
        out["purchases"] = await _purchases(db, since, said, since)
    if "paid" in want and s["on"]["payments"]:
        out["paid"] = await _payments(db, since, said, start, "out", our_supplier_payments, out.get("purchases") or ())
    for k in ("sales", "purchases"):          # the payments looked at the older bills too
        if k in out:
            out[k] = [r for r in out[k] if _from(r, start)]
    if "items" in want and s["on"]["products"]:
        out["items"] = await _items(db, said)
    _payments_for_bills(out, mine)
    return {k: out[k] for k in SECTIONS if k in out and k in want}


def _payments_for_bills(out: Dict[str, List[Dict[str, Any]]], mine: Dict[int, str]) -> None:
    """A payment that is only in Odoo, on a bill that is here too: the bill's row and the payment's row both offer to record it."""
    bills = {r["odoo"].get("odoo_id"): r for r in out.get("sales", []) if r["odoo"] and r["here"] and r["state"] in ("same", "differs")}
    for r in out.get("received", []):
        for b in r.get("on") or [] if r["state"] == "only_odoo" else []:
            if b in mine and b in bills:
                r["pays"] = {"here": mine[b], "number": bills[b]["here"]["number"], "label": bills[b]["here"]["label"]}
                bills[b].setdefault("payments", []).append({"id": r["odoo"]["odoo_id"], "amount": r["odoo"]["amount"], "day": r["odoo"]["day"], "number": r["odoo"]["number"]})


def summary(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """How many of each state, what each side adds up to, and how many still need someone."""
    n: Dict[str, int] = defaultdict(int)
    for r in rows:
        n["fine" if r["fine"] and r["state"] in OPEN else r["state"]] += 1
    left = [r for r in rows if r["state"] in OPEN and not r["fine"]]
    side = lambda k, states: round(sum(_f(r[k]["amount"]) for r in rows if r[k] and r["state"] in states and not str(r[k]["id"]).startswith("billed:")), 2)  # noqa: E731
    pairs = ("same", "differs", "maybe")
    return {**{k: n.get(k, 0) for k in ("same", "order", *OPEN, "fine")}, "open": len(left), "odoo_total": side("odoo", (*pairs, "only_odoo", "order")), "here_total": side("here", (*pairs, "only_here")),
            "only_odoo_total": side("odoo", ("only_odoo",)), "only_here_total": side("here", ("only_here",)), "off_total": round(sum(abs(_f(d["odoo"]) - _f(d["here"])) for r in left if r["state"] == "differs" for d in r["diffs"] if d["what"] in ("total", "paid", "order")), 2)}


async def glance(db, start: str) -> Dict[str, Any]:
    """The same few figures in both: billed, received, still owed, bought, paid to suppliers."""
    odoo: Dict[str, float] = defaultdict(float)
    drafts = 0
    async for b in db.odoo_bills.find({}, {"kind": 1, "state": 1, "day": 1, "total": 1, "left": 1}):
        if b.get("state") != "posted":
            drafts += 1
            continue
        sign = -1 if b["kind"] in ("credit_note", "supplier_credit") else 1
        side = "billed" if b["kind"] in ("invoice", "credit_note") else "bought"
        if (b.get("day") or "") >= start:
            odoo[side] += sign * b["total"]
        odoo["owed" if side == "billed" else "to_pay"] += sign * b["left"]
    async for p in db.odoo_payments.find({"done": True, "transfer": {"$ne": True}, "day": {"$gte": start}}, {"way": 1, "with": 1, "amount": 1}):
        if (p["way"], p["with"]) in (("in", "customer"), ("out", "supplier")):
            odoo["received" if p["way"] == "in" else "paid"] += p["amount"]
    from business_numbers import sold
    from buying import bought
    mine = money.owed_summary(await money.dues(db, ours_only=True))
    here = {"billed": sum(r["value"] for r in await sold(db, {}, start, None)), "owed": mine["total"] + mine["running"], "received": sum(r["amount"] for r in await money.receipts(db, {}, start, None, ours_only=True) if r["income"]),
            "bought": sum(b["total"] for b in await bought(db, {}, start, None)), "paid": sum(r["amount"] for r in await our_supplier_payments(db, start))}
    return {"odoo": {k: round(odoo.get(k, 0.0), 2) for k in ("billed", "received", "owed", "bought", "paid", "to_pay")}, "here": {k: round(v, 2) for k, v in here.items()}, "drafts": drafts}


async def uncounted(db, since: Optional[str] = None) -> Dict[str, List[Dict[str, Any]]]:
    """What is only in Odoo: {bills with something still to pay, money received, money paid to suppliers}. A "maybe" isn't here, so a
    payment in both systems is never counted twice."""
    since = since or "2000-01-01"
    said = await _links(db)
    rows, _ = await _sales(db, since, said, since)
    skip = lambda r: r["fine"] is not None  # noqa: E731
    pick = lambda rs, states: [r["odoo"] for r in rs if r["state"] in states and r["odoo"] and not skip(r)]  # noqa: E731
    theirs = ("only_odoo", "order")
    return {"bills": [b for b in pick(rows, theirs) if _f(b.get("left")) >= 1], "received": pick(await _payments(db, since, said, since, "in", our_receipts, rows), theirs),
            "paid": pick(await _payments(db, since, said, since, "out", our_supplier_payments, await _purchases(db, since, said, since)), theirs)}


# ───────────── after every sync ─────────────
async def after_sync(db) -> Optional[Dict[str, Any]]:
    """Counts what differs, keeps the count, and tells the admins when there is more than last time (once a day at most)."""
    import notify
    s = await settings(db)
    if not (s["on"]["invoices"] or s["on"]["payments"]):
        return None
    got = {k: summary(v) for k, v in (await compare(db)).items()}
    left = sum(v["open"] for v in got.values())
    last = await db.odoo_match_runs.find_one({}, sort=[("at", -1)])
    doc = {"at": now_iso(), "day": today_ist().isoformat(), "from": s["from"], "sections": got, "open": left}
    await db.odoo_match_runs.insert_one(doc)
    if left > (last or {}).get("open", 0):
        admins = [str(u["_id"]) async for u in db.users.find({"role": "admin", "active": {"$ne": False}}, {"_id": 1})]
        parts = [f"{v['open']} in {SECTIONS[k].lower()}" for k, v in got.items() if v["open"]]
        await notify.clear(db, "odoo_differs", "odoo", "match")
        await notify.plan(db, kind="odoo_differs", source_type="odoo", source_id="match", user_ids=admins, title=f"Odoo and Sensoper differ in {left} place{'s' if left != 1 else ''}", message=", ".join(parts)[:230], link="/dashboard/odoo-match", tag=doc["day"])
    return doc


async def last_run(db) -> Optional[Dict[str, Any]]:
    d = await db.odoo_match_runs.find_one({}, sort=[("at", -1)])
    return {k: v for k, v in d.items() if k != "_id"} if d else None
