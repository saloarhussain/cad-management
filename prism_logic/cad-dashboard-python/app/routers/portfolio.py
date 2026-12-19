import json
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Body, Depends, File, Form, Request, UploadFile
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


_CAD_EXT_RE = re.compile(r"\.(glb|gltf|stl|obj|3dm|step|stp|fbx|iges|igs|sldprt|dwg|dxf)($|\?)", re.I)

_SOFTWARE_META_MAP = [
    ("rhino", "Rhinoceros 3D", "/static/images/rhino-logo.png", "NURBS & Computational CAD"),
    ("matrixgold", "MatrixGold", "/static/images/matrixgold-logo.png", "Parametric Jewelry Suite"),
    ("keyshot", "KeyShot", "/static/images/keyshot-logo.jpg", "Real-Time Ray-Tracing & Rendering"),
    ("zbrush", "ZBrush", "/static/images/zbrush-logo.jpg", "High-Poly Digital Sculpting"),
    ("solidworks", "SolidWorks", "/static/images/solidworks-logo.png", "Mechanical Parametric Design"),
    ("jewelcad", "JewelCAD", "/static/images/jewelcad-logo.png", "Jewelry CAD & Stone Settings"),
    ("blender", "Blender", "/static/images/blender-logo.png", "3D Mesh & Shader Pipeline"),
]


def _resolve_software_list(raw_software: List[str], raw_desc: str = "") -> List[Dict[str, Optional[str]]]:
    items = [s.strip() for s in raw_software if s and s.strip()]
    if not items and raw_desc:
        low = raw_desc.lower()
        for key, name, _, _ in _SOFTWARE_META_MAP:
            if key in low and not any(key in it.lower() for it in items):
                items.append(name)
    if not items:
        items = ["Rhinoceros 3D"]

    seen = set()
    result: List[Dict[str, Optional[str]]] = []
    for clean in items:
        low = clean.lower()
        matched = False
        for key, name, logo, role in _SOFTWARE_META_MAP:
            if key in low:
                if name not in seen:
                    seen.add(name)
                    result.append({"name": name, "logo": logo, "role": role})
                matched = True
                break
        if not matched and clean not in seen:
            seen.add(clean)
            result.append({"name": clean, "logo": None, "role": "CAD & 3D Modeling Suite"})
    return result


def _extract_item_images(raw_images: Any, fallback_image: Any = None) -> List[str]:
    imgs: List[str] = []
    if isinstance(raw_images, list):
        imgs = [x for x in raw_images if isinstance(x, str) and x.strip() and not _CAD_EXT_RE.search(x)]
    elif isinstance(raw_images, str) and raw_images.strip():
        try:
            parsed = json.loads(raw_images)
            if isinstance(parsed, list):
                imgs = [x for x in parsed if isinstance(x, str) and x.strip() and not _CAD_EXT_RE.search(x)]
            elif isinstance(parsed, str) and not _CAD_EXT_RE.search(parsed):
                imgs = [parsed]
        except Exception:
            imgs = [
                s.strip()
                for s in raw_images.split(",")
                if s.strip() and not _CAD_EXT_RE.search(s.strip())
            ]
    if isinstance(fallback_image, str) and fallback_image.strip() and not _CAD_EXT_RE.search(fallback_image):
        if fallback_image not in imgs:
            imgs.insert(0, fallback_image)
    return imgs


def _extract_cad_url(item: Dict[str, Any], parsed_cad: str = "") -> str:
    for key in ("cad_file", "cad_file_url", "cadFileUrl", "model_url", "modelUrl"):
        val = item.get(key)
        if isinstance(val, str) and len(val.strip()) > 5:
            return val.strip()
    if parsed_cad and parsed_cad.lower() not in ("none", "null", "undefined") and len(parsed_cad) > 5:
        return parsed_cad
    for key in ("cad_files", "cadFiles", "files"):
        raw = item.get(key)
        if isinstance(raw, str) and raw.strip():
            try:
                raw = json.loads(raw)
            except Exception:
                if _CAD_EXT_RE.search(raw):
                    return raw.strip()
                continue
        if isinstance(raw, list):
            for f in raw:
                if isinstance(f, str) and _CAD_EXT_RE.search(f):
                    return f
                if isinstance(f, dict) and isinstance(f.get("url"), str) and f["url"].strip():
                    return f["url"].strip()
    raw_imgs = item.get("images")
    if isinstance(raw_imgs, list):
        for img in raw_imgs:
            if isinstance(img, str) and _CAD_EXT_RE.search(img):
                return img
    return ""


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
            "bio": rec.get("bio") or s.get("bio") or "",
            "location": s.get("city") or s.get("country") or rec.get("location") or "",
            "timezone": s.get("timezone") or "",
            "skills": rec.get("skills") or ["3D CAD Modeling", "Jewelry Design", "Rendering", "Rhino 3D"],
            "username": s.get("username"),
        }

    items = sb.select(
        "designer_portfolio_items",
        filters={"designer_id": f"eq.{auth_user_id}"},
        order="created_at.desc",
    )
    categories: List[str] = []
    seen_cats = set()
    for item in items:
        parsed = _parse_portfolio_description(item.get("description") or "")
        item["parsed"] = parsed
        item["display_images"] = _extract_item_images(item.get("images"), item.get("image"))
        item["cad_url"] = _extract_cad_url(item, parsed.get("cad_file", ""))
        item["software_list"] = _resolve_software_list(parsed.get("software") or [], item.get("description") or "")
        item["software_label"] = ", ".join(s["name"] for s in item["software_list"])
        cat_upper = (parsed.get("category") or "3D CAD Modeling").strip().upper()
        item["category_upper"] = cat_upper
        if cat_upper and cat_upper not in seen_cats:
            seen_cats.add(cat_upper)
            categories.append(cat_upper)

    products: List[Dict[str, Any]] = []
    try:
        raw_products = sb.select(
            "products",
            filters={"user_id": f"eq.{auth_user_id}"},
            order="created_at.desc",
            limit=50,
        )
        for p in raw_products:
            cad_files = p.get("cad_files") or p.get("cadFiles") or []
            if isinstance(cad_files, str):
                try:
                    cad_files = json.loads(cad_files)
                except Exception:
                    cad_files = []
            products.append({
                "id": p.get("id"),
                "name": p.get("name") or "Product",
                "price": p.get("price") or "",
                "image": p.get("image") or "",
                "images": _extract_item_images(p.get("images"), p.get("image")),
                "productType": p.get("product_type") or p.get("productType") or "N/A",
                "ringSize": p.get("ring_size") or p.get("ringSize") or "",
                "mainGems": p.get("main_gems") or p.get("mainGems") or "",
                "metalWeight": p.get("metal_weight") or p.get("metalWeight") or "",
                "cadFiles": cad_files if isinstance(cad_files, list) else [],
            })
    except SupabaseError:
        products = []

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
        "products": products,
        "categories": categories,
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


@router.post("/api/portfolio/{target_id}/hire")
async def api_submit_hire_proposal(request: Request, target_id: str, payload: dict = Body(...)):
    user = get_current_user(request)
    if not user:
        return JSONResponse(
            {"success": False, "error": "Please sign in or create an account to submit a hire proposal."},
            status_code=401,
        )

    title = str(payload.get("title") or "").strip()
    description = str(payload.get("description") or "").strip()
    message = str(payload.get("message") or "").strip()
    client_name = str(payload.get("clientName") or "").strip()
    client_email = str(payload.get("clientEmail") or "").strip()
    client_phone = str(payload.get("clientPhone") or "").strip()
    budget = str(payload.get("budget") or "0").strip() or "0"
    currency = str(payload.get("currency") or "$").strip() or "$"
    deadline_date = str(payload.get("deadlineDate") or "").strip()

    if not title:
        return JSONResponse({"success": False, "error": "Please specify a project title."}, status_code=400)
    if not description and not message:
        return JSONResponse({"success": False, "error": "Please describe your project brief."}, status_code=400)
    if not client_name:
        return JSONResponse({"success": False, "error": "Please enter your name."}, status_code=400)
    if not client_email or "@" not in client_email:
        return JSONResponse({"success": False, "error": "Please provide a valid email."}, status_code=400)

    bundle = _resolve_portfolio_bundle(target_id)
    designer = bundle.get("designer")
    owner_id = bundle.get("authUserId")
    if not designer or not owner_id:
        return JSONResponse({"success": False, "error": "Designer profile could not be found."}, status_code=404)

    project_id = str(int(time.time() * 1000))
    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    full_desc = (
        f"Client: {client_name} ({client_email}{(' | ' + client_phone) if client_phone else ''})\n"
        f"Budget: {currency} {budget}\nDeadline: {deadline_date or 'Flexible'}\n\n"
        f"Project Scope:\n{description or message}"
        f"{(chr(10) + chr(10) + 'Client Note:' + chr(10) + message) if (description and message) else ''}"
    )

    try:
        sb.insert("projects", {
            "id": project_id,
            "title": title,
            "client": client_name,
            "designer": designer.get("fullName") or "Designer",
            "description": full_desc,
            "status": "Pending Review",
            "paymentStatus": "Unpaid",
            "revenue": budget,
            "revenueCurrency": currency,
            "expense": "0",
            "expenseCurrency": currency,
            "orderDate": today_iso,
            "deadlineDate": deadline_date,
            "createdAt": datetime.now(timezone.utc).isoformat(),
            "user_id": owner_id,
        })
        try:
            sb.insert("chat_messages", {
                "project_id": project_id,
                "sender_id": user["id"],
                "sender_name": client_name,
                "sender_role": "agency",
                "content": (
                    f"HIRE PROPOSAL & COMMISSION INQUIRY\n\nProject: {title}\n"
                    f"Client: {client_name} ({client_email})\nBudget: {currency} {budget}\n"
                    f"Deadline: {deadline_date or 'Flexible'}\n\nBrief:\n{description or message}"
                ),
                "user_id": owner_id,
                "is_read": False,
                "created_at": datetime.now(timezone.utc).isoformat(),
            })
        except Exception:
            pass
        try:
            sb.insert("notifications", {
                "user_id": owner_id,
                "type": "hire",
                "title": f"New Hire Proposal: {client_name}",
                "content": f"{title} • {currency}{budget}",
                "link": "/inbox",
                "is_read": False,
            })
        except Exception:
            pass
        return JSONResponse({"success": True, "projectId": project_id, "designerName": designer.get("fullName")})
    except Exception as exc:
        return JSONResponse({"success": False, "error": str(exc)}, status_code=500)


@router.post("/api/portfolio/{target_id}/message")
async def api_send_direct_message(request: Request, target_id: str, payload: dict = Body(...)):
    user = get_current_user(request)
    if not user:
        return JSONResponse(
            {"success": False, "error": "Please sign in or create an account to send a direct message."},
            status_code=401,
        )

    sender_name = str(payload.get("senderName") or "").strip()
    sender_email = str(payload.get("senderEmail") or "").strip()
    sender_phone = str(payload.get("senderPhone") or "").strip()
    subject = str(payload.get("subject") or "").strip()
    message = str(payload.get("message") or "").strip()

    if not sender_name:
        return JSONResponse({"success": False, "error": "Please enter your name."}, status_code=400)
    if not sender_email or "@" not in sender_email:
        return JSONResponse({"success": False, "error": "Please provide a valid email."}, status_code=400)
    if not message:
        return JSONResponse({"success": False, "error": "Please enter your message."}, status_code=400)

    bundle = _resolve_portfolio_bundle(target_id)
    designer = bundle.get("designer")
    owner_id = bundle.get("authUserId")
    if not designer or not owner_id:
        return JSONResponse({"success": False, "error": "Designer profile could not be found."}, status_code=404)

    thread_id = str(int(time.time() * 1000))
    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    resolved_subject = subject or f"Direct Message from {sender_name}"

    try:
        sb.insert("projects", {
            "id": thread_id,
            "orderId": f"DM-{thread_id}",
            "title": resolved_subject,
            "client": sender_name,
            "designer": designer.get("fullName") or "Designer",
            "description": f"Direct message inquiry from {sender_name} ({sender_email}{(' | ' + sender_phone) if sender_phone else ''})\n\n{message}",
            "status": "Direct Message",
            "paymentStatus": "Unpaid",
            "revenue": "0",
            "revenueCurrency": "$",
            "expense": "0",
            "expenseCurrency": "$",
            "orderDate": today_iso,
            "deadlineDate": "",
            "createdAt": datetime.now(timezone.utc).isoformat(),
            "user_id": owner_id,
        })
        try:
            sb.insert("chat_messages", {
                "project_id": thread_id,
                "sender_id": user["id"],
                "sender_name": sender_name,
                "sender_role": "agency",
                "content": f"DIRECT MESSAGE\n\nFrom: {sender_name} ({sender_email})\nSubject: {resolved_subject}\n\n{message}",
                "user_id": owner_id,
                "is_read": False,
                "created_at": datetime.now(timezone.utc).isoformat(),
            })
        except Exception:
            pass
        try:
            sb.insert("notifications", {
                "user_id": owner_id,
                "type": "message",
                "title": f"Direct Message: {sender_name}",
                "content": resolved_subject,
                "link": "/inbox",
                "is_read": False,
            })
        except Exception:
            pass
        return JSONResponse({"success": True, "threadId": thread_id, "designerName": designer.get("fullName")})
    except Exception as exc:
        return JSONResponse({"success": False, "error": str(exc)}, status_code=500)


@router.get("/portfolio/{target_id}")
async def public_portfolio_page(request: Request, target_id: str):
    user = get_current_user(request)
    bundle = _resolve_portfolio_bundle(target_id)
    is_owner = bool(user and str(user.get("id")) == str(bundle.get("authUserId")))
    return templates.TemplateResponse(
        request,
        "portfolio/public.html",
        {
            "user": user,
            "is_authenticated": bool(user),
            "is_owner": is_owner,
            "target_id": target_id,
            "show_chrome": False,
            **bundle,
        },
    )
