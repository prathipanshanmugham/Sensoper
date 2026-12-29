"""Messages WhatsApp lets us send at any time (it approves the words first), and the reminders that go out by themselves.

Every kind of reminder is off until somebody switches it on. Nobody gets two in a day, nobody who wrote STOP gets any, and a
customer who has promised a day, or asked for time, is left alone until then (collect.py decides that).
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

import collect
import money
import wa_client
import wa_inbox
from dates import IST, now_iso, to_day, today_ist
from follow_ups import working_days

logger = logging.getLogger("whatsapp")
LANGUAGES = {"en": "English", "ta": "Tamil"}
# {co} is the company's name. A message may not begin or end with a part that is filled in, nor have two of them side by side.
MESSAGES: Dict[str, Dict[str, Any]] = {
    "due": {"name": "sensoper_payment_due", "what": "Payment that is late", "parts": ["Name", "Amount", "Bill", "Since"], "example": ["Kumar", "₹30,000", "bill SL-0012", "12 Dec"],
            "en": "Hello {{1}}, this is a reminder from {co}. {{2}} is due for {{3}} since {{4}}. Please tell us here once it is paid. If you have paid already, thank you, and please ignore this message.",
            "ta": "வணக்கம் {{1}}, {co} நிறுவனத்திலிருந்து ஒரு நினைவூட்டல். நீங்கள் செலுத்த வேண்டிய {{2}} தொகை ({{3}}) {{4}} முதல் நிலுவையில் உள்ளது. செலுத்தியதும் இங்கே தெரிவிக்கவும். ஏற்கனவே செலுத்தியிருந்தால் நன்றி, இந்தச் செய்தியைப் பொருட்படுத்த வேண்டாம்."},
    "promise": {"name": "sensoper_promised_day", "what": "The day a payment was promised for", "parts": ["Name", "Amount", "Day"], "example": ["Kumar", "₹30,000", "2 Jan"],
                "en": "Hello {{1}}, this is {co}. You told us that {{2}} would be paid by {{3}}. Please reply here once it is sent, or tell us if you need help with the payment.",
                "ta": "வணக்கம் {{1}}, {co} நிறுவனத்திலிருந்து எழுதுகிறோம். {{2}} தொகையை {{3}} க்குள் செலுத்துவதாகச் சொல்லியிருந்தீர்கள். செலுத்தியதும் இங்கே தெரிவிக்கவும், உதவி தேவைப்பட்டாலும் சொல்லுங்கள்."},
    "visit": {"name": "sensoper_service_visit", "what": "Maintenance visit coming up", "parts": ["Name", "Day", "What for"], "example": ["Kumar", "2 Jan", "cleaning and checking"],
              "en": "Hello {{1}}, our engineer from {co} will come to your solar plant on {{2}} for {{3}}. Please reply here if another day suits you better.",
              "ta": "வணக்கம் {{1}}, {co} பொறியாளர் {{2}} அன்று {{3}} க்காக உங்கள் சோலார் அமைப்பைப் பார்க்க வருவார். வேறு நாள் வசதியாக இருந்தால் இங்கே தெரிவிக்கவும்."},
    "renewal": {"name": "sensoper_contract_ending", "what": "Maintenance contract ending", "parts": ["Name", "Contract", "Ends on"], "example": ["Kumar", "AMC-0012", "28 Jan"],
                "en": "Hello {{1}}, the maintenance contract {{2}} of your solar plant ends on {{3}}. Reply here and {co} will send you the details for the next year.",
                "ta": "வணக்கம் {{1}}, உங்கள் சோலார் பராமரிப்பு ஒப்பந்தம் ({{2}}) வரும் {{3}} அன்று முடிவடைகிறது. இங்கே பதில் அனுப்பினால், {co} அடுத்த ஆண்டுக்கான விவரங்களை அனுப்பும்."},
    "enquiry": {"name": "sensoper_enquiry_thanks", "what": "Thanks for an enquiry on the website", "parts": ["Name", "About", "We call"], "example": ["Kumar", "solar for your home", "today"],
                "en": "Hello {{1}}, thank you for asking {co} about {{2}}. We will call you {{3}}. You can also ask us anything here on WhatsApp.",
                "ta": "வணக்கம் {{1}}, {co} நிறுவனத்திடம் {{2}} பற்றிக் கேட்டதற்கு நன்றி. நாங்கள் உங்களை {{3}} அழைக்கிறோம். எந்தக் கேள்வியையும் இங்கே வாட்ஸ்அப்பிலும் கேட்கலாம்."},
    "talk": {"name": "sensoper_please_reply", "what": "To start a chat", "parts": ["Name", "About"], "example": ["Kumar", "your quotation"],
             "en": "Hello {{1}}, this is {co} about {{2}}. Please reply to this message, so that we can send you the details here.",
             "ta": "வணக்கம் {{1}}, {{2}} தொடர்பாக {co} நிறுவனத்திலிருந்து எழுதுகிறோம். விவரங்களை இங்கே அனுப்ப, இந்தச் செய்திக்கு பதில் அனுப்பவும்."},
    "day": {"name": "sensoper_day_summary", "what": "Summary of the day, for the owner", "parts": ["Day", "Sales", "Received", "Spent", "Profit", "In hand", "To look at"], "example": ["29 Dec", "₹1,20,000", "₹45,000", "₹8,500", "₹21,000", "cash ₹12,000, bank ₹2,10,000", "2 follow-ups are late"],
            "en": "Summary of {{1}} for {co}: sales {{2}}, received {{3}}, spent {{4}}, profit {{5}}. In hand: {{6}}. To look at: {{7}}. Open the Sensoper app for the details.",
            "ta": "{co} நிறுவனத்தின் {{1}} நாள் சுருக்கம்: விற்பனை {{2}}, வரவு {{3}}, செலவு {{4}}, லாபம் {{5}}. கையிருப்பு: {{6}}. கவனிக்க வேண்டியவை: {{7}}. விவரங்களுக்கு Sensoper செயலியைத் திறக்கவும்."},
}
AUTO = ("due", "promise", "visit", "renewal", "enquiry")
DEFAULTS = {"due": {"on": False, "every": 7, "most": 4}, "promise": {"on": False}, "visit": {"on": False}, "renewal": {"on": False}, "enquiry": {"on": False}}
KIND_TA = {"home": "வீட்டு சோலார்", "farm": "சோலார் பம்ப்", "business": "நிறுவன சோலார்", "battery": "பேட்டரி மற்றும் இன்வெர்ட்டர்", "service": "சோலார் பராமரிப்பு"}
KIND_EN = {"home": "solar for your home", "farm": "a solar pump", "business": "solar for your business", "battery": "a battery and inverter", "service": "solar maintenance", "shop_order": "your order"}
MOST_A_DAY = 200


def _utc(d: datetime) -> str:
    return d.astimezone(timezone.utc).isoformat()


def settings(s: Dict[str, Any]) -> Dict[str, Any]:
    kept = s.get("auto") or {}
    return {"language": s.get("language") if s.get("language") in LANGUAGES else "en", "hour": int(s.get("hour") or 10), **{k: {**v, **(kept.get(k) or {})} for k, v in DEFAULTS.items()}}


# ───────────── the approved messages ─────────────
def words_of(t: Dict[str, Any]) -> str:
    return next((str(c.get("text") or "") for c in t.get("components") or [] if str(c.get("type") or "").upper() == "BODY"), "")


async def refresh(db) -> int:
    """Reads the messages WhatsApp knows for this number, ours and any made at the partner."""
    try:
        rows = await (await wa_inbox.line(db)).templates()
    except wa_client.Refused as e:
        raise HTTPException(status_code=400, detail=e.words)
    seen = []
    for t in rows:
        words = words_of(t)
        parts = [c for c in t.get("components") or [] if str(c.get("type") or "").upper() in ("HEADER", "BUTTONS") and ("{{" in str(c) or str(c.get("format") or "TEXT").upper() != "TEXT")]
        id_ = f"{t.get('name')}:{t.get('language')}"
        seen.append(id_)
        await db.wa_templates.update_one({"_id": id_}, {"$set": {"name": t.get("name"), "language": t.get("language"), "status": str(t.get("status") or "").lower(), "category": str(t.get("category") or "").lower(), "words": words, "params": len(set(re.findall(r"\{\{\s*(\w+)\s*\}\}", words))),
                                                                 "simple": not parts and not re.search(r"\{\{\s*[A-Za-z]", words), "reason": t.get("rejected_reason") if t.get("rejected_reason") not in (None, "NONE") else None, "seen_at": now_iso()}}, upsert=True)
    await db.wa_templates.delete_many({"_id": {"$nin": seen}, "$or": [{"asked_at": {"$exists": False}}, {"asked_at": {"$lt": _utc(datetime.now(IST) - timedelta(days=1))}}]})
    return len(seen)


async def ask_approval(db) -> Dict[str, Any]:
    """Sends our own messages, in the language of the reminders, to WhatsApp for approval. The ones it knows already are left alone."""
    from companies import company_of
    s = await wa_client.load(db)
    lang, line = settings(s)["language"], await wa_inbox.line(db)
    co = str((await company_of(db)).get("company_name") or "Sensoper").strip()
    await refresh(db)
    asked, failed = 0, []
    for m in MESSAGES.values():
        id_ = f"{m['name']}:{lang}"
        t = await db.wa_templates.find_one({"_id": id_})
        if t and t.get("status") != "rejected":
            continue
        words = m[lang].replace("{co}", co)
        try:
            r = await line.ask_approval(m["name"], lang, words, m["example"])
        except wa_client.Refused as e:
            failed.append(f"{m['what']}: {e.words}")
            continue
        asked += 1
        await db.wa_templates.update_one({"_id": id_}, {"$set": {"name": m["name"], "language": lang, "status": str(r.get("status") or "pending").lower().replace("submitted", "pending"), "category": str(r.get("category") or "utility").lower(), "words": words,
                                                                 "params": len(m["parts"]), "simple": True, "reason": None, "asked_at": now_iso()}}, upsert=True)
    return {"asked": asked, "failed": failed}


async def listed(db) -> List[Dict[str, Any]]:
    """Our messages with where each stands, then the ones made at the partner."""
    from companies import company_of
    lang, co = settings(await wa_client.load(db))["language"], str((await company_of(db)).get("company_name") or "Sensoper").strip()
    have = {t["_id"]: t async for t in db.wa_templates.find({})}
    ours = {m["name"]: k for k, m in MESSAGES.items()}
    row = lambda t, k=None: {"name": t["name"], "language": t["language"], "status": t.get("status"), "words": t.get("words"), "params": t.get("params") or 0, "reason": t.get("reason"), "category": t.get("category"), "simple": t.get("simple", True),  # noqa: E731
                             "key": k, "what": MESSAGES[k]["what"] if k else t["name"].replace("_", " ").capitalize(), "parts": MESSAGES[k]["parts"] if k else [f"Part {n + 1}" for n in range(t.get("params") or 0)]}
    out = [row(have.get(f"{m['name']}:{lang}") or {"name": m["name"], "language": lang, "status": "not_asked", "words": m[lang].replace("{co}", co), "params": len(m["parts"])}, k) for k, m in MESSAGES.items()]
    return out + [row(t, ours.get(t["name"])) for t in have.values() if t["name"] not in ours or t["language"] != lang]


# ───────────── who gets one today ─────────────
async def _sent_lately(db, kind: str, since: str) -> Dict[str, List[Dict[str, Any]]]:
    out: Dict[str, List[Dict[str, Any]]] = {}
    async for m in db.wa_messages.find({"auto": kind, "at": {"$gte": since}}, {"phone": 1, "at": 1, "about": 1}):
        out.setdefault(m["phone"], []).append(m)
    return out


async def plan(db, only: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """The reminders of today: [{kind, phone, name, params, why, about, …}]. `only`: these kinds, switched on or not (to show what would go)."""
    s = settings(await wa_client.load(db))
    kinds = only if only is not None else [k for k in AUTO if s[k]["on"]]
    today, out = today_ist(), []
    ta, day = s["language"] == "ta", collect.nice
    since = lambda n: _utc(datetime.now(IST) - timedelta(days=n))  # noqa: E731
    if {"due", "promise"} & set(kinds):
        rows = (await collect.customers(db))["rows"]
        before = await _sent_lately(db, "due", since(370))
        for r in rows:
            phone = wa_inbox.number(r["phone"])
            if not phone or r["state"] == "subsidy":
                continue
            p, late = r["promise"], [b for b in r["bills"] if b["overdue_days"] > 0]
            about = {"type": "customer", "id": r["key"]}
            if "promise" in kinds and p and p["result"] == "waiting" and p["promise_on"] == today.isoformat() and p["day"] != today.isoformat():
                out.append({"kind": "promise", "phone": phone, "name": r["name"], "params": [r["name"], money.money(p["promise_amount"]), "இன்று" if ta else "today"], "why": f"Promised {money.money(p['promise_amount'])} for today", "about": about})
            elif "due" in kinds and late and r["state"] == "today":
                got = sorted(m["at"] for m in before.get(phone) or [] if m["at"] >= str(late[0]["due_on"]))
                if len(got) >= int(s["due"]["most"]) or got and got[-1] > since(int(s["due"]["every"])) or (r["last"] or {}).get("day", "") > (today - timedelta(days=3)).isoformat():
                    continue          # enough of them, one not long ago, or somebody spoke to them in the last days
                bill = (f"{len(late)} பில்கள்" if ta else f"{len(late)} bills") if len(late) > 1 else str(late[0]["ref"] or ("பில்" if ta else "your bill"))
                out.append({"kind": "due", "phone": phone, "name": r["name"], "params": [r["name"], money.money(r["late"]), bill, day(late[0]["due_on"])], "why": f"{money.money(r['late'])} is {r['overdue_days']} days late" + (f", reminder {len(got) + 1} of {s['due']['most']}" if got else ""), "about": about, "row": r})
    if "visit" in kinds:
        async for n in db.notifications.find({"channel": "outbox", "audience": "customer", "status": "pending", "notify_at": {"$lte": now_iso()}, "scheduled_date": {"$gte": today.isoformat()}}):
            phone = wa_inbox.number(n.get("phone"))
            if phone:
                out.append({"kind": "visit", "phone": phone, "name": n.get("customer_name") or "Customer", "params": [n.get("customer_name") or "Customer", day(n["scheduled_date"]), "பராமரிப்பு" if ta else "maintenance"], "why": f"Visit on {day(n['scheduled_date'])}", "about": {"type": "outbox", "id": str(n["_id"])}, "note": n["_id"]})
    if "renewal" in kinds:
        lately = await _sent_lately(db, "renewal", since(5))
        ends = {(today + timedelta(days=n)).isoformat() for n in (30, 7)}
        async for c in db.amc_contracts.find({"status": "active", "end_date": {"$in": sorted(ends)}}, {"customer_name": 1, "contact": 1, "contract_number": 1, "end_date": 1}):
            phone = wa_inbox.number(c.get("contact"))
            if phone and phone not in lately:
                out.append({"kind": "renewal", "phone": phone, "name": c.get("customer_name") or "Customer", "params": [c.get("customer_name") or "Customer", c.get("contract_number") or "AMC", day(c["end_date"])], "why": f"Contract ends on {day(c['end_date'])}", "about": {"type": "amc", "id": str(c["_id"])}})
    had = {m["phone"] async for m in db.wa_messages.find({"via": "auto", "at": {"$gte": _utc(datetime.combine(today, datetime.min.time(), tzinfo=IST))}}, {"phone": 1})}
    no = {c["_id"] async for c in db.wa_chats.find({"no_auto": True}, {"_id": 1})}
    first, keep = set(), []
    for x in out:
        if x["phone"] not in had and x["phone"] not in no and x["phone"] not in first:
            first.add(x["phone"])
            keep.append(x)
    return keep[:MOST_A_DAY]


async def _send(db, s: Dict[str, Any], x: Dict[str, Any]) -> None:
    await wa_inbox.send_template(db, x["phone"], MESSAGES[x["kind"]]["name"], s["language"], x["params"], auto=x["kind"], about=x["about"])
    if x["kind"] == "due":          # shown under Customer dues, and asked again by a person a few working days later
        next_on = (await working_days(db, today_ist() + timedelta(days=3), 1))[0].isoformat()
        await db.due_calls.insert_one(collect.record(x["row"], {"id": "whatsapp", "name": "WhatsApp, by itself"}, how="message", said="reminded", text="", promise_on=None, promise_amount=None, next_on=next_on))
    if x["kind"] == "visit":
        await db.notifications.update_one({"_id": x["note"]}, {"$set": {"status": "sent", "sent_by": "WhatsApp, by itself", "sent_at": now_iso()}})


async def send_now(db) -> Dict[str, Any]:
    """Sends today's reminders. What didn't go is kept with the reason, for the Reminders tab."""
    full = await wa_client.load(db)
    s = settings(full)
    sent, failed = 0, []
    for x in await plan(db):
        try:
            await _send(db, s, x)
            sent += 1
        except HTTPException as e:
            failed.append({"name": x["name"], "kind": x["kind"], "why": str(e.detail)})
            if e.status_code == 409 and sent == 0 and len(failed) > 20:
                break          # nothing is approved yet
    out = {"at": now_iso(), "sent": sent, "failed": failed[:30], "not_sent": len(failed)}
    await db.whatsapp_settings.update_one({"_id": "main"}, {"$set": {"last_run": out}})
    return out


async def hour(db) -> Optional[str]:
    """When today's reminders go: "10:00", or None when nothing is switched on or it is a day off."""
    s = await wa_client.load(db)
    a = settings(s)
    if not s.get("on") or not any(a[k]["on"] for k in AUTO if k != "enquiry"):
        return None
    today = today_ist()
    return f"{a['hour']:02d}:00" if (await working_days(db, today, 1))[0] == today else None


async def thank(db, lead: Dict[str, Any]) -> None:
    """A new enquiry on the website: thanks at once, and when we call. Never stands in the way of saving the lead."""
    try:
        full = await wa_client.load(db)
        s = settings(full)
        phone = wa_inbox.number(lead.get("phone"))
        if not full.get("on") or not s["enquiry"]["on"] or not phone or await db.wa_messages.find_one({"phone": phone, "auto": "enquiry", "at": {"$gte": _utc(datetime.now(IST) - timedelta(days=30))}}, {"_id": 1}):
            return
        if (await db.wa_chats.find_one({"_id": phone}) or {}).get("no_auto"):
            return
        ta, d = s["language"] == "ta", to_day(lead.get("follow_up_on")) or today_ist()
        gap = (d - today_ist()).days
        when = ("இன்று" if ta else "today") if gap <= 0 else ("நாளை" if ta else "tomorrow") if gap == 1 else (f"{collect.nice(d)} அன்று" if ta else f"on {collect.nice(d)}")
        about = (KIND_TA if ta else KIND_EN).get(lead.get("kind")) or ("சோலார்" if ta else "solar power")
        await wa_inbox.send_template(db, phone, MESSAGES["enquiry"]["name"], s["language"], [lead.get("name") or ("ஐயா / அம்மா" if ta else "there"), about, when], auto="enquiry", about={"type": "lead", "id": str(lead.get("_id") or "")})
    except Exception as e:  # noqa: BLE001
        logger.warning("WhatsApp thanks for an enquiry: %s", getattr(e, "detail", e))
