"""Cash in hand that keeps itself up to date.

Cash in hand = the last cash count someone entered in Accounts
             − cash paid out since then (expenses and partner payments entered as "Paid by: Cash")
             + cash received since then (cash payments on direct sales, project payments and customer credits).

Entering a new cash count starts the sum again from that amount, so a count always wins over the arithmetic.
Nothing here is stored: it is worked out from the records each time, so editing or deleting an expense or a payment
corrects cash in hand by itself.
"""
from datetime import datetime, timedelta, timezone

from bson import ObjectId

IST = timezone(timedelta(hours=5, minutes=30))
PAID_BY = ("cash", "bank", "upi", "card", "cheque")
CASH_OUT_TYPES = ("operational_expense", "marketing_expense", "partner_payment")
OUT_LABEL = {"operational_expense": "Expense", "marketing_expense": "Marketing expense", "partner_payment": "Partner payment"}


def _ist_day(value) -> str:
    """YYYY-MM-DD in India time from a date or an ISO timestamp (stored in UTC)."""
    if not value:
        return ""
    s = str(value)
    if len(s) <= 10:
        return s[:10]
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(IST).date().isoformat()
    except ValueError:
        return s[:10]


def _after(day: str, created: str, anchor) -> bool:
    """Is this movement after the cash count? Later day, or the same day and recorded after the count."""
    if not anchor:
        return True
    a_day, a_created = anchor.get("entry_date") or "", anchor.get("created_at") or ""
    if day != a_day:
        return day > a_day
    return (created or "") > a_created


async def latest_count(db):
    return await db.account_entries.find_one({"entry_type": "cash_on_hand"}, sort=[("entry_date", -1), ("created_at", -1)])


async def cash_book(db, with_lines: bool = False) -> dict:
    anchor = await latest_count(db)
    since = (anchor or {}).get("entry_date") or ""
    # one day of slack for timestamps stored in UTC (an IST morning is the previous UTC day)
    since_utc = (datetime.fromisoformat(since) - timedelta(days=1)).date().isoformat() if since else ""
    lines = []

    # cash out — expenses entered as paid in cash
    q = {"entry_type": {"$in": list(CASH_OUT_TYPES)}, "paid_by": "cash"}
    if since:
        q["entry_date"] = {"$gte": since}
    async for e in db.account_entries.find(q):
        day = e.get("entry_date") or ""
        if _after(day, e.get("created_at"), anchor):
            lines.append({"date": day, "dir": "out", "amount": round(float(e.get("amount") or 0), 2),
                          "what": e.get("description") or OUT_LABEL.get(e["entry_type"], "Expense"),
                          "kind": OUT_LABEL.get(e["entry_type"], "Expense"), "ref": str(e["_id"]), "by": e.get("entered_by", ""),
                          "created_at": e.get("created_at") or ""})

    # cash in — direct sales (payments taken at the counter and later), not on cancelled/returned sales
    sq = {"payments": {"$elemMatch": {"mode": "cash"}}, "status": {"$nin": ["cancelled", "returned"]}}
    if since:
        sq["$or"] = [{"sale_date": {"$gte": since}}, {"payments.date": {"$gte": since_utc}}]
    async for s in db.sales.find(sq, {"payments": 1, "sale_date": 1, "created_at": 1, "invoice_number": 1, "customer.name": 1}):
        for p in s.get("payments") or []:
            if (p.get("mode") or "").lower() != "cash":
                continue
            stamp = p.get("date") or s.get("created_at") or s.get("sale_date")
            day = _ist_day(stamp) or s.get("sale_date") or ""
            created = p.get("date") if p.get("date") and len(str(p.get("date"))) > 10 else s.get("created_at") or ""
            if _after(day, created, anchor):
                lines.append({"date": day, "dir": "in", "amount": round(float(p.get("amount") or 0), 2),
                              "what": f"Sale {s.get('invoice_number', '')} — {(s.get('customer') or {}).get('name', '')}".strip(" —"),
                              "kind": "Direct sale", "ref": str(s["_id"]), "created_at": created})

    # cash in — project payments
    pq = {"payment_method": "cash"}
    if since:
        pq["created_at"] = {"$gte": since_utc}
    async for p in db.payments.find(pq):
        day = _ist_day(p.get("created_at"))
        if _after(day, p.get("created_at"), anchor):
            lines.append({"date": day, "dir": "in", "amount": round(float(p.get("amount") or 0), 2),
                          "what": p.get("notes") or "Project payment", "kind": "Project payment", "ref": p.get("project_id"),
                          "by": p.get("recorded_by_name", ""), "created_at": p.get("created_at") or ""})

    # cash in — customer credit payments (the ones for a direct sale are already on the sale above)
    cq = {"payment_method": "cash"}
    if since:
        cq["created_at"] = {"$gte": since_utc}
    credit_pays = await db.credit_payments.find(cq).to_list(5000)
    ids = list({ObjectId(c["credit_id"]) for c in credit_pays if ObjectId.is_valid(c.get("credit_id") or "")})
    credits = {str(c["_id"]): c async for c in db.customer_credits.find({"_id": {"$in": ids}}, {"reference_type": 1, "customer_name": 1, "invoice_number": 1})}
    for c in credit_pays:
        cr = credits.get(c.get("credit_id"))
        if cr is None or cr.get("reference_type") == "sale":
            continue
        day = _ist_day(c.get("created_at"))
        if _after(day, c.get("created_at"), anchor):
            lines.append({"date": day, "dir": "in", "amount": round(float(c.get("amount") or 0), 2),
                          "what": f"Credit payment — {cr.get('customer_name') or ''}".strip(" —"), "kind": "Customer credit",
                          "ref": c.get("credit_id"), "by": c.get("recorded_by", ""), "created_at": c.get("created_at") or ""})

    cash_in = round(sum(x["amount"] for x in lines if x["dir"] == "in"), 2)
    cash_out = round(sum(x["amount"] for x in lines if x["dir"] == "out"), 2)
    counted = round(float(anchor.get("amount") or 0), 2) if anchor else 0.0
    out = {
        "amount": round(counted + cash_in - cash_out, 2),
        "counted": counted if anchor else None,
        "counted_on": (anchor or {}).get("entry_date"),
        "counted_by": (anchor or {}).get("entered_by", ""),
        "cash_in": cash_in, "cash_out": cash_out,
        "movements": len(lines),
    }
    if with_lines:
        lines.sort(key=lambda x: (x["date"], x.get("created_at") or ""))
        bal = counted
        for x in lines:
            bal = round(bal + (x["amount"] if x["dir"] == "in" else -x["amount"]), 2)
            x["balance"] = bal
            x.pop("created_at", None)
        out["lines"] = lines[-500:]
    return out


async def cash_summary_card(db) -> dict:
    """The shape the Accounts page and the CEO report have always read for cash_on_hand, plus the breakdown."""
    book = await cash_book(db)
    anchor = await latest_count(db)
    return {
        "amount": book["amount"],
        "entry_date": (anchor or {}).get("entry_date"),
        "description": (anchor or {}).get("description", ""),
        "entered_by": (anchor or {}).get("entered_by", ""),
        "updated_at": (anchor or {}).get("updated_at") or (anchor or {}).get("created_at"),
        "auto": True,
        "counted": book["counted"], "counted_on": book["counted_on"],
        "cash_in": book["cash_in"], "cash_out": book["cash_out"], "movements": book["movements"],
    }
