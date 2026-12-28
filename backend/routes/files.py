"""Uploads and stored files."""

import re
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, File, HTTPException, Request, Response, UploadFile

from core import APP_NAME, db, get_current_user, get_object, logger, put_object, require_role

router = APIRouter()


# ================== GOOGLE DRIVE SETTINGS ==================

@router.get("/drive/settings")
async def get_drive_settings(request: Request):
    await get_current_user(request)
    settings = await db.drive_settings.find_one({}, {"_id": 0})
    if not settings:
        return {"folder_name": "", "folder_link": ""}
    return {"folder_name": settings.get("folder_name", ""), "folder_link": settings.get("folder_link", "")}


@router.put("/drive/settings")
async def update_drive_settings(request: Request):
    await require_role("admin", "manager")(request)
    body = await request.json()
    folder_name = body.get("folder_name", "").strip()
    folder_link = body.get("folder_link", "").strip()
    await db.drive_settings.update_one(
        {},
        {"$set": {"folder_name": folder_name, "folder_link": folder_link, "updated_at": datetime.now(timezone.utc).isoformat()}},
        upsert=True
    )
    return {"folder_name": folder_name, "folder_link": folder_link}


@router.post("/upload/site-image")
async def upload_site_image(request: Request, file: UploadFile = File(...)):
    await get_current_user(request)
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="Only image files are allowed")
    contents = await file.read()
    if len(contents) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File size must be under 10MB")
    ext = file.filename.split(".")[-1] if "." in file.filename else "png"
    path = f"{APP_NAME}/site-images/{uuid.uuid4()}.{ext}"
    try:
        result = put_object(path, contents, file.content_type or "image/png")
        return {"storage_path": result["path"], "filename": file.filename, "size": result.get("size", len(contents))}
    except Exception as e:
        logger.error(f"Site image upload failed: {e}")
        raise HTTPException(status_code=500, detail="Image upload failed")


# ================== FILE UPLOAD ==================

_PHOTO_PATH = re.compile(rf"^{re.escape(APP_NAME)}/images/[\w\-]+\.(png|jpe?g|webp|gif|heic|heif)$", re.I)


def _clean_photo_paths(paths) -> list:
    """Only pictures uploaded through /upload/image, at most 8, no duplicates."""
    out = []
    for p in paths or []:
        if isinstance(p, str) and _PHOTO_PATH.match(p) and p not in out:
            out.append(p)
    return out[:8]


@router.post("/upload/image")
async def upload_image(request: Request, file: UploadFile = File(...)):
    current_user = await get_current_user(request)
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="Only image files are allowed")
    contents = await file.read()
    if len(contents) > 5 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File size must be under 5MB")
    ext = file.filename.split(".")[-1] if "." in file.filename else "png"
    path = f"{APP_NAME}/images/{uuid.uuid4()}.{ext}"
    try:
        result = put_object(path, contents, file.content_type or "image/png")
        return {"storage_path": result["path"], "size": result.get("size", len(contents))}
    except Exception as e:
        logger.error(f"Upload failed: {e}")
        raise HTTPException(status_code=500, detail="Image upload failed")


@router.post("/upload/media")
async def upload_media(request: Request, file: UploadFile = File(...)):
    """Upload photos or videos for project completion"""
    current_user = await get_current_user(request)
    allowed_prefixes = ["image/", "video/"]
    if not file.content_type or not any(file.content_type.startswith(t) for t in allowed_prefixes):
        raise HTTPException(status_code=400, detail="Only image and video files are allowed")
    contents = await file.read()
    if len(contents) > 50 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File size must be under 50MB")
    ext = file.filename.split(".")[-1] if "." in file.filename else "bin"
    media_type = "images" if file.content_type.startswith("image/") else "videos"
    path = f"{APP_NAME}/completion/{media_type}/{uuid.uuid4()}.{ext}"
    try:
        result = put_object(path, contents, file.content_type)
        return {
            "storage_path": result["path"],
            "media_type": media_type,
            "filename": file.filename,
            "content_type": file.content_type,
            "size": result.get("size", len(contents))
        }
    except Exception as e:
        logger.error(f"Media upload failed: {e}")
        raise HTTPException(status_code=500, detail="Media upload failed")


DOC_TYPES = {"application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg", "image/webp": "webp",
             "application/msword": "doc", "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx"}


@router.post("/upload/document")
async def upload_document(request: Request, file: UploadFile = File(...)):
    """PDF, Word or a picture (quotes from vendors, resumes, trademark certificates, loan papers) — up to 10 MB."""
    await get_current_user(request)
    ext = DOC_TYPES.get((file.content_type or "").split(";")[0].strip().lower())
    if not ext:
        raise HTTPException(status_code=400, detail="Attach a PDF, a Word file or a picture")
    contents = await file.read()
    if len(contents) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File size must be under 10MB")
    path = f"{APP_NAME}/documents/{uuid.uuid4()}.{ext}"
    try:
        result = put_object(path, contents, file.content_type)
        return {"storage_path": result["path"], "filename": file.filename, "content_type": file.content_type, "size": len(contents)}
    except Exception as e:
        logger.error(f"Document upload failed: {e}")
        raise HTTPException(status_code=500, detail="Upload failed")


def _publicly_servable(path: str) -> bool:
    """/files is open (photos in the public gallery and QR links use it), so it must never hand out what is kept next
    to the uploads: hidden folders such as .keys (the vault master key), the .meta content-type notes, and the
    audit-log archives (downloaded through their own admin/manager route)."""
    parts = [p for p in str(path or "").replace("\\", "/").split("/") if p]
    if not parts or any(p.startswith(".") for p in parts) or parts[-1].endswith(".meta"):
        return False
    return "log-archives" not in parts


@router.get("/files/{path:path}")
async def serve_file(path: str, request: Request):
    if not _publicly_servable(path):
        raise HTTPException(status_code=404, detail="File not found")
    try:
        data, content_type = get_object(path)
        return Response(content=data, media_type=content_type)
    except Exception:
        raise HTTPException(status_code=404, detail="File not found")
