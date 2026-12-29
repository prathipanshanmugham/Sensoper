"""WhatsApp: the chats, the reminders that go by themselves, and linking the number. The rules are in wa_client, wa_inbox and wa_reminders."""

import json
import logging
import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

import collect
import money
import wa_client
import wa_inbox
import wa_reminders
from core import _storage_path, check_module_permission, create_audit_log, db, features, get_current_user, get_object, get_permissions, put_object, require_role
from dates import now_iso
from locations import location_scope_filter
from vault import encrypt_secret
from website import mobile

router = APIRouter()
logger = logging.getLogger("whatsapp")
SEND_TYPES = {"application/pdf", "image/jpeg", "image/png", "video/mp4", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "text/plain"}
INLINE = ("image/jpeg", "image/png", "image/webp", "application/pdf", "audio/ogg", "audio/mpeg", "audio/mp4", "audio/aac", "video/mp4")


class SendIn(BaseModel):
    text: Optional[str] = Field(None, max_length=4096)
    template: Optional[str] = None
    language: Optional[str] = None
    params: List[str] = []
    due_key: Optional[str] = None               # a reminder of money owed: kept under Customer dues as well


class ChatIn(BaseModel):
    no_auto: Optional[bool] = None
    name: Optional[str] = Field(None, max_length=80)


class LineIn(BaseModel):
    partner: str = "360dialog"
    key: Optional[str] = Field(None, max_length=1000)
    phone_number_id: Optional[str] = Field(None, max_length=40)
    waba_id: Optional[str] = Field(None, max_length=40)
    app_secret: Optional[str] = Field(None, max_length=200)
    number: Optional[str] = Field(None, max_length=20)


class AutoIn(BaseModel):
    language: Optional[str] = None
    hour: Optional[int] = Field(None, ge=8, le=19)
    new_leads: Optional[bool] = None
    auto: Dict[str, Dict[str, Any]] = {}


# ───────────── what WhatsApp brings (no login; the long key in the address is only known to WhatsApp) ─────────────
async def _hook(key: str) -> Dict[str, Any]:
    s = await wa_client.load(db)
    if not s.get("hook_key") or s["hook_key"] != key:
        raise HTTPException(status_code=404, detail="Not found")
    return s


@router.get("/public/whatsapp/{key}")
async def hook_check(key: str, request: Request):
    """Meta asks once whether this address is really ours."""
    s, q = await _hook(key), request.query_params
    if q.get("hub.mode") == "subscribe" and q.get("hub.verify_token") == s.get("verify_token"):
        return PlainTextResponse(q.get("hub.challenge") or "")
    raise HTTPException(status_code=403, detail="Wrong word")


@router.post("/public/whatsapp/{key}")
async def hook_take(key: str, request: Request, later: BackgroundTasks):
    s, body = await _hook(key), await request.body()
    if s.get("partner") == "meta" and s.get("app_secret_enc"):
        from vault import decrypt_secret
        if not wa_client.signed(decrypt_secret(s["app_secret_enc"]), body, request.headers.get("x-hub-signature-256")):
            raise HTTPException(status_code=403, detail="Wrong signature")
    try:
        payload = json.loads(body)
    except ValueError:
        raise HTTPException(status_code=400, detail="Not JSON")
    if isinstance(payload, dict):
        later.add_task(wa_inbox.take, db, payload, get_permissions)          # answered at once, as WhatsApp asks; saved right after
    return {"ok": True}


# ───────────── chats ─────────────
def _phone(v: str) -> str:
    p = wa_inbox.number(v)
    if not p:
        raise HTTPException(status_code=400, detail="That isn’t a phone number")
    return p


@router.get("/whatsapp/state")
async def state(request: Request):
    """Is WhatsApp linked, and may this person use it here? (Everywhere else the phone's own WhatsApp opens.)"""
    user = await get_current_user(request)
    s, may = await wa_client.load(db), user["role"] == "admin" or await check_module_permission(user, "module_whatsapp", "view")
    return {"on": bool(s.get("on")) and may, "send": bool(s.get("on")) and (user["role"] == "admin" or await check_module_permission(user, "module_whatsapp", "create")), "unread": await db.wa_chats.count_documents({"unread": {"$gt": 0}}) if may and s.get("on") else 0}


@router.get("/whatsapp/chats")
async def chats(request: Request, q: str = "", show: str = "all", limit: int = 60):
    await get_current_user(request)
    limit = max(1, min(limit, 300))
    known = await wa_inbox.people(db)
    names = {c["_id"]: c.get("name") async for c in db.wa_contacts.find({})}
    find, digits, rows = q.strip().lower(), re.sub(r"\D", "", q), []
    async for c in db.wa_chats.find({"last_at": {"$exists": True}, **({"unread": {"$gt": 0}} if show == "unread" else {})}).sort("last_at", -1):
        who = known.get(wa_inbox.ten(c["_id"])) or []
        name = next((k["name"] for k in who if k["name"]), "") or names.get(c["_id"]) or c.get("name") or wa_inbox.nice_number(c["_id"])
        if find and find not in name.lower() and not (len(digits) >= 3 and digits in c["_id"]):
            continue
        rows.append({"phone": c["_id"], "name": name, "number": wa_inbox.nice_number(c["_id"]), "what": who[0]["what"] if who else "", "kind": who[0]["kind"] if who else "", "last_at": c.get("last_at"), "last_text": c.get("last_text"), "last_dir": c.get("last_dir"), "last_via": c.get("last_via"), "unread": c.get("unread", 0), "open": wa_inbox.is_open(c)})
        if len(rows) >= limit:
            break
    s = await wa_client.load(db)
    return {"rows": rows, "unread": await db.wa_chats.count_documents({"unread": {"$gt": 0}}), "on": bool(s.get("on")), "history": s.get("history"), "problem": s.get("problem")}


def _out(m: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": m["_id"], **{k: m.get(k) for k in ("dir", "via", "type", "text", "file", "map", "at", "status", "error", "by", "auto", "reaction", "taken_back")}}


@router.get("/whatsapp/chats/{phone}")
async def chat(phone: str, request: Request, before: Optional[str] = None):
    """One chat: the last messages, who it is, and what they owe."""
    user = await get_current_user(request)
    phone = _phone(phone)
    c = await db.wa_chats.find_one({"_id": phone}) or {"_id": phone}
    rows = await db.wa_messages.find({"phone": phone, "at": {"$lt": before} if before else {"$exists": True}}).sort("at", -1).limit(61).to_list(None)
    known = (await wa_inbox.people(db, phone)).get(wa_inbox.ten(phone)) or []
    owed = None
    if known and (user["role"] == "admin" or await check_module_permission(user, "module_credits", "view")):
        due = [d for d in await money.dues(db, location_scope_filter(user)) if not d["running"] and money.phone_key(d["phone"]) == wa_inbox.ten(phone)]
        owed = {"amount": round(sum(d["balance"] for d in due), 2), "late": max((d["overdue_days"] for d in due), default=0)} if due else None
    return {"phone": phone, "number": wa_inbox.nice_number(phone), "name": await wa_inbox.name_for(db, phone, c, known), "known": [{k: v for k, v in x.items() if k not in ("owner", "name")} for x in known][:8], "owed": owed, "open": wa_inbox.is_open(c), "open_until": c.get("window_until"), "no_auto": bool(c.get("no_auto")),
            "indian": bool(mobile(phone)), "messages": [_out(m) for m in rows[:60]][::-1], "more": len(rows) > 60}


@router.post("/whatsapp/chats/{phone}/seen")
async def seen(phone: str, request: Request):
    """Somebody read it here: no longer new, and the customer sees that it was read."""
    await get_current_user(request)
    phone = _phone(phone)
    c = await db.wa_chats.find_one_and_update({"_id": phone, "unread": {"$gt": 0}}, {"$set": {"unread": 0}})
    if c:
        last = await db.wa_messages.find_one({"phone": phone, "dir": "in"}, sort=[("at", -1)])
        try:
            if last:
                await (await wa_inbox.line(db)).seen(last["_id"])
        except (wa_client.Refused, HTTPException):
            pass
    return {"ok": True}


@router.post("/whatsapp/chats/{phone}/send")
async def send(phone: str, body: SendIn, request: Request):
    user, phone = await get_current_user(request), _phone(phone)
    if body.template:
        m = await wa_inbox.send_template(db, phone, body.template, body.language or "en", body.params, user)
    else:
        m = await wa_inbox.write(db, user, phone, body.text or "")
    row = await collect.one(db, body.due_key, location_scope_filter(user)) if body.due_key else None
    if row and money.phone_key(row["phone"]) == wa_inbox.ten(phone):
        await db.due_calls.insert_one(collect.record(row, user, how="message", said="reminded", text="", promise_on=None, promise_amount=None, next_on=await collect.ask_again(db, "reminded")))
    return _out(m)


@router.post("/whatsapp/chats/{phone}/file")
async def send_file(phone: str, request: Request, file: UploadFile = File(...), caption: str = Form("")):
    user, phone = await get_current_user(request), _phone(phone)
    mime, data = (file.content_type or "").split(";")[0], await file.read(wa_client.MAX_FILE + 1)
    if mime not in SEND_TYPES:
        raise HTTPException(status_code=400, detail="Send a PDF, a photo (JPG or PNG), an MP4 video, or a Word or Excel file")
    if len(data) > (5 if mime.startswith("image/") else 16 if mime.startswith("video/") else 25) * 1024 * 1024:
        raise HTTPException(status_code=400, detail="WhatsApp takes photos up to 5 MB, videos up to 16 MB and files up to 25 MB")
    name = re.sub(r"[^\w .()\-]", "_", file.filename or "file")[:120]
    return _out(await wa_inbox.write_file(db, user, phone, name, mime, data, caption.strip()))


@router.put("/whatsapp/chats/{phone}")
async def change_chat(phone: str, body: ChatIn, request: Request):
    await get_current_user(request)
    phone, upd = _phone(phone), {k: v for k, v in body.model_dump().items() if v is not None}
    if upd:
        await db.wa_chats.update_one({"_id": phone}, {"$set": upd}, upsert=True)
    return {"ok": True}


@router.post("/whatsapp/chats/{phone}/lead")
async def lead_from_chat(phone: str, request: Request):
    """Makes a lead of whoever is writing."""
    user, phone = await get_current_user(request), _phone(phone)
    if user["role"] != "admin" and not await check_module_permission(user, "module_leads", "create"):
        raise HTTPException(status_code=403, detail="Your role can’t add leads. An admin can change this in Settings → Permissions.")
    if not mobile(phone):
        raise HTTPException(status_code=400, detail="Leads need an Indian mobile number")
    known = (await wa_inbox.people(db, phone)).get(wa_inbox.ten(phone)) or []
    if any(k["kind"] == "lead" for k in known):
        raise HTTPException(status_code=409, detail="They are an open lead already")
    c = await db.wa_chats.find_one({"_id": phone}) or {}
    last = await db.wa_messages.find_one({"phone": phone, "dir": "in"}, sort=[("at", -1)])
    name = await wa_inbox.name_for(db, phone, c, known)
    out = await wa_inbox.make_lead(db, phone, name if name != wa_inbox.nice_number(phone) else "", wa_inbox.says(last) if last else "", by=user)
    await create_audit_log(user["id"], user.get("name", ""), "create", "website_lead", out["id"], None, {"from": "whatsapp"})
    return out


@router.get("/whatsapp/file")
async def open_file(id: str, request: Request):
    """A photo or document from a chat. Fetched from WhatsApp the first time, kept here after that."""
    await get_current_user(request)
    m = await db.wa_messages.find_one({"_id": id})
    f = (m or {}).get("file") or {}
    if not f.get("id"):
        raise HTTPException(status_code=404, detail="This message has no file")
    path = f"whatsapp/{re.sub(r'[^A-Za-z0-9_-]', '', str(f['id']))[:80]}"
    if _storage_path(path).exists():
        data, mime = get_object(path)
    else:
        try:
            data, mime = await (await wa_inbox.line(db)).file(f["id"])
        except wa_client.Refused as e:
            raise HTTPException(status_code=404, detail=e.words)
        put_object(path, data, mime)
    name = re.sub(r'[^\w .()\-]', "_", f.get("name") or "file")
    return Response(data, media_type=mime, headers={"Content-Disposition": f"{'inline' if mime in INLINE else 'attachment'}; filename=\"{name}\"", "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox", "Cache-Control": "private, max-age=86400"})


@router.get("/whatsapp/messages")
async def approved(request: Request):
    """The messages that can be sent at any time, and what goes into them."""
    await get_current_user(request)
    return {"rows": [t for t in await wa_reminders.listed(db) if t["status"] == "approved" and t["simple"]]}


# ───────────── reminders ─────────────
@router.get("/whatsapp/reminders")
async def reminders(request: Request):
    await get_current_user(request)
    s = await wa_client.load(db)
    a = wa_reminders.settings(s)
    ready = {t["key"] for t in await wa_reminders.listed(db) if t["key"] and t["status"] == "approved" and t["language"] == a["language"]}
    today = await wa_reminders.plan(db, [k for k in wa_reminders.AUTO if k != "enquiry"])
    sent = [{"name": await wa_inbox.name_for(db, m["phone"]), "phone": m["phone"], "kind": m.get("auto"), "at": m.get("at"), "status": m.get("status"), "error": m.get("error"), "text": m.get("text")} async for m in db.wa_messages.find({"via": "auto"}).sort("at", -1).limit(30)]
    return {"on": bool(s.get("on")), "language": a["language"], "hour": a["hour"], "new_leads": s.get("new_leads", True), "last_run": s.get("last_run"), "sent": sent,
            "kinds": [{"key": k, "what": wa_reminders.MESSAGES[k]["what"], **a[k], "approved": k in ready, "today": [{"name": x["name"], "why": x["why"]} for x in today if x["kind"] == k][:50]} for k in wa_reminders.AUTO]}


@router.put("/whatsapp/reminders")
async def set_reminders(body: AutoIn, request: Request):
    user = await get_current_user(request)
    s = await wa_client.load(db)
    if body.language and body.language not in wa_reminders.LANGUAGES:
        raise HTTPException(status_code=400, detail="Pick English or Tamil")
    auto = {k: dict((s.get("auto") or {}).get(k) or {}) for k in wa_reminders.AUTO}
    for k, v in body.auto.items():
        if k not in auto:
            raise HTTPException(status_code=400, detail="There is no such reminder")
        if "on" in v:
            auto[k]["on"] = bool(v["on"])
        if k == "due":
            for n, low, high in (("every", 2, 60), ("most", 1, 20)):
                if v.get(n) is not None:
                    auto[k][n] = max(low, min(high, int(v[n])))
    upd: Dict[str, Any] = {"auto": auto, **({"language": body.language} if body.language else {}), **({"hour": body.hour} if body.hour is not None else {}), **({"new_leads": body.new_leads} if body.new_leads is not None else {})}
    await db.whatsapp_settings.update_one({"_id": "main"}, {"$set": upd}, upsert=True)
    await create_audit_log(user["id"], user.get("name", ""), "update", "whatsapp_reminders", "main", {k: s.get(k) for k in upd}, upd)
    return await reminders(request)


@router.post("/whatsapp/reminders/send")
async def send_reminders(request: Request):
    """Sends today's now instead of waiting for the hour. Nobody gets a second one."""
    user = await get_current_user(request)
    out = await wa_reminders.send_now(db)
    await create_audit_log(user["id"], user.get("name", ""), "create", "whatsapp_reminders", "sent", None, {"sent": out["sent"], "not_sent": out["not_sent"]})
    return out


# ───────────── linking the number (admins) ─────────────
async def _view(request: Request) -> Dict[str, Any]:
    s = await wa_client.load(db)
    if not s.get("hook_key"):
        s = {**s, "hook_key": wa_client.new_key(), "verify_token": wa_client.new_key()}
        await db.whatsapp_settings.update_one({"_id": "main"}, {"$set": {"hook_key": s["hook_key"], "verify_token": s["verify_token"]}}, upsert=True)
    base = await features.agents.base_url(request)
    return {"on": bool(s.get("on")), "partner": s.get("partner") or "360dialog", "partners": wa_client.PARTNERS, "number": wa_inbox.nice_number(s["number"]) if s.get("number") else "", "name": s.get("name"), "has_key": bool(s.get("key_enc")), "has_secret": bool(s.get("app_secret_enc")),
            "phone_number_id": s.get("phone_number_id"), "waba_id": s.get("waba_id"), "hook_url": f"{base}/api/public/whatsapp/{s['hook_key']}", "verify_token": s.get("verify_token"), "problem": s.get("problem"), "linked_at": s.get("linked_at"), "last_in_at": s.get("last_in_at"),
            "app_seen_at": s.get("app_seen_at"), "history": s.get("history"), "old_asked_at": s.get("old_asked_at"), "chats": await db.wa_chats.count_documents({}), "contacts": await db.wa_contacts.count_documents({}), "messages": await wa_reminders.listed(db), "language": wa_reminders.settings(s)["language"]}


@router.get("/whatsapp/connection")
async def connection(request: Request):
    await require_role("admin")(request)
    return await _view(request)


@router.put("/whatsapp/connection")
async def link(body: LineIn, request: Request):
    user = await require_role("admin")(request)
    if body.partner not in wa_client.PARTNERS:
        raise HTTPException(status_code=400, detail="Pick how the number is linked")
    view, old = await _view(request), await wa_client.load(db)
    key = (body.key or "").strip()
    same = old.get("partner") == body.partner
    if not key and not (same and old.get("key_enc")):
        raise HTTPException(status_code=400, detail="Paste the key")
    s: Dict[str, Any] = {"partner": body.partner, "phone_number_id": re.sub(r"\D", "", body.phone_number_id or "") or None, "waba_id": re.sub(r"\D", "", body.waba_id or "") or None, "key_enc": encrypt_secret(key) if key else old["key_enc"]}
    if body.partner == "meta" and not (s["phone_number_id"] and s["waba_id"]):
        raise HTTPException(status_code=400, detail="Meta needs the phone number ID and the WhatsApp account ID as well")
    if body.app_secret and body.app_secret.strip():
        s["app_secret_enc"] = encrypt_secret(body.app_secret.strip())
    elif not (same and old.get("app_secret_enc")) and body.partner == "meta":
        raise HTTPException(status_code=400, detail="Paste the app secret too: it proves that new messages really come from Meta")
    line = wa_client.Line(s, key or None)
    try:
        found = await line.check()
    except wa_client.Refused as e:
        raise HTTPException(status_code=400, detail=e.words)
    own = wa_inbox.number(body.number or "") or re.sub(r"\D", "", found.get("number") or "") or (old.get("number") if same else None)
    await db.whatsapp_settings.update_one({"_id": "main"}, {"$set": {**s, "on": True, "number": own, "name": found.get("name") or old.get("name"), "problem": None, "linked_at": now_iso(), "linked_by": user["id"]}})
    problem = None
    try:
        await line.listen(view["hook_url"], view["verify_token"])
    except wa_client.Refused as e:
        problem = f"WhatsApp couldn’t be told where to bring new messages: {e.words}"
        await db.whatsapp_settings.update_one({"_id": "main"}, {"$set": {"problem": problem}})
    try:
        await wa_reminders.refresh(db)
    except HTTPException as e:
        logger.info("WhatsApp messages not read yet: %s", e.detail)
    await create_audit_log(user["id"], user.get("name", ""), "update", "whatsapp_line", "main", {"on": old.get("on"), "partner": old.get("partner")}, {"on": True, "partner": body.partner})
    return {**await _view(request), "message": "Linked" if not problem else problem}


@router.delete("/whatsapp/connection")
async def unlink(request: Request):
    """Takes the key off. The chats stay; the phone goes on as before."""
    user = await require_role("admin")(request)
    await db.whatsapp_settings.update_one({"_id": "main"}, {"$set": {"on": False, "problem": None}, "$unset": {"key_enc": "", "app_secret_enc": ""}})
    await create_audit_log(user["id"], user.get("name", ""), "delete", "whatsapp_line", "main", {"on": True}, {"on": False})
    return await _view(request)


@router.post("/whatsapp/connection/old-chats")
async def old_chats(request: Request):
    """With Meta directly: asks once for the contacts and the chats of the last six months. 360dialog does this while linking."""
    user = await require_role("admin")(request)
    line = await wa_inbox.line(db)
    if not line.meta:
        raise HTTPException(status_code=400, detail="With 360dialog this is chosen on the phone while linking")
    try:
        await line.bring_old()
    except wa_client.Refused as e:
        raise HTTPException(status_code=400, detail=f"{e.words}. It works only once, within 24 hours of linking")
    await db.whatsapp_settings.update_one({"_id": "main"}, {"$set": {"old_asked_at": now_iso()}})
    await create_audit_log(user["id"], user.get("name", ""), "update", "whatsapp_line", "main", None, {"old_chats": "asked"})
    return await _view(request)


@router.post("/whatsapp/connection/approval")
async def approval(request: Request):
    """Sends our messages to WhatsApp for approval, or looks how far they are."""
    await require_role("admin")(request)
    out = await wa_reminders.ask_approval(db)
    return {**await _view(request), **out, "message": f"{out['asked']} sent to WhatsApp for approval" if out["asked"] else out["failed"][0] if out["failed"] else "Looked again"}
