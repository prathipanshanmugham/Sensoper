"""When a weekly audit is done: every point that was noted has been fixed, or the walk-through found nothing. One answer for the page,
the health score and the report (they looked for a word nobody could set, so no audit was ever finished)."""
from __future__ import annotations

from typing import Any, Dict, List

from dates import ist_day

DONE_WORDS = ("completed", "closed", "resolved")


def open_points(audit: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [i for i in audit.get("issues") or [] if i.get("status") != "resolved"]


def is_done(audit: Dict[str, Any]) -> bool:
    points = audit.get("issues") or []
    return not open_points(audit) if points else audit.get("status") in DONE_WORDS


def late_points(audit: Dict[str, Any], today: str) -> List[Dict[str, Any]]:
    return [i for i in open_points(audit) if ist_day(i.get("fix_deadline")) and ist_day(i["fix_deadline"]) < today]
