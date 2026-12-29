"""Signing in and out. The staff logins themselves are in routes/users.py."""

import asyncio
from datetime import datetime, timedelta, timezone

import jwt
from bson import ObjectId
from fastapi import APIRouter, HTTPException, Request, Response

from security import start_preauth as _start_preauth
from core import (
    DEFAULT_PERMISSIONS, JWT_ALGORITHM, JWT_SECRET, _today_ist, check_session, create_access_token, create_refresh_token, db, features, get_current_user, hash_password, session_of, verify_password,
)
from guard import client_ip
from models import UserCreate, UserLogin

router = APIRouter()


# ================== AUTH ENDPOINTS ==================

@router.post("/auth/register")
async def register(user_data: UserCreate, response: Response, request: Request):
    """Iter 52 permissions audit: self-registration is only open for the very first (bootstrap) account,
    which is always an admin. Afterwards only an authenticated admin can create users and choose their role."""
    email = user_data.email.lower()
    if await db.users.count_documents({}, limit=1):
        caller = await get_current_user(request)
        if caller["role"] != "admin":
            raise HTTPException(status_code=403, detail="Only an admin can create user accounts")
    else:
        user_data.role = "admin"
    if user_data.role not in DEFAULT_PERMISSIONS:
        raise HTTPException(status_code=400, detail=f"Unknown role '{user_data.role}'")
    existing = await db.users.find_one({"email": email})
    if existing or await db.investors.find_one({"email": email}):
        raise HTTPException(status_code=400, detail="Email already registered")
    
    hashed = hash_password(user_data.password)
    user_doc = {
        "email": email,
        "password_hash": hashed,
        "name": user_data.name,
        "role": user_data.role,
        "phone": user_data.phone,
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    if user_data.daily_report_required is not None:
        user_doc["daily_report_required"] = bool(user_data.daily_report_required)
    
    result = await db.users.insert_one(user_doc)
    user_id = str(result.inserted_id)

    if not request.cookies.get("access_token") and not request.headers.get("Authorization"):
        # bootstrap account: sign the new admin in. Admin-created users must log in themselves.
        access_token = create_access_token(user_id, email, user_data.role)
        refresh_token = create_refresh_token(user_id)
        response.set_cookie(key="access_token", value=access_token, httponly=True, secure=False, samesite="lax", max_age=3600, path="/")
        response.set_cookie(key="refresh_token", value=refresh_token, httponly=True, secure=False, samesite="lax", max_age=604800, path="/")
    
    return {
        "id": user_id,
        "email": email,
        "name": user_data.name,
        "role": user_data.role,
        "phone": user_data.phone,
        "created_at": user_doc["created_at"]
    }


@router.post("/auth/login")
async def login(credentials: UserLogin, response: Response, request: Request):
    email = credentials.email.lower()
    
    # Five wrong passwords from one place, or forty for one login from anywhere, and it waits a quarter of an hour. They were counted per login only
    # (behind our web server everybody seems to come from the same place), so a stranger could lock the owner out by typing his e-mail five times.
    now = datetime.now(timezone.utc)
    places = ((f"{client_ip(request)}:{email}", 5), (f"anywhere:{email}", 40))
    for place, most in places:
        tried = await db.login_attempts.find_one({"identifier": place}) or {}
        if tried and str(tried.get("locked_until") or "") <= now.isoformat():
            await db.login_attempts.delete_one({"identifier": place})          # a quarter of an hour without a mistake: counted from the start again
        elif tried.get("count", 0) >= most:
            raise HTTPException(status_code=429, detail="Too many wrong passwords. Wait 15 minutes and try again.")

    user = await db.users.find_one({"email": email})
    if not user and await db.investors.find_one({"email": email}, {"_id": 1}):
        # an investor signing in on the shared page — the app then tries /api/investor/auth/login (which counts its own tries)
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if not user or not verify_password(credentials.password, user["password_hash"]):
        for place, _ in places:
            await db.login_attempts.update_one({"identifier": place}, {"$inc": {"count": 1}, "$set": {"locked_until": (now + timedelta(minutes=15)).isoformat()}}, upsert=True)
        raise HTTPException(status_code=401, detail="Invalid email or password")
    
    await db.login_attempts.delete_many({"identifier": {"$in": [p for p, _ in places]}})
    if user.get("active") is False:
        raise HTTPException(status_code=401, detail="This login is switched off. Ask your admin.")
    if user.get("access_until") and _today_ist() > str(user["access_until"])[:10]:
        try:
            await features.hr.close_due_exits()
        except Exception:
            pass
        raise HTTPException(status_code=401, detail="Your last working day has passed, so this login is closed")
    if user.get("totp_enabled"):
        # Iter 53: second factor required — no session until the authenticator code is verified
        return await _start_preauth(db, response, user)
    return _issue_session(response, user)


def _issue_session(response: Response, user: dict) -> dict:
    """Set the access/refresh cookies for a fully authenticated user and return the login payload."""
    user_id = str(user["_id"])
    access_token = create_access_token(user_id, user["email"], user["role"], session_of(user))
    refresh_token = create_refresh_token(user_id, session_of(user))
    response.set_cookie(key="access_token", value=access_token, httponly=True, secure=False, samesite="lax", max_age=3600, path="/")
    response.set_cookie(key="refresh_token", value=refresh_token, httponly=True, secure=False, samesite="lax", max_age=604800, path="/")
    asyncio.ensure_future(db.users.update_one({"_id": user["_id"]}, {"$set": {"last_login_at": datetime.now(timezone.utc).isoformat()}}))
    return {
        "id": user_id,
        "email": user["email"],
        "name": user["name"],
        "role": user["role"],
        "phone": user.get("phone"),
        "created_at": user["created_at"],
        "must_reset_password": bool(user.get("must_reset_password")),
        "totp_enabled": bool(user.get("totp_enabled")),
    }


@router.post("/auth/logout")
async def logout(response: Response):
    response.delete_cookie("access_token", path="/")
    response.delete_cookie("refresh_token", path="/")
    return {"message": "Logged out successfully"}


@router.get("/auth/me")
async def get_me(request: Request):
    user = await get_current_user(request)
    return user


@router.post("/auth/refresh")
async def refresh_token(request: Request, response: Response):
    token = request.cookies.get("refresh_token")
    if not token:
        raise HTTPException(status_code=401, detail="No refresh token")
    
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        if payload.get("type") != "refresh":
            raise HTTPException(status_code=401, detail="Invalid token type")
        
        user = await db.users.find_one({"_id": ObjectId(payload["sub"])})
        if not user or user.get("active") is False:
            raise HTTPException(status_code=401, detail="User not found")
        check_session(payload, user)
        
        user_id = str(user["_id"])
        access_token = create_access_token(user_id, user["email"], user["role"], session_of(user))
        
        response.set_cookie(key="access_token", value=access_token, httponly=True, secure=False, samesite="lax", max_age=3600, path="/")
        
        return {"message": "Token refreshed"}
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Refresh token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid refresh token")
