"""The ERP's API. This file only puts it together: the app, every router in order, start-up and middleware.

    core.py              settings, database, storage, sign-in, permissions, branches, the activity log
    models.py            request bodies
    project_pricing.py   what a project costs the customer
    routes/              the main routes, one file per area
    feature_routers.py   features that build their own router (sales, hr, payroll, odoo_sync, website …)
    startup.py           indexes, seeds and one-time repairs
    middleware.py        secure cookies, finite numbers, live refresh, CORS
"""
from core import db, logger  # first: core loads backend/.env before anything reads the environment

import json
import re
from datetime import datetime, timezone

from bson.errors import InvalidId
from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse

import feature_routers
import middleware
import twice
from routes import (
    accounts, action_requests, alerts, approvals, audit_logs, audits, auth, branch_expansion, collect, company, credits, daily_updates, dashboards, data_check,
    deliveries, employee_scores, files, fixed_costs, form_tabs, hard_delete, inventory, kits, marketing, odoo_match, owner_reports, permissions, project_costs, project_deletion, project_payments,
    project_progress, projects, purchases, readings, reports, returns, serials, solar_calculators, solar_tools, subsidy, terms, users, whatsapp,
)
from startup import shutdown_db_client, startup_event

__all__ = ["app", "db"]

app = FastAPI(title="Sensoper Solar Estimator API")


app.add_exception_handler(twice.Repeated, twice.answer)          # "this looks like one that is entered already", with what it found


@app.exception_handler(InvalidId)
async def _bad_record_id(request: Request, exc: InvalidId):
    """A link to a record that can't exist (a mistyped or cut-off id) is "not found", not a server error."""
    return JSONResponse(status_code=404, content={"detail": "Not found. That record doesn't exist or the link is incomplete."})


@app.exception_handler(json.JSONDecodeError)
async def _bad_json_body(request: Request, exc: json.JSONDecodeError):
    """Routes that read `await request.json()` themselves got a server error on an empty or broken body."""
    return JSONResponse(status_code=400, content={"detail": "The request needs a JSON body. Send the fields as a JSON object."})


@app.exception_handler(AttributeError)
async def _wrong_body_shape(request: Request, exc: AttributeError):
    """A list or a bare value where a route expects a JSON object (`body.get(...)`) is the caller's mistake, not a
    server error. Any other AttributeError is a real bug: logged, and still a 500."""
    if re.match(r"'(list|str|int|float|bool)' object has no attribute '(get|items|keys)'", str(exc)):
        return JSONResponse(status_code=400, content={"detail": "Send the fields as a JSON object."})
    logger.error("Unhandled error on %s %s", request.method, request.url.path, exc_info=exc)
    return JSONResponse(status_code=500, content={"detail": "Internal Server Error"})


# Every route is under /api. The first match wins, so the order matters where two paths could both match.
api_router = APIRouter(prefix="/api")


def _include(*areas) -> None:
    for area in areas:
        api_router.include_router(area.router)


_include(auth, users, company, terms, files, inventory, kits)
feature_routers.include_main(api_router, app)
_include(subsidy, marketing)
feature_routers.include_calculators(api_router)
_include(solar_calculators, projects, project_deletion, audit_logs, dashboards, branch_expansion, reports, alerts, approvals, permissions, form_tabs,
         daily_updates, project_payments, project_progress, credits, purchases, action_requests, deliveries, returns, hard_delete, audits, employee_scores,
         data_check, project_costs, odoo_match, serials, whatsapp, owner_reports)


@api_router.get("/")
async def root():
    return {"message": "Sensoper Solar Estimator API", "status": "healthy"}


@api_router.get("/health")
async def health_check():
    return {"status": "healthy", "timestamp": datetime.now(timezone.utc).isoformat()}


_include(fixed_costs, accounts, collect, readings, solar_tools)
feature_routers.include_security_and_approvals(api_router)

app.include_router(api_router)
app.add_event_handler("startup", startup_event)
app.add_event_handler("shutdown", shutdown_db_client)
middleware.install(app)
