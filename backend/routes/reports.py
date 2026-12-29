"""The Reports page. What each report contains is in report_book.py."""

from typing import Optional

from fastapi import APIRouter, HTTPException, Request

import report_book
from core import db, get_current_user, role_ok
from dates import to_day
from locations import location_scope_filter

router = APIRouter()


@router.get("/reports/{report_type}")
async def get_report(report_type: str, request: Request, date_from: Optional[str] = None, date_to: Optional[str] = None, system_type: Optional[str] = None, status: Optional[str] = None, project_id: Optional[str] = None,
                     tab: Optional[str] = None, movement_type: Optional[str] = None, location_id: Optional[str] = None, district: Optional[str] = None, speciality: Optional[str] = None, platform_id: Optional[str] = None,
                     category: Optional[str] = None, supplier: Optional[str] = None):
    """One of the reports: {title, summary, rows, tabs, chart_data}. date_from / date_to are India days, both included."""
    user = await get_current_user(request)
    if not role_ok(request, user, "admin", "manager"):
        raise HTTPException(status_code=403, detail="Reports are admin/manager only")
    if report_type not in report_book.REPORTS:
        raise HTTPException(status_code=404, detail=f"Unknown report type: {report_type}")
    for d in (date_from, date_to):
        if d and to_day(d) is None:
            raise HTTPException(status_code=400, detail="Enter the dates as YYYY-MM-DD")
    start, end = (date_from or "")[:10] or None, (date_to or "")[:10] or None
    if start and end and start > end:
        raise HTTPException(status_code=400, detail="The first date is after the last one")
    pick = lambda v: None if v in (None, "", "all", "All") else v.strip()  # noqa: E731
    ask = report_book.Ask(db, user, location_scope_filter(user, location_id), start, end, pick(system_type), pick(status), pick(project_id), pick(movement_type), pick(district), pick(speciality), pick(platform_id), pick(category), pick(supplier))
    return await report_book.run(ask, report_type, tab)
