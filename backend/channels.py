"""Where customers come from — one list for leads, sales and marketing spend.

There were three lists (leads said "meta_ads", spend said "meta", sales said "exhibitions" and leads "exhibition"), so the money
spent on a channel never met the customers it brought.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from dates import ist_day

LABEL = {
    "google_ads": "Google ads", "meta_ads": "Facebook / Instagram ads", "website": "Website", "whatsapp": "WhatsApp", "phone": "Phone call", "walk_in": "Walk-in", "referral": "Referral",
    "existing": "Existing customer", "partner": "Dealer / partner", "indiamart": "IndiaMART", "justdial": "JustDial", "exhibition": "Exhibition / event", "field": "Field visit", "hoardings": "Hoardings",
    "print": "Newspaper / print", "tv_radio": "TV / radio", "other": "Other",
}
SAME = {"meta": "meta_ads", "facebook": "meta_ads", "instagram": "meta_ads", "google": "google_ads", "organic": "website", "website_seo": "website", "seo": "website", "online": "website", "exhibitions": "exhibition",
        "local_events": "exhibition", "event": "exhibition", "events": "exhibition", "field_marketing": "field", "telecalling": "phone", "call": "phone", "walkin": "walk_in", "walk-in": "walk_in", "direct": "walk_in",
        "friend": "referral", "newspaper": "print", "tv": "tv_radio", "radio": "tv_radio", "hoarding": "hoardings", "dealer": "partner"}
FREE = ("referral", "website", "existing", "walk_in", "phone", "partner")          # customers no advertising money was spent on
UNKNOWN = "unknown"


def channel(v: Any) -> Optional[str]:
    """The channel a typed or older word means; None when it says nothing."""
    k = str(v or "").strip().lower().replace(" ", "_")
    if not k or k in ("-", "none", "unattributed", "unknown"):
        return None
    return k if k in LABEL else SAME.get(k) or SAME.get(k.replace("_", "")) or "other"


def label(k: Any) -> str:
    return "Not recorded" if k in (None, "", UNKNOWN) else LABEL.get(k) or str(k).replace("_", " ").capitalize()


async def first_heard(db, loc: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    """{customer: channel}: how each customer first reached us — their earliest lead, else what was picked on a project or a sale."""
    from crm import channel_of
    from money import customer_key
    out: Dict[str, str] = {}
    async for x in db.website_leads.find({"merged_into": {"$exists": False}}, {"name": 1, "phone": 1, "channel": 1, "source": 1, "created_at": 1}).sort("created_at", 1):
        out.setdefault(customer_key(x.get("name"), x.get("phone")), channel_of(x))
    async for p in db.projects.find({"deleted_at": {"$exists": False}}, {"customer": 1, "lead_source": 1, "custom_fields.lead_source": 1, "custom_fields.customer.referral_source": 1}).sort("created_at", 1):
        cf, c = p.get("custom_fields") or {}, p.get("customer") or {}
        ch = channel(p.get("lead_source")) or channel(cf.get("lead_source")) or channel((cf.get("customer") or {}).get("referral_source"))
        if ch:
            out.setdefault(customer_key(c.get("name"), c.get("phone")), ch)
    async for s in db.sales.find({"lead_source": {"$nin": [None, ""]}}, {"customer": 1, "lead_source": 1}).sort("sale_date", 1):
        c = s.get("customer") or {}
        if channel(s["lead_source"]):
            out.setdefault(customer_key(c.get("name"), c.get("phone")), channel(s["lead_source"]))
    return out


async def spend(db, start: Optional[str], end: Optional[str], loc: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Marketing expenses of a period, each with its channel in the one list."""
    from money import _in_branch
    q: Dict[str, Any] = {"entry_type": "marketing_expense"}
    if start or end:
        q["entry_date"] = {k: v for k, v in (("$gte", start), ("$lte", (end or "") + "T23:59:59" if end else None)) if v}
    return [{"day": ist_day(e.get("entry_date")), "amount": float(e.get("amount") or 0), "channel": channel(e.get("marketing_channel")) or "other", "campaign": e.get("campaign_name") or "",
             "district": e.get("target_district") or "", "note": e.get("description") or ""} async for e in db.account_entries.find(q) if _in_branch(loc or {}, e.get("location_id"))]


def by(rows: Iterable[Dict[str, Any]], key: str, amount: str = "amount") -> Dict[str, float]:
    out: Dict[str, float] = {}
    for r in rows:
        out[r[key]] = round(out.get(r[key], 0.0) + float(r[amount] or 0), 2)
    return out
