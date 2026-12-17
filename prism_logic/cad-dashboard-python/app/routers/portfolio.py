import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from app.auth import get_current_user, require_user_or_redirect
from app.config import BASE_DIR
from app.services.context import build_shell_context, get_app_origin, resolve_designer_projects
from app.supabase_client import SupabaseError, sb

router = APIRouter()
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

SOFTWARE_OPTIONS = [
    ("Rhinoceros", "/static/images/rhino-logo.png", "NURBS & Computational CAD"),
    ("SolidWorks", "/static/images/solidworks-logo.png", "Mechanical Parametric Design"),
    ("KeyShot", "/static/images/keyshot-logo.jpg", "Real-Time Ray-Tracing"),
    ("ZBrush", "/static/images/zbrush-logo.jpg", "High-Poly Digital Sculpting"),
    ("JewelCAD", "/static/images/jewelcad-logo.png", "Jewelry CAD & Stone Settings"),
    ("MatrixGold", "/static/images/matrixgold-logo.png", "Parametric Jewelry Suite"),
    ("Blender", "/static/images/blender-logo.png", "3D Mesh & Shader Pipeline"),
]


def _parse_portfolio_description(desc: str) -> Dict[str, Any]:
    raw = desc or ""
    cat_m = re.search(r"\[CATEGORY\]\s*(.+)", raw)
    sw_m = re.search(r"\[SOFTWARE\]\s*(.+)", raw)
    cad_m = re.search(r"\[CAD_FILE\]\s*(.+)", raw)
    narrative = re.sub(r"\[(CATEGORY|SOFTWARE|CAD_FILE)\][^\n]*\n?", "", raw).strip()
    software = [s.strip() for s in (sw_m.group(1) if sw_m else "").split(",") if s.strip()]
    return {
        "category": cat_m.group(1).strip() if cat_m else "3D CAD Modeling",
        "software": software or ["Rhinoceros"],
        "cad_file": cad_m.group(1).strip() if cad_m else "",
        "narrative": narrative,
    }


def _resolve_portfolio_bundle(raw_id: str) -> Dict[str, Any]:
    clean_id = re.sub(r"[^a-zA-Z0-9_-]", "", raw_id or "")
    auth_user_id = clean_id
    designer_profile: Optional[Dict[str, Any]] = None

    try:
        username_match = sb.select("settings", filters={"username": f"eq.{clean_id}"}, limit=1)
        if username_match:
            auth_user_id = str(username_match[0].get("user_id") or clean_id)
    except SupabaseError:
        pass

    auth_user = sb.admin_get_user_by_id(auth_user_id)
    if auth_user and auth_user.get("id"):
        auth_user_id = auth_user["id"]
        email = str(auth_user.get("email") or "")
        meta = auth_user.get("user_metadata") or {}
        records = sb.select("designers", filters={"email": f"ilike.{email}"}, limit=1) if email else []
        s_rows = sb.select("settings", filters={"user_id": f"eq.{auth_user_id}"}, limit=1)
        s = s_rows[0] if s_rows else {}
        rec = records[0] if records else {}
        org_name = s.get("organization_name") or meta.get("organization_name")
        full_name = (
            s.get("owner_name")
            or rec.get("fullName")
            or meta.get("full_name")
            or meta.get("name")
            or email.split("@")[0]
        )
        specialty = rec.get("specialty") or (
            f"{org_name or 'CAD Studio'} Portfolio"
            if meta.get("role") in {"admin", "organization"}
            else "Professional 3D CAD Designer"
        )
        designer_profile = {
            "id": auth_user_id,
            "userId": auth_user_id,
            "fullName": full_name,
            "organizationName": org_name,
            "avatarUrl": s.get("avatar_url") or rec.get("avatar_url") or meta.get("avatar_url"),
            "email": email,
            "specialty": specialty,
            "skills": rec.get("skills") or ["3D CAD Modeling", "Jewelry Design", "Rendering", "Rhino 3D"],
            "username": s.get("username"),
        }

    items = sb.select(
        "designer_portfolio_items",
        filters={"designer_id": f"eq.{auth_user_id}"},
        order="created_at.desc",
    )
    for item in items:
        item["parsed"] = _parse_portfolio_description(item.get("description") or "")

    completed_jobs = 0
    try:
        projs = sb.select("projects", filters={"user_id": f"eq.{auth_user_id}"})
        completed_jobs = sum(
            1 for p in projs if str(p.get("status") or "").lower() in {"completed", "delivered", "approved", "done"}
        )
        if completed_jobs == 0:
            completed_jobs = len(projs)
    except SupabaseError:
        pass

    return {
        "items": items,
        "designer": designer_profile,
        "authUserId": auth_user_id,
        "completedJobsCount": completed_jobs,
    }


@router.get("/explore")
async def explore_page(request: Request, category: str = "all", q: str = ""):
    user = get_current_user(request)
    ctx = build_shell_context(user, active_nav="explore")
    try:
        products = sb.select("products", order="created_at.desc", limit=24)
    except SupabaseError:
        products = []
    try:
        portfolio_items = sb.select("designer_portfolio_items", order="created_at.desc", limit=24)
        for item in portfolio_items:
            item["parsed"] = _parse_portfolio_description(item.get("description") or "")
    except SupabaseError:
        portfolio_items = []

    return templates.TemplateResponse(
        request,
        "explore.html",
        {
            **ctx,
            "show_chrome": bool(user),
            "products": products,
            "portfolio_items": portfolio_items,
            "active_category": category,
            "query": q,
        },
    )


@router.get("/products/{product_id}")
async def product_detail_page(request: Request, product_id: str):
    user = get_current_user(request)
    ctx = build_shell_context(user, active_nav="explore")
    rows = sb.select("products", filters={"id": f"eq.{product_id}"}, limit=1)
    product = rows[0] if rows else None
    return templates.TemplateResponse(
        request,
        "products/detail.html",
        {**ctx, "show_chrome": bool(user), "product": product},
        status_code=200 if product else 404,
    )


@router.get("/portfolio")
async def my_portfolio_page(request: Request, user: dict = Depends(require_user_or_redirect)):
    ctx = build_shell_context(user, active_nav="portfolio")
    if ctx["is_designer"]:
        projects = resolve_designer_projects(user)["projects"]
    else:
        projects = (ctx.get("db") or {}).get("projects") or []

    items = sb.select(
        "designer_portfolio_items",
        filters={"designer_id": f"eq.{user['id']}"},
        order="created_at.desc",
    )
    for item in items:
        item["parsed"] = _parse_portfolio_description(item.get("description") or "")

    total_revisions = sum(len(p.get("revisions") or []) for p in projects if isinstance(p.get("revisions"), list))
    username = ((ctx.get("db") or {}).get("settings") or {}).get("username") or user["id"]
    public_url = f"{get_app_origin(request)}/portfolio/{username}"

    return templates.TemplateResponse(
        request,
        "portfolio/index.html",
        {
            **ctx,
            "projects": projects,
            "portfolio_items": items,
            "total_revisions": total_revisions,
            "public_url": public_url,
            "username": username,
        },
    )


@router.get("/portfolio/new")
async def new_portfolio_page(request: Request, user: dict = Depends(require_user_or_redirect)):
    ctx = build_shell_context(user, active_nav="portfolio")
    return templates.TemplateResponse(
        request,
        "portfolio/form.html",
        {
            **ctx,
            "mode": "create",
            "item": None,
            "parsed": {"category": "3D CAD Modeling", "software": ["Rhinoceros"], "cad_file": "", "narrative": ""},
            "software_options": SOFTWARE_OPTIONS,
            "error": None,
        },
    )


@router.post("/portfolio/new")
async def create_portfolio_submit(
    request: Request,
    title: str = Form(...),
    category: str = Form("3D CAD Modeling"),
    software: List[str] = Form([]),
    narrative: str = Form(""),
    image_urls_text: str = Form(""),
    renders: List[UploadFile] = File([]),
    cad_file: Optional[UploadFile] = File(None),
    user: dict = Depends(require_user_or_redirect),
):
    ctx = build_shell_context(user, active_nav="portfolio")
    uploaded_images = [u.strip() for u in image_urls_text.splitlines() if u.strip()]
    for rf in renders:
        if rf and rf.filename:
            raw = await rf.read()
            if raw:
                path = f"{user['id']}/renders/{uuid.uuid4()}_{rf.filename.replace(' ', '_')}"
                try:
                    sb.upload_storage_file("portfolio-assets", path, raw, rf.content_type or "image/png")
                    uploaded_images.append(sb.get_public_url("portfolio-assets", path))
                except SupabaseError:
                    sb.upload_storage_file("file-transfers", path, raw, rf.content_type or "image/png")
                    uploaded_images.append(sb.create_signed_url("file-transfers", path, expires_in=31536000))

    cad_url = ""
    if cad_file and cad_file.filename:
        raw_cad = await cad_file.read()
        if raw_cad:
            cad_path = f"{user['id']}/cad/{uuid.uuid4()}_{cad_file.filename.replace(' ', '_')}"
            try:
                sb.upload_storage_file("portfolio-assets", cad_path, raw_cad)
                cad_url = sb.get_public_url("portfolio-assets", cad_path)
            except SupabaseError:
                sb.upload_storage_file("file-transfers", cad_path, raw_cad)
                cad_url = sb.create_signed_url("file-transfers", cad_path, expires_in=31536000)

    sw_list = software or ["Rhinoceros"]
    description = f"[CATEGORY] {category}\n[SOFTWARE] {', '.join(sw_list)}\n[CAD_FILE] {cad_url}\n\n{narrative.strip()}"
    try:
        sb.insert(
            "designer_portfolio_items",
            {
                "designer_id": user["id"],
                "title": title.strip(),
                "description": description,
                "images": uploaded_images,
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        return RedirectResponse(url="/portfolio", status_code=303)
    except SupabaseError as exc:
        return templates.TemplateResponse(
            request,
            "portfolio/form.html",
            {
                **ctx,
                "mode": "create",
                "item": {"title": title},
                "parsed": {"category": category, "software": sw_list, "cad_file": cad_url, "narrative": narrative},
                "software_options": SOFTWARE_OPTIONS,
                "error": str(exc),
            },
            status_code=400,
        )


@router.get("/portfolio/edit/{item_id}")
async def edit_portfolio_page(request: Request, item_id: str, user: dict = Depends(require_user_or_redirect)):
    ctx = build_shell_context(user, active_nav="portfolio")
    rows = sb.select("designer_portfolio_items", filters={"id": f"eq.{item_id}", "designer_id": f"eq.{user['id']}"}, limit=1)
    if not rows:
        return RedirectResponse(url="/portfolio", status_code=303)
    item = rows[0]
    parsed = _parse_portfolio_description(item.get("description") or "")
    return templates.TemplateResponse(
        request,
        "portfolio/form.html",
        {
            **ctx,
            "mode": "edit",
            "item": item,
            "parsed": parsed,
            "software_options": SOFTWARE_OPTIONS,
            "error": None,
        },
    )


@router.post("/portfolio/edit/{item_id}")
async def edit_portfolio_submit(
    request: Request,
    item_id: str,
    title: str = Form(...),
    category: str = Form("3D CAD Modeling"),
    software: List[str] = Form([]),
    narrative: str = Form(""),
    image_urls_text: str = Form(""),
    user: dict = Depends(require_user_or_redirect),
):
    rows = sb.select("designer_portfolio_items", filters={"id": f"eq.{item_id}", "designer_id": f"eq.{user['id']}"}, limit=1)
    if not rows:
        return RedirectResponse(url="/portfolio", status_code=303)
    old_parsed = _parse_portfolio_description(rows[0].get("description") or "")
    images = [u.strip() for u in image_urls_text.splitlines() if u.strip()]
    if not images:
        images = rows[0].get("images") or []
    sw_list = software or ["Rhinoceros"]
    description = f"[CATEGORY] {category}\n[SOFTWARE] {', '.join(sw_list)}\n[CAD_FILE] {old_parsed['cad_file']}\n\n{narrative.strip()}"
    sb.update(
        "designer_portfolio_items",
        {"title": title.strip(), "description": description, "images": images},
        filters={"id": f"eq.{item_id}", "designer_id": f"eq.{user['id']}"},
    )
    return RedirectResponse(url="/portfolio", status_code=303)


@router.post("/portfolio/delete/{item_id}")
async def delete_portfolio_submit(item_id: str, user: dict = Depends(require_user_or_redirect)):
    sb.delete("designer_portfolio_items", filters={"id": f"eq.{item_id}", "designer_id": f"eq.{user['id']}"})
    return RedirectResponse(url="/portfolio", status_code=303)


@router.get("/api/portfolio/{target_id}")
async def api_public_portfolio(target_id: str):
    try:
        return JSONResponse(_resolve_portfolio_bundle(target_id))
    except Exception as exc:
        return JSONResponse({"items": [], "designer": None, "authUserId": target_id, "completedJobsCount": 0, "error": str(exc)}, status_code=500)


@router.get("/portfolio/{target_id}")
async def public_portfolio_page(request: Request, target_id: str):
    user = get_current_user(request)
    ctx = build_shell_context(user, active_nav="portfolio")
    bundle = _resolve_portfolio_bundle(target_id)
    return templates.TemplateResponse(
        request,
        "portfolio/public.html",
        {**ctx, "show_chrome": bool(user), **bundle},
    )
