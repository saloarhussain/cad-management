import re
import uuid
from typing import Any, Dict
from fastapi import APIRouter, Body, Depends, File, Request, UploadFile
from fastapi.responses import JSONResponse
from fastapi.templating import Jinja2Templates
from app.auth import require_user_or_redirect
from app.config import BASE_DIR
from app.services.context import build_shell_context, is_founder_user
from app.services.homepage import (
    CONFIG_BUCKET,
    CONFIG_FALLBACK_BUCKET,
    get_default_homepage_config,
    load_homepage_config,
    reset_homepage_config,
    save_homepage_config,
)
from app.supabase_client import SupabaseError, sb

router = APIRouter()
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

_ASSET_ALLOWED_EXTS = {"png", "jpg", "jpeg", "webp", "gif", "svg"}
_ASSET_MAX_BYTES = 10 * 1024 * 1024  # 10 MB


def _require_founder_json(user: Dict[str, Any]) -> bool:
    return is_founder_user(user)


@router.get("/admin/homepage")
async def homepage_editor_page(request: Request, user: dict = Depends(require_user_or_redirect)):
    if not is_founder_user(user):
        ctx = build_shell_context(user, active_nav="homepage")
        return templates.TemplateResponse(
            request,
            "admin/homepage_editor.html",
            {**ctx, "show_chrome": True, "authorized": False, "config": {}, "defaults": {}},
            status_code=403,
        )

    config = load_homepage_config(force_refresh=True)
    return templates.TemplateResponse(
        request,
        "admin/homepage_editor.html",
        {
            "show_chrome": False,
            "authorized": True,
            "user": user,
            "config": config,
            "defaults": get_default_homepage_config(),
        },
    )


@router.get("/api/admin/homepage")
async def get_homepage_config_api(user: dict = Depends(require_user_or_redirect)):
    if not _require_founder_json(user):
        return JSONResponse({"success": False, "error": "Founder/admin access required."}, status_code=403)
    return JSONResponse({
        "success": True,
        "config": load_homepage_config(force_refresh=True),
        "defaults": get_default_homepage_config(),
    })


@router.post("/api/admin/homepage")
async def save_homepage_config_api(
    payload: dict = Body(...),
    user: dict = Depends(require_user_or_redirect),
):
    if not _require_founder_json(user):
        return JSONResponse({"success": False, "error": "Founder/admin access required."}, status_code=403)
    raw_config = payload.get("config") if isinstance(payload, dict) and "config" in payload else payload
    if not isinstance(raw_config, dict):
        return JSONResponse({"success": False, "error": "Invalid homepage config payload."}, status_code=400)
    try:
        saved = save_homepage_config(raw_config)
        return JSONResponse({"success": True, "config": saved})
    except Exception as exc:
        return JSONResponse({"success": False, "error": str(exc)}, status_code=500)


@router.post("/api/admin/homepage/reset")
async def reset_homepage_config_api(user: dict = Depends(require_user_or_redirect)):
    if not _require_founder_json(user):
        return JSONResponse({"success": False, "error": "Founder/admin access required."}, status_code=403)
    try:
        restored = reset_homepage_config()
        return JSONResponse({"success": True, "config": restored})
    except Exception as exc:
        return JSONResponse({"success": False, "error": str(exc)}, status_code=500)


@router.post("/api/admin/homepage/upload")
async def upload_homepage_asset_api(
    file: UploadFile = File(...),
    user: dict = Depends(require_user_or_redirect),
):
    if not _require_founder_json(user):
        return JSONResponse({"success": False, "error": "Founder/admin access required."}, status_code=403)
    if not file or not file.filename:
        return JSONResponse({"success": False, "error": "No file selected."}, status_code=400)

    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", file.filename).strip("_") or "asset"
    ext = safe_name.rsplit(".", 1)[-1].lower() if "." in safe_name else ""
    if ext not in _ASSET_ALLOWED_EXTS:
        return JSONResponse(
            {"success": False, "error": "Please upload a PNG, JPG, WEBP, GIF, or SVG image."},
            status_code=400,
        )

    raw = await file.read()
    if not raw:
        return JSONResponse({"success": False, "error": "Uploaded file is empty."}, status_code=400)
    if len(raw) > _ASSET_MAX_BYTES:
        return JSONResponse({"success": False, "error": "Image exceeds 10 MB limit."}, status_code=400)

    content_type = file.content_type or f"image/{'jpeg' if ext in ('jpg', 'jpeg') else ext}"
    storage_path = f"site-config/assets/{uuid.uuid4()}_{safe_name}"
    try:
        try:
            sb.upload_storage_file(CONFIG_BUCKET, storage_path, raw, content_type=content_type)
            url = sb.get_public_url(CONFIG_BUCKET, storage_path)
        except SupabaseError:
            sb.upload_storage_file(CONFIG_FALLBACK_BUCKET, storage_path, raw, content_type=content_type)
            url = sb.create_signed_url(CONFIG_FALLBACK_BUCKET, storage_path, expires_in=31536000)
        return JSONResponse({"success": True, "url": url, "name": file.filename})
    except Exception as exc:
        return JSONResponse({"success": False, "error": str(exc)}, status_code=500)
