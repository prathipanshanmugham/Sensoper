"""A small stand-in for WhatsApp's Cloud API, as Meta and as 360dialog, for tests and for looking at the screens.

    fake = FakeWhatsApp()
    wa_client.TRANSPORT = httpx.ASGITransport(app=fake.app)
"""
from __future__ import annotations

import itertools
from typing import Any, Dict, List

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

KEY = "made-up-whatsapp-key-1234"


class FakeWhatsApp:
    def __init__(self):
        self.sent: List[Dict[str, Any]] = []          # what was sent, as it came in
        self.read: List[str] = []
        self.hooks: List[Dict[str, Any]] = []
        self.templates: List[Dict[str, Any]] = []
        self.asked: List[str] = []
        self.fail: Dict[str, int] = {}          # phone → WhatsApp's error number
        self.n = itertools.count(1)
        self.app = FastAPI()
        self.app.add_api_route("/{path:path}", self.answer, methods=["GET", "POST"])

    async def answer(self, path: str, request: Request):
        h = request.headers
        if h.get("d360-api-key") != KEY and h.get("authorization") != f"Bearer {KEY}":
            return JSONResponse({"error": {"message": "Invalid OAuth access token", "code": 190}}, status_code=401)
        meta, post = path.startswith("v27.0/"), request.method == "POST"
        last = path.rsplit("/", 1)[-1]
        if last == "messages" and post:
            b = await request.json()
            if b.get("status") == "read":
                self.read.append(b["message_id"])
                return {"success": True}
            code = self.fail.get(b["to"])
            if code:
                return JSONResponse({"error": {"message": "(#%d) refused" % code, "code": code, "error_data": {"details": "refused"}}}, status_code=400)
            self.sent.append(b)
            return {"messaging_product": "whatsapp", "contacts": [{"input": b["to"], "wa_id": b["to"]}], "messages": [{"id": f"wamid.OUT{next(self.n)}"}]}
        if last == "media" and post:
            form = await request.form()
            return {"id": "77001", "size": len(await form["file"].read())}
        if last in ("77001", "88001"):
            return {"url": "https://lookaside.fbsbx.com/whatsapp_business/attachments/?mid=88001", "mime_type": "image/jpeg", "id": last}
        if "attachments" in path:
            return Response(b"\xff\xd8\xff picture", media_type="image/jpeg")
        if last in ("templates", "message_templates"):
            if post:
                b = await request.json()
                self.templates.append({**b, "status": "submitted" if not meta else "PENDING", "id": str(next(self.n))})
                return {"id": self.templates[-1]["id"], "status": self.templates[-1]["status"], "category": b["category"]}
            return {"data" if meta else "waba_templates": self.templates}
        if last in ("webhook", "subscribed_apps"):
            if post:
                self.hooks.append(await request.json())
                return {"success": True}
            return {"url": (self.hooks or [{}])[-1].get("url")}
        if last == "smb_app_data":
            self.asked.append((await request.json())["sync_type"])
            return {"success": True}
        return {"display_phone_number": "+91 94430 00000", "verified_name": "Sensoper Controls", "id": last}

    def approve(self, language: str = "en") -> None:
        for t in self.templates:
            if t["language"] == language:
                t["status"] = "approved"


def incoming(phone: str, text: str, id_: str, at: int, name: str = "", **message) -> Dict[str, Any]:
    """A new message, as WhatsApp brings it."""
    m = {"from": phone, "id": id_, "timestamp": str(at), "type": "text", "text": {"body": text}, **message}
    return wrap("messages", {"messaging_product": "whatsapp", "metadata": {"display_phone_number": "919443000000", "phone_number_id": "1"}, "contacts": [{"wa_id": phone, "profile": {"name": name}}] if name else [], "messages": [m]})


def wrap(field: str, value: Dict[str, Any]) -> Dict[str, Any]:
    return {"object": "whatsapp_business_account", "entry": [{"id": "9", "changes": [{"field": field, "value": value}]}]}
