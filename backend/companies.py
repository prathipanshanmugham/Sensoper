"""Which company a paper goes out under.

A branch with its own company (its own GSTIN) uses that one; everything else uses the main company. Nine places looked for "the
active company" in slightly different ways, and a branch's own company was only found while it was also the main one, so never.
"""
from __future__ import annotations

import base64
import logging
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger("companies")
OWN_LOGO = "/logo.png"          # the logo that comes with the app (frontend/public); it used to be fetched from another company's server for every PDF
_FRONT = Path(__file__).resolve().parents[1] / "frontend"
_pictures: Dict[str, Tuple[float, Optional[str]]] = {}


async def company_of(db, location_id: Optional[str] = None) -> Dict[str, Any]:
    """The company profile for a branch: its own, else the main one, else the first ever made, else {}."""
    if location_id:
        own = await db.company_profiles.find_one({"location_id": str(location_id)}, sort=[("is_active", -1), ("created_at", 1)])
        if own:
            return own
    return await db.company_profiles.find_one({"is_active": True}) or await db.company_profiles.find_one({}, sort=[("created_at", 1)]) or {}


async def logo_picture(company: Optional[Dict[str, Any]]) -> Optional[str]:
    """The company's logo as a data address, ready to be put into a PDF; None when it has none or it can't be read."""
    url = str((company or {}).get("logo_url") or "")
    if not url or url.startswith("data:"):
        return url or None
    kept = _pictures.get(url)
    if kept and time.monotonic() - kept[0] < 3600:
        return kept[1]
    data, kind = None, "image/png"
    if url == OWN_LOGO:
        data = next((p.read_bytes() for p in (_FRONT / "build/logo.png", _FRONT / "public/logo.png") if p.is_file()), None)
    elif url.startswith("https://"):
        try:
            import httpx
            async with httpx.AsyncClient(timeout=6, follow_redirects=True) as c:
                r = await c.get(url)
            kind = r.headers.get("content-type", "").split(";")[0]
            data = r.content if r.status_code == 200 and kind.startswith("image/") and len(r.content) < 3 * 1024 * 1024 else None
        except Exception as e:  # noqa: BLE001
            logger.warning("The logo at %s can't be read: %s", url[:80], e)
    out = f"data:{kind};base64,{base64.b64encode(data).decode()}" if data else None
    if out:
        _pictures[url] = (time.monotonic(), out)
    return out
