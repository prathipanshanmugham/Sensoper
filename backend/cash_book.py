"""Cash in hand and the bank balance, in the shape the Accounts page and the CEO report read. The sums are in money.py."""
from __future__ import annotations

from typing import Any, Dict

from money import book, latest_count


async def cash_book(db, with_lines: bool = False) -> Dict[str, Any]:
    return await book(db, "cash", with_lines)


async def cash_summary_card(db, wallet: str = "cash") -> Dict[str, Any]:
    b, count = await book(db, wallet), await latest_count(db, wallet) or {}
    return {"amount": b["amount"], "entry_date": count.get("entry_date"), "description": count.get("description", ""), "entered_by": count.get("entered_by", ""),
            "updated_at": count.get("updated_at") or count.get("created_at"), "auto": True, "counted": b["counted"], "counted_on": b["counted_on"], "cash_in": b["cash_in"],
            "cash_out": b["cash_out"], "movements": b["movements"]}
