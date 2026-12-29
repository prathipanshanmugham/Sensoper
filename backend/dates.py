"""India time, in one place. Timestamps are stored in UTC; every business date (a sale, a payment, a month, the financial
year) is the day it was in India — a sale at 00:30 on 1 April belongs to 1 April, not to the UTC day before."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, List, Optional

IST = timezone(timedelta(hours=5, minutes=30))


def now_iso() -> str:
    """Now, as stored on records (UTC)."""
    return datetime.now(timezone.utc).isoformat()


def today_ist() -> date:
    return datetime.now(IST).date()


def ist_day(value: Any) -> str:
    """YYYY-MM-DD in India time from a date or a stored timestamp; "" when there is none."""
    if not value:
        return ""
    s = str(value)
    if len(s) <= 10:
        return s[:10]
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return s[:10]
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST).date().isoformat()


def to_day(value: Any) -> Optional[date]:
    """The same day as a date, or None when it isn't one."""
    try:
        return date.fromisoformat(ist_day(value))
    except ValueError:
        return None


def days_between(a: Any, b: Any) -> int:
    """Whole days from a to b (negative when b is earlier); 0 when either isn't a date."""
    x, y = to_day(a), to_day(b)
    return (y - x).days if x and y else 0


def fy_start(d: date) -> date:
    """1 April of the Indian financial year d is in."""
    return date(d.year if d.month >= 4 else d.year - 1, 4, 1)


def month_start(d: date) -> date:
    return d.replace(day=1)


def month_end(d: date) -> date:
    return date(d.year + (d.month == 12), d.month % 12 + 1, 1) - timedelta(days=1)


def add_months(d: date, n: int) -> date:
    """n months later; the 31st becomes the last day of a shorter month."""
    m = d.month - 1 + n
    first = date(d.year + m // 12, m % 12 + 1, 1)
    return first.replace(day=min(d.day, month_end(first).day))


def months_back(end: Any, n: int = 12) -> List[str]:
    """The n months up to the month of `end`, oldest first, as YYYY-MM."""
    d = month_start(to_day(end) or today_ist())
    out = []
    for _ in range(n):
        out.append(d.strftime("%Y-%m"))
        d = month_start(d - timedelta(days=1))
    return out[::-1]


def between(day: str, start: Optional[str], end: Optional[str]) -> bool:
    return bool(day) and (not start or day >= start) and (not end or day <= end)


def utc_floor(day: Any) -> str:
    """A lower bound for stored timestamps that could fall on this India day or later (an India morning is still the
    previous UTC day)."""
    d = to_day(day)
    return (d - timedelta(days=1)).isoformat() if d else ""
