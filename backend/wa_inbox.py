"""WhatsApp chats: what customers write, what we write from the phone (WhatsApp sends us a copy) and what is sent from here, in one place.

wa_chats     {_id: phone "919876543210", name, last_at, last_text, last_dir, last_via, unread, window_until, no_auto}
wa_messages  {_id: WhatsApp's id, phone, dir: in | out, via: app | erp | auto | old, type, text, file, at, status, error, by, template, auto, about}
wa_contacts  {_id: phone, name}: the phone's own address book
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError

import notify
import wa_client
from dates import now_iso, today_ist
from money import phone_key
from website import OPEN_STATUSES, STATUSES, mobile

logger = logging.getLogger("whatsapp")
FILES = {"image": "Photo", "video": "Video", "audio": "Voice message", "voice": "Voice message", "document": "Document", "sticker": "Sticker"}
RANK = {"sent": 1, "delivered": 2, "read": 3, "failed": 4}
STOP = {"stop", "unsubscribe", "stop messages", "நிறுத்து", "நிறுத்தவும்"}
FREE_HOURS = 24          # free text is allowed this long after their last message


def number(v: Any) -> str:
    """919876543210 from however it was typed; "" when it can't be a phone number."""
    m = mobile(v)
    d = re.sub(r"\D", "", str(v or ""))
    return f"91{m}" if m else d if 8 <= len(d) <= 15 else ""


def ten(phone: str) -> str:
    return phone[2:] if len(phone) == 12 and phone.startswith("91") else phone


def nice_number(phone: str) -> str:
    return f"{phone[2:7]} {phone[7:]}" if len(phone) == 12 and phone.startswith("91") else f"+{phone}"


def _when(ts: Any) -> str:
    try:
        return datetime.fromtimestamp(int(ts), timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return now_iso()


def content(m: Dict[str, Any]) -> Dict[str, Any]:
    """{type, text, file}: what a message says, in words where WhatsApp has something else."""
    kind = str(m.get("type") or "text")
    x = m.get(kind) if isinstance(m.get(kind), dict) else {}
    if kind == "text":
        return {"type": "text", "text": str(x.get("body") or "")[:4096]}
    if kind in FILES:
        return {"type": kind, "text": str(x.get("caption") or "")[:1024], "file": {"id": x.get("id"), "mime": str(x.get("mime_type") or "").split(";")[0], "name": x.get("filename") or FILES[kind]}}
    if kind == "location":
        spot = ", ".join(str(v) for v in (x.get("name"), x.get("address")) if v)
        return {"type": "location", "text": spot or "Location", "map": f"https://maps.google.com/?q={x.get('latitude')},{x.get('longitude')}"}
    if kind == "contacts":
        people_ = m.get("contacts") or []
        return {"type": "contacts", "text": "Contact: " + "; ".join(f"{(c.get('name') or {}).get('formatted_name') or 'Someone'} {', '.join(p.get('phone') or '' for p in c.get('phones') or [])}".strip() for c in people_[:5])}
    if kind == "button":
        return {"type": "text", "text": str(x.get("text") or "")}
    if kind == "interactive":
        return {"type": "text", "text": str(((x.get("button_reply") or x.get("list_reply") or x.get("nfm_reply") or {}).get("title")) or "Answered a question")}
    return {"type": "other", "text": "Something that shows only on the phone"}


def says(doc: Dict[str, Any]) -> str:
    """One line for the list of chats and the bell."""
    return (doc.get("text") or (doc.get("file") or {}).get("name") or FILES.get(doc.get("type"), "Message")).replace("\n", " ")[:160]


# ───────────── keeping messages ─────────────
async def _touch(db, doc: Dict[str, Any], name: Optional[str], live: bool) -> None:
    phone, at = doc["phone"], doc["at"]
    upd: Dict[str, Any] = {"$setOnInsert": {"made_at": now_iso()}}
    if live and doc["dir"] == "in":
        upd["$inc"] = {"unread": 1}
        upd["$max"] = {"window_until": (datetime.fromisoformat(at) + timedelta(hours=FREE_HOURS)).isoformat()}
    elif live and doc["via"] != "auto":
        upd["$set"] = {"unread": 0}          # we answered, here or on the phone
    try:
        await db.wa_chats.update_one({"_id": phone}, upd, upsert=True)
    except DuplicateKeyError:          # two first messages at the same moment
        await db.wa_chats.update_one({"_id": phone}, upd)
    await db.wa_chats.update_one({"_id": phone, "$or": [{"last_at": {"$lte": at}}, {"last_at": {"$exists": False}}]}, {"$set": {"last_at": at, "last_text": says(doc), "last_dir": doc["dir"], "last_via": doc["via"]}})
    if name:
        await db.wa_chats.update_one({"_id": phone}, {"$set": {"name": str(name)[:80]}})


async def keep(db, doc: Dict[str, Any], name: Optional[str] = None, live: bool = True) -> bool:
    """Saves a message once, however often WhatsApp brings it. False when it was here already."""
    try:
        await db.wa_messages.insert_one(dict(doc))
    except DuplicateKeyError:          # here already, or only its "delivered", which can overtake the message itself
        r = await db.wa_messages.update_one({"_id": doc["_id"], "at": {"$exists": False}}, {"$set": {k: v for k, v in doc.items() if k not in ("_id", "status")}})
        if not r.modified_count:
            return False
    await _touch(db, doc, name, live)
    return True


# ───────────── what WhatsApp brings ─────────────
async def take(db, payload: Dict[str, Any], get_permissions=None) -> None:
    """Everything one delivery holds. One part that fails doesn't stop the others."""
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            v = change.get("value") if isinstance(change.get("value"), dict) else {}
            do = {"messages": _live, "smb_message_echoes": _echoes, "history": _history, "smb_app_state_sync": _contacts, "account_update": _account, "message_template_status_update": _template}.get(change.get("field"))
            if do:
                try:
                    await do(db, v, get_permissions)
                except Exception as e:  # noqa: BLE001
                    logger.warning("WhatsApp %s: %s", change.get("field"), e, exc_info=True)
    await db.whatsapp_settings.update_one({"_id": "main"}, {"$set": {"last_in_at": now_iso()}})


async def _live(db, v: Dict[str, Any], get_permissions) -> None:
    names = {str(c.get("wa_id") or ""): (c.get("profile") or {}).get("name") for c in v.get("contacts") or []}
    line = re.sub(r"\D", "", str((v.get("metadata") or {}).get("display_phone_number") or ""))
    if line:
        await db.whatsapp_settings.update_one({"_id": "main", "number": {"$in": [None, ""]}}, {"$set": {"number": line}})
    for m in v.get("messages") or []:
        phone = number(m.get("from"))
        if not phone or not m.get("id"):
            continue
        if m.get("type") == "reaction":
            await db.wa_messages.update_one({"_id": (m.get("reaction") or {}).get("message_id")}, {"$set": {"reaction": (m.get("reaction") or {}).get("emoji") or None}})
            continue
        doc = {"_id": m["id"], "phone": phone, "dir": "in", "via": "app", **content(m), "at": _when(m.get("timestamp")), "reply_to": (m.get("context") or {}).get("id")}
        name = names.get(str(m.get("from"))) or None
        if await keep(db, doc, name):
            if doc["text"].strip().lower() in STOP:
                await db.wa_chats.update_one({"_id": phone}, {"$set": {"no_auto": True}})
            await _new_message(db, phone, name, doc, get_permissions)
    for st in v.get("statuses") or []:
        await _status(db, st)


async def _status(db, st: Dict[str, Any]) -> None:
    new, id_ = st.get("status"), st.get("id")
    if new not in RANK or not id_:
        return
    upd = {"status": new, **({"error": wa_client.why((st.get("errors") or [{}])[0])} if new == "failed" else {})}
    if not await db.wa_messages.find_one({"_id": id_}, {"_id": 1}):
        try:
            await db.wa_messages.insert_one({"_id": id_, **upd})          # the message itself is saved a moment later (keep)
            return
        except DuplicateKeyError:
            pass
    await db.wa_messages.update_one({"_id": id_, "status": {"$in": [k for k, n in RANK.items() if n < RANK[new]] + [None]}}, {"$set": upd})


async def _echoes(db, v: Dict[str, Any], _) -> None:
    """What was sent from the phone."""
    for m in v.get("message_echoes") or []:
        phone = number(m.get("to"))
        if not phone or not m.get("id"):
            continue
        if m.get("type") == "revoke":
            await db.wa_messages.update_one({"_id": (m.get("revoke") or {}).get("original_message_id")}, {"$set": {"taken_back": True}})
            continue
        if m.get("type") == "reaction":
            continue
        doc = {"_id": m["id"], "phone": phone, "dir": "out", "via": "app", **content(m), "at": _when(m.get("timestamp")), "status": "sent"}
        if await keep(db, doc):
            await _we_wrote(db, doc)
    await db.whatsapp_settings.update_one({"_id": "main"}, {"$set": {"app_seen_at": now_iso()}})


async def _history(db, v: Dict[str, Any], _) -> None:
    """The chats of the last months, brought once after linking. They are never unread and never make a lead."""
    state: Dict[str, Any] = {}
    for h in v.get("history") or []:
        if h.get("errors"):
            state = {"history": {"state": "declined"}}          # "don't share" was chosen on the phone
            continue
        for t in h.get("threads") or []:
            phone = number(t.get("id"))
            for m in t.get("messages") or []:
                if not phone or not m.get("id") or m.get("type") in ("reaction", "revoke"):
                    continue
                mine = number(m.get("from")) != phone
                status = str((m.get("history_context") or {}).get("status") or "").lower()
                await keep(db, {"_id": m["id"], "phone": phone, "dir": "out" if mine else "in", "via": "old", **content(m), "at": _when(m.get("timestamp")), **({"status": status if status in RANK else "sent"} if mine else {})}, live=False)
        meta = h.get("metadata") or {}
        done = int(meta.get("progress") or 0)
        state = {"history": {"state": "done" if done >= 100 else "coming", "progress": done}}
    if state:
        await db.whatsapp_settings.update_one({"_id": "main"}, {"$set": state})


async def _contacts(db, v: Dict[str, Any], _) -> None:
    """The names in the phone's address book."""
    for x in v.get("state_sync") or []:
        c = x.get("contact") or {}
        phone, name = number(c.get("phone_number")), str(c.get("full_name") or c.get("first_name") or "").strip()[:80]
        if not phone:
            continue
        if x.get("action") == "remove":
            await db.wa_contacts.delete_one({"_id": phone})
        elif name:
            await db.wa_contacts.update_one({"_id": phone}, {"$set": {"name": name}}, upsert=True)


async def _account(db, v: Dict[str, Any], get_permissions) -> None:
    event = str(v.get("event") or "")
    if event not in ("PARTNER_REMOVED", "ACCOUNT_DELETED", "DISABLED_UPDATE", "ACCOUNT_RESTRICTION", "ACCOUNT_VIOLATION"):
        return
    gone = event in ("PARTNER_REMOVED", "ACCOUNT_DELETED")
    words = "The number was unlinked on the phone, or in the WhatsApp account" if gone else "WhatsApp has limited the account. Look at it in Meta Business Suite"
    await db.whatsapp_settings.update_one({"_id": "main"}, {"$set": {"problem": words, **({"on": False} if gone else {})}})
    admins = [str(u["_id"]) async for u in db.users.find({"role": "admin", "active": {"$ne": False}}, {"_id": 1})]
    await notify.plan(db, kind="whatsapp_line", source_type="whatsapp", source_id="main", user_ids=admins, title="WhatsApp needs a look", message=words + ".", link="/dashboard/whatsapp?tab=connection", tag=f"{event}-{today_ist()}")


async def _template(db, v: Dict[str, Any], _) -> None:
    name, lang, event = v.get("message_template_name"), v.get("message_template_language"), str(v.get("event") or "").lower()
    if name and event:
        await db.wa_templates.update_one({"_id": f"{name}:{lang}"}, {"$set": {"status": event, "reason": None if event == "approved" else v.get("reason")}})


# ───────────── who it is ─────────────
async def people(db, phone: Optional[str] = None) -> Dict[str, List[Dict[str, Any]]]:
    """{ten digits: [{name, what, link, kind}]}: everything we know about a number, the most telling first."""
    out: Dict[str, List[Dict[str, Any]]] = {}
    only = phone_key(phone) if phone else None

    def add(tel, name, kind, what, link, **more):
        k = phone_key(tel)
        if k and (not only or k == only):
            out.setdefault(k, []).append({"name": str(name or "").strip(), "kind": kind, "what": what, "link": link, **more})
    q = {"phone": {"$regex": f"{only}$"}} if only else {}
    async for x in db.website_leads.find({**q, "merged_into": {"$exists": False}}, {"name": 1, "phone": 1, "status": 1, "assigned_to": 1, "kind": 1}).sort("created_at", -1):
        add(x.get("phone"), x.get("name"), "lead" if x.get("status") in OPEN_STATUSES else "old_lead", f"{'Lead' if x.get('status') in OPEN_STATUSES else 'Old lead'}, {STATUSES.get(x.get('status'), 'new').lower()}", f"/dashboard/leads?lead={x['_id']}", id=str(x["_id"]), owner=x.get("assigned_to"))
    async for p in db.projects.find({"deleted_at": {"$exists": False}}, {"customer.name": 1, "customer.phone": 1, "reference_number": 1, "status": 1}).sort("created_at", -1):
        add((p.get("customer") or {}).get("phone"), (p.get("customer") or {}).get("name"), "customer", f"Project {p.get('reference_number') or ''}, {str(p.get('status') or 'draft').replace('_', ' ')}", f"/dashboard/projects/{p['_id']}")
    async for c in db.amc_contracts.find({"status": {"$ne": "cancelled"}}, {"customer_name": 1, "contact": 1, "contract_number": 1}).sort("created_at", -1):
        add(c.get("contact"), c.get("customer_name"), "customer", f"Maintenance contract {c.get('contract_number') or ''}".strip(), f"/dashboard/amc?contract={c['_id']}")
    async for s in db.sales.find({"status": {"$ne": "cancelled"}}, {"customer.name": 1, "customer.phone": 1, "invoice_number": 1}).sort("created_at", -1):
        add((s.get("customer") or {}).get("phone"), (s.get("customer") or {}).get("name"), "customer", f"Sale {s.get('invoice_number') or ''}".strip(), f"/dashboard/sales?sale={s['_id']}")
    async for c in db.customer_credits.find({"reference_type": {"$ne": "sale"}}, {"customer_name": 1, "customer_phone": 1, "invoice_ref": 1}):
        add(c.get("customer_phone"), c.get("customer_name"), "customer", f"Due {c.get('invoice_ref') or ''}".strip(), f"/dashboard/credits?section=dues&due={c['_id']}")
    async for v in db.vendors.find({}, {"name": 1, "phone": 1}):
        add(v.get("phone"), v.get("name"), "supplier", "Supplier", f"/dashboard/vendors?vendor={v['_id']}")
    async for p in db.partners.find({}, {"name": 1, "phone": 1}):
        add(p.get("phone"), p.get("name"), "supplier", "Subcontractor", "/dashboard/partners")
    async for u in db.users.find({}, {"name": 1, "phone": 1}):
        add(u.get("phone"), u.get("name"), "team", "One of us", None)
    order = {"team": 0, "lead": 1, "customer": 2, "supplier": 3, "old_lead": 4}
    for v in out.values():
        v.sort(key=lambda x: order[x["kind"]])
    return out


async def _new_message(db, phone: str, name: Optional[str], doc: Dict[str, Any], get_permissions) -> None:
    """A new number becomes a lead; a lead that writes is called sooner; the person who looks after them is told."""
    known = (await people(db, phone)).get(ten(phone)) or []
    lead = next((k for k in known if k["kind"] == "lead"), None)
    if lead:
        await _lead_wrote(db, lead["id"], doc)
    elif not known and mobile(phone) and (await wa_client.load(db)).get("new_leads", True):
        lead = await make_lead(db, phone, name, says(doc), get_permissions=get_permissions)
    last = await db.wa_messages.find_one({"phone": phone, "via": "erp", "by_id": {"$nin": [None, ""]}}, sort=[("at", -1)])
    who = {x for x in ((lead or {}).get("owner"), (last or {}).get("by_id")) if x}
    chat = await db.wa_chats.find_one({"_id": phone}, {"unread": 1}) or {}
    if who and chat.get("unread", 0) <= 1:          # one bell for a burst of messages
        await notify.plan(db, kind="whatsapp", source_type="wa_chat", source_id=phone, user_ids=who, title=f"{(known[0]['name'] if known else '') or name or nice_number(phone)} wrote on WhatsApp", message=says(doc), link=f"/dashboard/whatsapp?chat={phone}", tag=doc["_id"][-40:])


async def _lead_wrote(db, lead_id: str, doc: Dict[str, Any]) -> None:
    import follow_ups
    from bson import ObjectId
    x = await db.website_leads.find_one({"_id": ObjectId(lead_id)})
    today = today_ist().isoformat()
    if not x or any(a.get("type") == "wa_in" and str(a.get("day")) == today for a in x.get("activity") or []):
        return          # once a day is enough on the timeline; the chat has the rest
    now = now_iso()
    await db.website_leads.update_one({"_id": x["_id"]}, {"$set": {"needs_attention": True, "updated_at": now, "last_submitted_at": now}, "$push": {"activity": {"at": now, "day": today, "by": "WhatsApp", "type": "wa_in", "text": f"Wrote on WhatsApp: {says(doc)}"}}})
    await follow_ups.give_day(db, x, "They wrote on WhatsApp", sooner=True)


async def _we_wrote(db, doc: Dict[str, Any], user: Optional[Dict[str, Any]] = None) -> None:
    """An answer to an open lead, from here or from the phone, counts as a contact: once a day on its timeline."""
    x = await db.website_leads.find_one({"phone": ten(doc["phone"]), "status": {"$in": list(OPEN_STATUSES)}, "merged_into": {"$exists": False}}, sort=[("created_at", -1)])
    if not x:
        return
    now, today, by = now_iso(), today_ist().isoformat(), (user or {}).get("name") or "Phone"
    upd: Dict[str, Any] = {"$set": {"needs_attention": False, "updated_at": now, "last_contacted_at": now}}
    if not any(a.get("type") == "whatsapp" and str(a.get("day")) == today for a in x.get("activity") or []):
        log = [{"at": now, "day": today, "by": by, "by_id": (user or {}).get("id"), "type": "whatsapp", "text": f"WhatsApp: {says(doc)}"}]
        if x.get("status") == "new":
            upd["$set"]["status"] = "contacted"
            log.append({"at": now, "by": by, "by_id": (user or {}).get("id"), "type": "status", "text": f"Moved to {STATUSES['contacted']}"})
        upd.update({"$push": {"activity": {"$each": log}}, "$inc": {"contact_count": 1}})
    if user and not x.get("assigned_to"):          # whoever answers a lead nobody has takes it
        upd["$set"].update({"assigned_to": user["id"], "assigned_to_name": by})
    await db.website_leads.update_one({"_id": x["_id"]}, upd)


async def make_lead(db, phone: str, name: Optional[str], text: str, by: Optional[Dict[str, Any]] = None, get_permissions=None) -> Dict[str, Any]:
    import follow_ups
    from crm import next_lead_number
    now, who = now_iso(), (by or {}).get("name") or "WhatsApp"
    name = str(name or "").strip()[:80]
    doc = {"number": await next_lead_number(db), "name": name, "phone": ten(phone), "email": "", "kind": "other", "channel": "whatsapp", "source": "whatsapp", "message": text[:2000], "status": "new", "needs_attention": True, "submissions": 1, "heat": "warm",
           "assigned_to": (by or {}).get("id"), "assigned_to_name": (by or {}).get("name"), "created_by": (by or {}).get("id"), "created_by_name": who, "location_id": (by or {}).get("default_location_id"), "created_at": now, "updated_at": now, "last_submitted_at": now,
           "contact_count": 0, "quote_count": 0, "activity": [{"at": now, "day": today_ist().isoformat(), "by": who, "type": "wa_in", "text": f"Wrote on WhatsApp: {text[:160]}"}]}
    doc["_id"] = (await db.website_leads.insert_one(doc)).inserted_id
    await follow_ups.give_day(db, doc, "New on WhatsApp")
    if get_permissions and not by:
        users = await notify.users_who_can(db, get_permissions, "module_leads", "view")
        await notify.plan(db, kind="website_lead", source_type="website_lead", source_id=str(doc["_id"]), user_ids=users, title=f"New enquiry on WhatsApp: {name or nice_number(phone)}", message=text, link=f"/dashboard/leads?lead={doc['_id']}", tag="submission-1")
    return {"id": str(doc["_id"]), "kind": "lead", "name": name, "what": "Lead, new", "link": f"/dashboard/leads?lead={doc['_id']}", "owner": doc["assigned_to"]}


# ───────────── writing to them ─────────────
def is_open(chat: Optional[Dict[str, Any]]) -> bool:
    return str((chat or {}).get("window_until") or "") > now_iso()


async def line(db) -> wa_client.Line:
    s = await wa_client.load(db)
    if not s.get("on"):
        raise HTTPException(status_code=409, detail="WhatsApp isn’t linked yet. An admin links it on the WhatsApp page, under Connection.")
    return wa_client.Line(s)


async def _sent(db, phone: str, kind: str, body: Dict[str, Any], shown: Dict[str, Any], user: Optional[Dict[str, Any]], **more) -> Dict[str, Any]:
    try:
        id_ = await (await line(db)).send(phone, kind, body)
    except wa_client.Refused as e:
        if e.code == 190:
            await db.whatsapp_settings.update_one({"_id": "main"}, {"$set": {"problem": e.words}})
        raise HTTPException(status_code=400, detail=e.words)
    doc = {"_id": id_, "phone": phone, "dir": "out", "via": "auto" if more.get("auto") else "erp", **shown, "at": now_iso(), "status": "sent", "by": (user or {}).get("name") or "Sensoper", "by_id": (user or {}).get("id"), **more}
    await keep(db, doc)
    if user:
        await _we_wrote(db, doc, user)
    return doc


async def write(db, user: Dict[str, Any], phone: str, text: str) -> Dict[str, Any]:
    """A message in our own words: only within 24 hours of theirs."""
    text = text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Write the message first")
    if not is_open(await db.wa_chats.find_one({"_id": phone})):
        raise HTTPException(status_code=409, detail=wa_client.WORDS[131047])
    return await _sent(db, phone, "text", {"body": text[:4096], "preview_url": True}, {"type": "text", "text": text[:4096]}, user)


async def write_file(db, user: Dict[str, Any], phone: str, name: str, mime: str, data: bytes, caption: str = "") -> Dict[str, Any]:
    if not is_open(await db.wa_chats.find_one({"_id": phone})):
        raise HTTPException(status_code=409, detail=wa_client.WORDS[131047])
    kind = "image" if mime in ("image/jpeg", "image/png") else "video" if mime in ("video/mp4", "video/3gpp") else "document"
    try:
        media = await (await line(db)).upload(name, mime, data)
    except wa_client.Refused as e:
        raise HTTPException(status_code=400, detail=e.words)
    body = {"id": media, **({"caption": caption[:1024]} if caption else {}), **({"filename": name} if kind == "document" else {})}
    return await _sent(db, phone, kind, body, {"type": kind, "text": caption[:1024], "file": {"id": media, "mime": mime, "name": name}}, user)


def fill(words: str, params: List[str]) -> str:
    for n, p in enumerate(params, 1):
        words = words.replace("{{%d}}" % n, p)
    return words


def clean_param(v: Any) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:300] or "-"          # WhatsApp refuses line breaks and long gaps in what fills a message


async def send_template(db, phone: str, name: str, language: str, params: List[Any], user: Optional[Dict[str, Any]] = None, auto: Optional[str] = None, about: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """An approved message: allowed at any time, and WhatsApp charges for it."""
    t = await db.wa_templates.find_one({"_id": f"{name}:{language}"})
    if not t or t.get("status") != "approved":
        raise HTTPException(status_code=409, detail="WhatsApp hasn’t approved this message yet. It is on the Connection tab.")
    if len(params) != (t.get("params") or 0):
        raise HTTPException(status_code=400, detail=f"Fill in all {t.get('params')} parts of the message")
    filled = [clean_param(p) for p in params]
    body = {"name": name, "language": {"code": language}, **({"components": [{"type": "body", "parameters": [{"type": "text", "text": p} for p in filled]}]} if filled else {})}
    return await _sent(db, phone, "template", body, {"type": "template", "text": fill(t.get("words") or "", filled), "template": name}, user, **({"auto": auto} if auto else {}), **({"about": about} if about else {}))


async def name_for(db, phone: str, chat: Optional[Dict[str, Any]] = None, known: Optional[List[Dict[str, Any]]] = None) -> str:
    c = await db.wa_contacts.find_one({"_id": phone})
    return next((k["name"] for k in known or [] if k["name"]), "") or (c or {}).get("name") or (chat or {}).get("name") or nice_number(phone)


async def ensure_indexes(db) -> None:
    await db.wa_messages.create_index([("phone", 1), ("at", -1)])
    await db.wa_chats.create_index([("last_at", -1)])

