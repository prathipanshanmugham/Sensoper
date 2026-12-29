"""The company's WhatsApp line: which partner it is linked through, its key, and the calls that send, fetch and set it up.

A number that stays in the WhatsApp Business app on the phone and is linked here too ("Coexistence") can only be linked by a company
Meta has approved for it. Two ways are supported: 360dialog, which has the linking screen ready, and Meta's own address for whoever
has an approved app. Both take the same messages (Cloud API); only the address and the header with the key differ.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx

from vault import decrypt_secret

GRAPH = "https://graph.facebook.com/v27.0"
DIALOG = "https://waba-v2.360dialog.io"
PARTNERS = {"360dialog": "360dialog", "meta": "Meta directly"}
FILE_HOSTS = ("facebook.com", "fbsbx.com", "fbcdn.net", "whatsapp.net", "whatsapp.com")          # where a file's own link may lead: the key goes nowhere else
MAX_FILE = 25 * 1024 * 1024
TRANSPORT = None          # tests answer the calls themselves

# WhatsApp's own numbers for what went wrong, in plain words
WORDS = {
    190: "The key isn’t accepted any more. Link the number again on the Connection tab.", 0: "The key isn’t accepted any more. Link the number again on the Connection tab.",
    131047: "More than 24 hours have passed since they last wrote. Send one of the approved messages instead.", 131026: "This number isn’t on WhatsApp, or can’t get this message.",
    131042: "WhatsApp has a problem with the payment for this number. Look at the bills at your WhatsApp partner.", 131056: "Too many messages to this person at once. Wait a minute.",
    130429: "Too many messages at once. Try again in a few minutes.", 131048: "WhatsApp is holding messages back because people reported some as spam.", 131049: "WhatsApp didn’t deliver it, to keep people from getting too many messages.",
    132000: "The message and what fills it don’t match.", 132001: "WhatsApp hasn’t approved this message yet.", 132015: "WhatsApp paused this message because people didn’t like it.", 132016: "WhatsApp stopped this message for good.",
    131030: "This is a test number: it can only write to the numbers on its list.", 131031: "WhatsApp has locked the account.", 133010: "The number isn’t registered for this yet.", 131053: "WhatsApp couldn’t take this file. Try a PDF, a JPG or a PNG.",
}


class Refused(Exception):
    """WhatsApp said no: `code` is its own number for it, `words` what to tell people."""

    def __init__(self, words: str, code: Optional[int] = None):
        super().__init__(words)
        self.words, self.code = words, code


def why(error: Dict[str, Any]) -> str:
    data = error.get("error_data") or {}
    code = error.get("code")
    return WORDS.get(code) or str(error.get("error_user_msg") or data.get("details") or error.get("message") or error.get("title") or "WhatsApp didn’t take it")[:300]


async def load(db) -> Dict[str, Any]:
    return await db.whatsapp_settings.find_one({"_id": "main"}) or {}


def new_key() -> str:
    return secrets.token_urlsafe(24)


def signed(secret: str, body: bytes, header: Optional[str]) -> bool:
    """Is this really from Meta? The header holds the body's fingerprint, made with the app's secret."""
    want = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, str(header or ""))


class Line:
    def __init__(self, s: Dict[str, Any], key: Optional[str] = None):
        key = key or decrypt_secret(s["key_enc"])
        self.s, self.meta = s, s.get("partner") == "meta"
        self.head = {"Authorization": f"Bearer {key}"} if self.meta else {"D360-API-KEY": key}

    def _at(self, path: str) -> str:
        return f"{GRAPH}/{self.s.get('phone_number_id')}/{path}" if self.meta else f"{DIALOG}/{path}"

    async def _call(self, method: str, url: str, **kw) -> httpx.Response:
        try:
            async with httpx.AsyncClient(timeout=30, transport=TRANSPORT) as c:
                r = await c.request(method, url, headers={**self.head, **kw.pop("headers", {})}, **kw)
        except httpx.HTTPError:
            raise Refused("WhatsApp didn’t answer. Try again in a moment.")
        if r.status_code < 400:
            return r
        try:
            d = r.json()
        except ValueError:
            d = {}
        e = (d.get("error") if isinstance(d.get("error"), dict) else None) or (d.get("errors") or [None])[0] or (d.get("meta") or {})
        if r.status_code in (401, 403) and not (isinstance(e, dict) and e.get("code") in WORDS):
            raise Refused(WORDS[190], 190)
        raise Refused(why(e if isinstance(e, dict) else {}), (e or {}).get("code") if isinstance(e, dict) else None)

    # ───────────── messages ─────────────
    async def send(self, to: str, kind: str, content: Dict[str, Any]) -> str:
        """Sends one message and gives back WhatsApp's id for it."""
        r = (await self._call("POST", self._at("messages"), json={"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": kind, kind: content})).json()
        found = (r.get("messages") or [{}])[0].get("id")
        if not found:
            raise Refused("WhatsApp didn’t say whether it was sent")
        return found

    async def seen(self, message_id: str) -> None:
        await self._call("POST", self._at("messages"), json={"messaging_product": "whatsapp", "status": "read", "message_id": message_id})

    async def upload(self, name: str, mime: str, data: bytes) -> str:
        r = await self._call("POST", self._at("media"), data={"messaging_product": "whatsapp", "type": mime}, files={"file": (name, data, mime)})
        return str(r.json()["id"])

    async def file(self, media_id: str) -> Tuple[bytes, str]:
        """A photo or a document somebody sent. WhatsApp keeps it for 30 days."""
        info = (await self._call("GET", f"{GRAPH if self.meta else DIALOG}/{media_id}")).json()
        u = urlparse(str(info.get("url") or ""))
        if u.scheme != "https" or not any(u.netloc == h or u.netloc.endswith("." + h) for h in FILE_HOSTS):
            raise Refused("WhatsApp doesn’t have this file any more. It is still on the phone.")
        r = await self._call("GET", u.geturl() if self.meta else f"{DIALOG}{u.path}" + (f"?{u.query}" if u.query else ""))
        if len(r.content) > MAX_FILE:
            raise Refused("This file is too big to open here. Open it on the phone.")
        return r.content, str(info.get("mime_type") or r.headers.get("content-type") or "application/octet-stream").split(";")[0]

    # ───────────── approved messages ─────────────
    @property
    def _templates(self) -> str:
        return f"{GRAPH}/{self.s.get('waba_id')}/message_templates" if self.meta else f"{DIALOG}/v1/configs/templates"

    async def templates(self) -> List[Dict[str, Any]]:
        d = (await self._call("GET", self._templates, params={"limit": 200})).json()
        return d.get("data") or d.get("waba_templates") or []

    async def ask_approval(self, name: str, language: str, words: str, example: List[str], category: str = "UTILITY") -> Dict[str, Any]:
        body = {"type": "BODY", "text": words, **({"example": {"body_text": [example]}} if example else {})}
        return (await self._call("POST", self._templates, json={"name": name, "language": language, "category": category, "allow_category_change": True, "components": [body]})).json()

    # ───────────── linking ─────────────
    async def check(self) -> Dict[str, Any]:
        """Is the key right? With Meta also the number's own name."""
        if not self.meta:
            return {"hook": (await self._call("GET", f"{DIALOG}/v1/configs/webhook")).json().get("url")}
        d = (await self._call("GET", f"{GRAPH}/{self.s.get('phone_number_id')}", params={"fields": "display_phone_number,verified_name"})).json()
        return {"number": d.get("display_phone_number"), "name": d.get("verified_name")}

    async def listen(self, url: str, word: str) -> None:
        """Tells WhatsApp where to bring new messages."""
        if self.meta:
            await self._call("POST", f"{GRAPH}/{self.s.get('waba_id')}/subscribed_apps", json={"override_callback_uri": url, "verify_token": word})
        else:
            await self._call("POST", f"{DIALOG}/v1/configs/webhook", json={"url": url})

    async def bring_old(self) -> None:
        """Meta only, once, within 24 hours of linking: the contacts and the chats of the last six months."""
        for what in ("smb_app_state_sync", "history"):
            await self._call("POST", self._at("smb_app_data"), json={"messaging_product": "whatsapp", "sync_type": what})
