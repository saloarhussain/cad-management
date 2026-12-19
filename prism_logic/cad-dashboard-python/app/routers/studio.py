import json
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import quote
import requests
from fastapi import APIRouter, Body, Depends, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from app.auth import get_current_user, require_user_or_redirect
from app.config import BASE_DIR, settings
from app.services.context import (
    build_shell_context,
    get_app_origin,
    is_founder_user,
    resolve_designer_projects,
)
from app.services.currency import GLOBAL_CURRENCIES, get_currency_symbol
from app.services.dashboard import get_effective_expense, is_project_cancelled, is_project_paid_out
from app.supabase_client import SupabaseError, sb

router = APIRouter()
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

_BANGLISH_MAP = {
    "hi": "Ei je",
    "hello": "Salam / Hello",
    "hey": "Ei je",
    "how are you": "Kemon achen?",
    "how are you?": "Kemon achen?",
    "i am fine": "Ami bhalo achi",
    "yes": "Hae",
    "no": "Na",
    "okay": "Thik ache",
    "ok": "Thik ache",
    "thanks": "Dhonnobad",
    "thank you": "Onek dhonnobad",
    "good morning": "Shuprobhat",
    "good night": "Shubho ratri",
    "bye": "Allah hafez",
}


def _fallback_translate(text: str) -> str:
    clean = (text or "").strip()
    if not clean or (clean.startswith("<") and clean.endswith(">")):
        return clean
    return _BANGLISH_MAP.get(clean.lower(), clean)


# --- Render Studio ---

@router.get("/render")
async def render_studio_page(request: Request):
    user = get_current_user(request)
    ctx = build_shell_context(user, active_nav="render")
    return templates.TemplateResponse(request, "render.html", {**ctx, "show_chrome": bool(user)})


# --- Support Center ---

@router.get("/support")
async def support_list_page(request: Request, user: dict = Depends(require_user_or_redirect)):
    ctx = build_shell_context(user, active_nav="settings")
    try:
        tickets = sb.select("support_tickets", filters={"user_id": f"eq.{user['id']}"}, order="created_at.desc")
        error = None
    except SupabaseError as exc:
        tickets = []
        error = str(exc)
    return templates.TemplateResponse(request, "support/list.html", {**ctx, "tickets": tickets, "error": error})


@router.get("/support/new")
async def support_new_page(request: Request, user: dict = Depends(require_user_or_redirect)):
    ctx = build_shell_context(user, active_nav="settings")
    return templates.TemplateResponse(request, "support/new.html", {**ctx, "error": None})


@router.post("/support/new")
async def support_new_submit(
    request: Request,
    subject: str = Form(...),
    priority: str = Form("medium"),
    description: str = Form(...),
    user: dict = Depends(require_user_or_redirect),
):
    ctx = build_shell_context(user, active_nav="settings")
    try:
        ticket = sb.insert(
            "support_tickets",
            {
                "user_id": user["id"],
                "subject": subject.strip(),
                "description": description.strip(),
                "priority": priority,
                "status": "open",
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        return RedirectResponse(url=f"/support/{ticket.get('id')}", status_code=303)
    except SupabaseError as exc:
        return templates.TemplateResponse(request, "support/new.html", {**ctx, "error": str(exc)}, status_code=400)


@router.get("/support/{ticket_id}")
async def support_detail_page(request: Request, ticket_id: str, user: dict = Depends(require_user_or_redirect)):
    ctx = build_shell_context(user, active_nav="settings")
    rows = sb.select("support_tickets", filters={"id": f"eq.{ticket_id}"}, limit=1)
    if not rows:
        return RedirectResponse(url="/support", status_code=303)
    ticket = rows[0]
    if str(ticket.get("user_id")) != str(user["id"]) and not is_founder_user(user):
        return RedirectResponse(url="/support", status_code=303)
    try:
        replies = sb.select("support_replies", filters={"ticket_id": f"eq.{ticket_id}"}, order="created_at.asc")
    except SupabaseError:
        replies = []
    return templates.TemplateResponse(
        request,
        "support/detail.html",
        {**ctx, "ticket": ticket, "replies": replies, "is_admin_view": False},
    )


@router.post("/support/{ticket_id}/reply")
async def support_reply_submit(
    ticket_id: str,
    message: str = Form(...),
    is_admin: str = Form("0"),
    user: dict = Depends(require_user_or_redirect),
):
    admin_reply = is_admin == "1" and is_founder_user(user)
    try:
        sb.insert(
            "support_replies",
            {
                "ticket_id": ticket_id,
                "user_id": user["id"],
                "message": message.strip(),
                "is_admin": admin_reply,
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        sb.update(
            "support_tickets",
            {"status": "answered" if admin_reply else "open", "updated_at": datetime.now(timezone.utc).isoformat()},
            filters={"id": f"eq.{ticket_id}"},
        )
    except SupabaseError:
        pass
    base = "/admin/support" if admin_reply else "/support"
    return RedirectResponse(url=f"{base}/{ticket_id}", status_code=303)


@router.post("/support/{ticket_id}/close")
async def support_close_submit(ticket_id: str, user: dict = Depends(require_user_or_redirect)):
    sb.update(
        "support_tickets",
        {"status": "closed", "updated_at": datetime.now(timezone.utc).isoformat()},
        filters={"id": f"eq.{ticket_id}"},
    )
    return RedirectResponse(url=f"/support/{ticket_id}", status_code=303)


# --- Designer Workstation ---

@router.get("/designer")
async def designer_dashboard_page(request: Request, user: dict = Depends(require_user_or_redirect)):
    ctx = build_shell_context(user, active_nav="home")
    res = resolve_designer_projects(user)
    projects = res["projects"]
    active_jobs = [p for p in projects if not is_project_cancelled(p) and str(p.get("status") or "").lower() not in {"completed", "delivered"}]
    completed_jobs = [p for p in projects if str(p.get("status") or "").lower() in {"completed", "delivered"}]
    pending_payout = sum(
        get_effective_expense(p)
        for p in completed_jobs
        if not is_project_paid_out(p)
    )
    total_earned = sum(
        get_effective_expense(p)
        for p in projects
        if is_project_paid_out(p)
    )
    return templates.TemplateResponse(
        request,
        "designer/index.html",
        {
            **ctx,
            "designer": res["designer"],
            "projects": projects,
            "active_jobs_count": len(active_jobs),
            "completed_jobs_count": len(completed_jobs),
            "pending_payout": pending_payout,
            "total_earned": total_earned,
        },
    )


@router.get("/designer/profile")
async def designer_profile_page(request: Request, saved: str = "", user: dict = Depends(require_user_or_redirect)):
    ctx = build_shell_context(user, active_nav="settings")
    res = resolve_designer_projects(user)
    return templates.TemplateResponse(
        request,
        "designer/profile.html",
        {**ctx, "designer": res["designer"] or {}, "saved": saved == "1"},
    )


@router.post("/designer/profile")
async def designer_profile_submit(
    full_name: str = Form(...),
    phone: str = Form(""),
    specialty: str = Form("CAD Specialist"),
    bio: str = Form(""),
    skills_csv: str = Form(""),
    user: dict = Depends(require_user_or_redirect),
):
    skills = [s.strip() for s in skills_csv.split(",") if s.strip()]
    email = str(user.get("email") or "").strip().lower()
    existing = sb.select("designers", filters={"email": f"ilike.{email}"}, limit=1) if email else []
    payload = {
        "fullName": full_name.strip(),
        "phone": phone.strip(),
        "specialty": specialty.strip(),
        "bio": bio.strip(),
        "skills": skills,
    }
    if existing:
        sb.update("designers", payload, filters={"id": f"eq.{existing[0]['id']}"})
    else:
        payload["user_id"] = user["id"]
        payload["email"] = email
        payload["status"] = "Active"
        sb.insert("designers", payload)
    return RedirectResponse(url="/designer/profile?saved=1", status_code=303)


# --- Client Brief, Project Request, Sample Brief, 3D Viewport ---

@router.get("/brief/{project_id}")
async def client_brief_page(request: Request, project_id: str, submitted: str = ""):
    rows = sb.select("projects", filters={"id": f"eq.{project_id}"}, limit=1)
    project = rows[0] if rows else None
    return templates.TemplateResponse(
        request,
        "projects/brief.html",
        {"show_chrome": False, "project": project, "submitted": submitted == "1"},
        status_code=200 if project else 404,
    )


@router.post("/brief/{project_id}")
async def client_brief_submit(
    project_id: str,
    vision: str = Form(""),
    colors: str = Form(""),
    materials: str = Form(""),
    target_audience: str = Form(""),
):
    brief_notes = (
        f"[CLIENT BRIEF]\nVision: {vision.strip()}\nColors: {colors.strip()}\n"
        f"Materials: {materials.strip()}\nTarget Audience: {target_audience.strip()}"
    )
    sb.update("projects", {"notes": brief_notes}, filters={"id": f"eq.{project_id}"})
    return RedirectResponse(url=f"/brief/{project_id}?submitted=1", status_code=303)


_INTAKE_ALLOWED_EXTS = {
    "png", "jpg", "jpeg", "webp", "gif", "svg",
    "pdf", "dxf", "zip",
    "3dm", "stl", "obj", "step", "stp", "igs", "iges",
    "mp4", "mov", "webm",
}
_INTAKE_MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB per file


def _load_intake_context(client_id: str, client_name: str) -> Dict[str, Any]:
    """Fetch client contact defaults and owning studio branding for the public intake form."""
    client_row: Optional[Dict[str, Any]] = None
    studio_name = "CADONCE Studio"
    studio_logo = ""
    owner_id: Optional[str] = None

    if client_id.strip():
        try:
            rows = sb.select("clients", filters={"id": f"eq.{client_id.strip()}"}, limit=1)
            if rows:
                client_row = rows[0]
                owner_id = client_row.get("user_id")
        except Exception:
            client_row = None

    if owner_id:
        try:
            s_rows = sb.select("settings", filters={"user_id": f"eq.{owner_id}"}, limit=1)
            if s_rows:
                s = s_rows[0]
                studio_name = (
                    str(s.get("organizationName") or s.get("companyName") or s.get("businessName") or "").strip()
                    or "CADONCE Studio"
                )
                studio_logo = str(s.get("logoUrl") or s.get("brandLogo") or s.get("logo") or "").strip()
        except Exception:
            pass

    resolved_name = client_name.strip()
    if not resolved_name and client_row:
        resolved_name = str(client_row.get("companyName") or client_row.get("name") or "").strip()

    contact_defaults = {
        "name": str((client_row or {}).get("name") or "").strip(),
        "email": str((client_row or {}).get("email") or "").strip(),
        "phone": str((client_row or {}).get("phone") or (client_row or {}).get("mobile") or "").strip(),
    }

    return {
        "client_id": client_id.strip(),
        "client_name": resolved_name,
        "owner_id": owner_id,
        "client_valid": bool(client_row and owner_id),
        "studio_name": studio_name,
        "studio_logo": studio_logo,
        "contact": contact_defaults,
        "currencies": GLOBAL_CURRENCIES,
        "today_iso": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    }


def _build_intake_description(fields: Dict[str, Any]) -> str:
    """Assemble structured technical specifications and client brief for the studio detail view."""
    sections: List[str] = []

    def _add_section(heading: str, items: List[tuple[str, str]]) -> None:
        lines = [f"- {label}: {val}" for label, val in items if val and val.strip()]
        if lines:
            sections.append(f"[{heading}]\n" + "\n".join(lines))

    _add_section("PROJECT SUMMARY", [
        ("Client Ref / SKU / PO", fields.get("clientRef", "")),
        ("Category / Piece Type", fields.get("category", "")),
        ("Priority / Urgency", fields.get("priority", "")),
        ("Quantity / Variants", fields.get("quantity", "")),
        ("NDA / Confidentiality", "Strictly Confidential (Do not publish in portfolio)" if fields.get("ndaRequired") else ""),
    ])

    center_stone_parts = [
        fields.get("centerStoneCarat", "").strip(),
        fields.get("centerStoneShape", "").strip(),
        fields.get("centerStoneType", "").strip(),
    ]
    center_stone_summary = " ".join(p for p in center_stone_parts if p)
    if fields.get("centerStoneSize", "").strip():
        center_stone_summary = (
            f"{center_stone_summary} ({fields['centerStoneSize'].strip()})"
            if center_stone_summary
            else fields["centerStoneSize"].strip()
        )

    dim_val = fields.get("dimensions", "").strip()
    if dim_val and fields.get("dimensionUnit", "").strip():
        dim_val = f"{dim_val} {fields['dimensionUnit'].strip()}"

    ring_val = fields.get("ringSize", "").strip()
    if ring_val and fields.get("sizeSystem", "").strip():
        ring_val = f"{fields['sizeSystem'].strip()} {ring_val}"

    _add_section("TECHNICAL SPECIFICATIONS", [
        ("Metal Alloy / Karat", fields.get("metalAlloy", "")),
        ("Surface Finish", fields.get("metalFinish", "")),
        ("Ring Size / Length", ring_val),
        ("Overall Dimensions", dim_val),
        ("Target Metal Weight", fields.get("targetWeight", "")),
        ("Band / Shank / Wall Specs", fields.get("bandSpecs", "")),
        ("Center Stone", center_stone_summary),
        ("Setting Style", fields.get("settingStyle", "")),
        ("Accent / Melee Stones", fields.get("accentStones", "")),
        ("Engraving / Hallmarking", fields.get("engraving", "")),
        ("Casting & Tolerance Notes", fields.get("castingNotes", "")),
    ])

    deliverables: List[str] = fields.get("deliverables") or []
    style_tags: List[str] = fields.get("styleTags") or []
    _add_section("DELIVERABLES & STYLE", [
        ("Required Deliverables", ", ".join(deliverables)),
        ("Style / Aesthetic", ", ".join(style_tags)),
    ])

    brief_text = fields.get("description", "").strip()
    if brief_text:
        sections.append(f"[DESIGN BRIEF]\n{brief_text}")

    ext_links = fields.get("externalLinks", "").strip()
    if ext_links:
        sections.append(f"[EXTERNAL REFERENCE LINKS]\n{ext_links}")

    _add_section("CLIENT CONTACT", [
        ("Contact Name", fields.get("contactName", "")),
        ("Email", fields.get("contactEmail", "")),
        ("Phone / WhatsApp", fields.get("contactPhone", "")),
        ("Preferred Channel", fields.get("contactChannel", "")),
    ])

    return "\n\n".join(sections).strip()


@router.get("/projects/request")
async def project_request_page(
    request: Request,
    clientId: str = "",
    clientName: str = "",
    submitted: str = "",
    ref: str = "",
    title: str = "",
    deadline: str = "",
    budget: str = "",
    currency: str = "",
):
    ctx = _load_intake_context(clientId, clientName)
    return templates.TemplateResponse(
        request,
        "projects/request.html",
        {
            "show_chrome": False,
            **ctx,
            "submitted": submitted == "1",
            "receipt": {
                "ref": ref.strip(),
                "title": title.strip(),
                "deadline": deadline.strip(),
                "budget": budget.strip(),
                "currency": currency.strip(),
                "currency_symbol": get_currency_symbol(currency or "USD") if currency else "$",
            },
            "error": None,
        },
    )


@router.post("/api/projects/request/upload")
async def project_request_upload(
    clientId: str = Form(...),
    file: UploadFile = File(...),
):
    client_rows = sb.select("clients", filters={"id": f"eq.{clientId.strip()}"}, limit=1)
    if not client_rows or not client_rows[0].get("user_id"):
        return JSONResponse({"success": False, "error": "Invalid client intake link."}, status_code=403)

    owner_id = client_rows[0]["user_id"]
    if not file or not file.filename:
        return JSONResponse({"success": False, "error": "No file selected."}, status_code=400)

    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", file.filename).strip("_") or "asset"
    ext = safe_name.rsplit(".", 1)[-1].lower() if "." in safe_name else ""
    if ext not in _INTAKE_ALLOWED_EXTS:
        return JSONResponse(
            {"success": False, "error": f"File type .{ext or 'unknown'} is not supported."},
            status_code=400,
        )

    raw = await file.read()
    if not raw:
        return JSONResponse({"success": False, "error": "Uploaded file is empty."}, status_code=400)
    if len(raw) > _INTAKE_MAX_UPLOAD_BYTES:
        return JSONResponse({"success": False, "error": "File exceeds 25 MB limit."}, status_code=400)

    content_type = file.content_type or "application/octet-stream"
    if content_type.startswith("video/") or ext in {"mp4", "mov", "webm"}:
        media_type = "video"
    elif ext in {"3dm", "stl", "obj", "step", "stp", "igs", "iges", "dxf"}:
        media_type = "cad"
    elif ext in {"pdf", "zip"}:
        media_type = "document"
    else:
        media_type = "image"

    storage_path = f"{owner_id}/intake-requests/{uuid.uuid4()}_{safe_name}"
    try:
        try:
            sb.upload_storage_file("portfolio-assets", storage_path, raw, content_type)
            public_url = sb.get_public_url("portfolio-assets", storage_path)
        except SupabaseError:
            sb.upload_storage_file("file-transfers", storage_path, raw, content_type)
            public_url = sb.create_signed_url("file-transfers", storage_path, expires_in=31536000)
        return JSONResponse({
            "success": True,
            "url": public_url,
            "type": media_type,
            "name": file.filename,
            "size": len(raw),
            "uploadedAt": datetime.now(timezone.utc).isoformat(),
        })
    except Exception as err:
        return JSONResponse({"success": False, "error": f"Upload failed: {err}"}, status_code=500)


@router.post("/projects/request")
async def project_request_submit(request: Request):
    form = await request.form()
    client_id = str(form.get("clientId") or "").strip()
    client_name = str(form.get("clientName") or "").strip()
    title = str(form.get("title") or "").strip()
    description = str(form.get("description") or "").strip()
    budget = str(form.get("budget") or "0").strip() or "0"
    currency = str(form.get("currency") or "USD").strip().upper() or "USD"
    deadline_date = str(form.get("deadlineDate") or "").strip()

    ctx = _load_intake_context(client_id, client_name)
    owner_id = ctx.get("owner_id")
    if not owner_id:
        return templates.TemplateResponse(
            request,
            "projects/request.html",
            {
                "show_chrome": False,
                **ctx,
                "submitted": False,
                "receipt": {},
                "error": "Invalid client link. Please request a fresh intake link from your studio.",
            },
            status_code=400,
        )

    if not title:
        return templates.TemplateResponse(
            request,
            "projects/request.html",
            {
                "show_chrome": False,
                **ctx,
                "submitted": False,
                "receipt": {},
                "error": "Please enter a project title before submitting.",
            },
            status_code=400,
        )

    deliverables = [str(v).strip() for v in form.getlist("deliverables") if str(v).strip()]
    style_tags = [str(v).strip() for v in form.getlist("styleTags") if str(v).strip()]

    images_list: List[Dict[str, Any]] = []
    raw_images_json = str(form.get("images_json") or "").strip()
    if raw_images_json:
        try:
            parsed_imgs = json.loads(raw_images_json)
            if isinstance(parsed_imgs, list):
                for item in parsed_imgs:
                    if isinstance(item, dict) and item.get("url"):
                        images_list.append({
                            "url": str(item["url"]),
                            "type": str(item.get("type") or "image"),
                            "name": str(item.get("name") or "Reference"),
                            "uploadedAt": str(item.get("uploadedAt") or datetime.now(timezone.utc).isoformat()),
                        })
        except Exception:
            pass

    fields: Dict[str, Any] = {
        "clientRef": str(form.get("clientRef") or "").strip(),
        "category": str(form.get("category") or "").strip(),
        "priority": str(form.get("priority") or "Standard").strip(),
        "quantity": str(form.get("quantity") or "").strip(),
        "metalAlloy": str(form.get("metalAlloy") or "").strip(),
        "metalFinish": str(form.get("metalFinish") or "").strip(),
        "ringSize": str(form.get("ringSize") or "").strip(),
        "sizeSystem": str(form.get("sizeSystem") or "").strip(),
        "dimensions": str(form.get("dimensions") or "").strip(),
        "dimensionUnit": str(form.get("dimensionUnit") or "mm").strip(),
        "targetWeight": str(form.get("targetWeight") or "").strip(),
        "bandSpecs": str(form.get("bandSpecs") or "").strip(),
        "centerStoneType": str(form.get("centerStoneType") or "").strip(),
        "centerStoneShape": str(form.get("centerStoneShape") or "").strip(),
        "centerStoneSize": str(form.get("centerStoneSize") or "").strip(),
        "centerStoneCarat": str(form.get("centerStoneCarat") or "").strip(),
        "accentStones": str(form.get("accentStones") or "").strip(),
        "settingStyle": str(form.get("settingStyle") or "").strip(),
        "engraving": str(form.get("engraving") or "").strip(),
        "castingNotes": str(form.get("castingNotes") or "").strip(),
        "deliverables": deliverables,
        "styleTags": style_tags,
        "description": description,
        "externalLinks": str(form.get("externalLinks") or "").strip(),
        "contactName": str(form.get("contactName") or "").strip(),
        "contactEmail": str(form.get("contactEmail") or "").strip(),
        "contactPhone": str(form.get("contactPhone") or "").strip(),
        "contactChannel": str(form.get("contactChannel") or "").strip(),
        "ndaRequired": form.get("ndaRequired") in ("on", "true", "1", "yes"),
    }

    structured_desc = _build_intake_description(fields)

    tags: List[str] = ["Client Intake"]
    for candidate in [fields["category"], fields["metalAlloy"], fields["priority"]]:
        if candidate and candidate not in tags:
            tags.append(candidate)
    for st in style_tags[:4]:
        if st not in tags:
            tags.append(st)
    if fields["ndaRequired"] and "NDA" not in tags:
        tags.append("NDA")

    project_id = str(int(time.time() * 1000))
    ref_code = f"REQ-{project_id[-6:]}"
    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    resolved_client_name = client_name or ctx.get("client_name") or "Client"

    payload: Dict[str, Any] = {
        "id": project_id,
        "user_id": owner_id,
        "title": title,
        "client": resolved_client_name,
        "description": structured_desc,
        "images": images_list,
        "revenue": budget,
        "revenueCurrency": currency,
        "expense": "0",
        "orderDate": today_iso,
        "deadlineDate": deadline_date or "",
        "paymentStatus": "Unpaid",
        "status": "Pending Review",
        "tags": tags,
        "createdAt": datetime.now(timezone.utc).isoformat(),
    }

    try:
        sb.insert("projects", payload)
    except SupabaseError as err:
        # Handle slight schema variations gracefully (e.g., missing optional column or stringified images)
        err_msg = str(err)
        if "PGRST204" in err_msg:
            for opt_col in ("tags", "paymentStatus", "expense", "orderDate"):
                payload.pop(opt_col, None)
            sb.insert("projects", payload)
        else:
            payload["images"] = json.dumps(images_list)
            sb.insert("projects", payload)

    # Notify studio owner without blocking client confirmation on failure
    try:
        sb.insert(
            "notifications",
            {
                "user_id": owner_id,
                "type": "intake",
                "title": "New Project Request",
                "content": f'Client "{resolved_client_name}" submitted a new brief: {title} ({ref_code})',
                "link": f"/projects/{project_id}",
                "is_read": False,
            },
        )
    except Exception:
        pass

    redirect_url = (
        f"/projects/request?clientId={quote(client_id, safe='')}"
        f"&clientName={quote(resolved_client_name, safe='')}"
        f"&submitted=1"
        f"&ref={quote(ref_code, safe='')}"
        f"&title={quote(title, safe='')}"
        f"&deadline={quote(deadline_date, safe='')}"
        f"&budget={quote(budget, safe='')}"
        f"&currency={quote(currency, safe='')}"
    )
    return RedirectResponse(url=redirect_url, status_code=303)


@router.get("/projects/sample-brief")
async def sample_brief_page(request: Request):
    user = get_current_user(request)
    ctx = build_shell_context(user, active_nav="projects")
    return templates.TemplateResponse(request, "projects/sample_brief.html", {**ctx, "show_chrome": bool(user)})


@router.get("/projects/{project_id}/viewport")
async def project_viewport_page(request: Request, project_id: str):
    user = get_current_user(request)
    ctx = build_shell_context(user, active_nav="projects")
    rows = sb.select("projects", filters={"id": f"eq.{project_id}"}, limit=1)
    project = rows[0] if rows else None
    cad_url = ""
    if project:
        raw_path = project.get("cadFile") or project.get("cad_file") or ""
        if raw_path.startswith("http"):
            cad_url = raw_path
        elif raw_path:
            cad_url = sb.create_signed_url("cad-files", raw_path) or sb.create_signed_url("file-transfers", raw_path)
    return templates.TemplateResponse(
        request,
        "projects/viewport.html",
        {**ctx, "show_chrome": bool(user), "project": project, "cad_url": cad_url},
        status_code=200 if project else 404,
    )


# --- WhatsApp Banglish / Hinglish AI ---

@router.get("/ai/whatsapp")
async def whatsapp_ai_page(request: Request, user: dict = Depends(require_user_or_redirect)):
    ctx = build_shell_context(user, active_nav="inbox")
    return templates.TemplateResponse(request, "ai/whatsapp.html", ctx)


@router.post("/api/ai/whatsapp-banglish")
async def whatsapp_banglish_api(payload: dict = Body(...)):
    messages = payload.get("messages") or []
    tone = str(payload.get("tone") or "casual")
    target_lang = "hinglish" if payload.get("targetLang") == "hinglish" else "banglish"
    if not isinstance(messages, list) or not messages:
        return JSONResponse({"error": "No messages provided"}, status_code=400)

    if settings.GEMINI_API_KEY:
        try:
            prompt = (
                f"Translate these WhatsApp messages naturally into {target_lang} ({tone} tone), keeping CAD terms in English. "
                f"Return JSON array of objects with keys id, translatedText.\n{json.dumps(messages)}"
            )
            r = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={settings.GEMINI_API_KEY}",
                json={"contents": [{"parts": [{"text": prompt}]}]},
                timeout=20,
            )
            if r.ok:
                txt = (
                    ((r.json().get("candidates") or [{}])[0].get("content") or {})
                    .get("parts", [{}])[0]
                    .get("text", "")
                )
                m = re.search(r"\[.*\]", txt, re.S)
                if m:
                    parsed = json.loads(m.group(0))
                    return JSONResponse({"success": True, "translations": parsed})
        except Exception:
            pass

    translations = [
        {
            "id": m.get("id"),
            "translatedText": _fallback_translate(str(m.get("text") or "")),
            "banglishText": _fallback_translate(str(m.get("text") or "")),
            "hinglishText": _fallback_translate(str(m.get("text") or "")),
        }
        for m in messages
    ]
    return JSONResponse({"success": True, "translations": translations})


# --- Founder Admin Analytics & Support ---

@router.get("/api/admin/analytics")
async def admin_analytics_api(user: dict = Depends(require_user_or_redirect)):
    if not is_founder_user(user):
        return JSONResponse({"success": False, "error": "Founder access only"}, status_code=403)
    raw_users = sb.admin_list_users(page=1, per_page=500)
    users = []
    org_count = 0
    des_count = 0
    for u in raw_users:
        meta = u.get("user_metadata") or {}
        role = meta.get("role") or ("organization" if meta.get("organization_name") else "undetermined")
        if role == "organization":
            org_count += 1
        elif role == "designer":
            des_count += 1
        users.append(
            {
                "id": u.get("id"),
                "email": u.get("email") or "",
                "role": role,
                "organizationName": meta.get("organization_name") or meta.get("agency_name"),
                "fullName": meta.get("full_name") or meta.get("name") or str(u.get("email") or "").split("@")[0],
                "createdAt": u.get("created_at") or "",
                "emailConfirmed": bool(u.get("email_confirmed_at")),
            }
        )
    projects = sb.select("projects", order="createdAt.desc", limit=200)
    completed = sum(1 for p in projects if str(p.get("status") or "").lower() in {"completed", "delivered"})
    tickets = sb.select("support_tickets", order="created_at.desc", limit=200)
    return JSONResponse(
        {
            "success": True,
            "stats": {
                "totalUsers": len(raw_users),
                "organizationCount": org_count,
                "designerCount": des_count,
                "totalProjects": len(projects),
                "completedProjects": completed,
                "activeProjects": len(projects) - completed,
                "totalSupportTickets": len(tickets),
            },
            "recentUsers": users[:100],
            "recentProjects": projects[:20],
        }
    )


@router.get("/admin/analytics")
async def admin_analytics_page(request: Request, user: dict = Depends(require_user_or_redirect)):
    ctx = build_shell_context(user, active_nav="settings")
    if not is_founder_user(user):
        return templates.TemplateResponse(request, "admin/analytics.html", {**ctx, "authorized": False}, status_code=403)
    raw_users = sb.admin_list_users(page=1, per_page=500)
    projects = sb.select("projects", order="createdAt.desc", limit=100)
    tickets = sb.select("support_tickets", order="created_at.desc", limit=100)
    org_count = sum(1 for u in raw_users if (u.get("user_metadata") or {}).get("role") == "organization")
    des_count = sum(1 for u in raw_users if (u.get("user_metadata") or {}).get("role") == "designer")
    completed = sum(1 for p in projects if str(p.get("status") or "").lower() in {"completed", "delivered"})
    return templates.TemplateResponse(
        request,
        "admin/analytics.html",
        {
            **ctx,
            "authorized": True,
            "stats": {
                "totalUsers": len(raw_users),
                "organizationCount": org_count,
                "designerCount": des_count,
                "totalProjects": len(projects),
                "completedProjects": completed,
                "totalSupportTickets": len(tickets),
            },
            "users": raw_users[:50],
            "projects": projects[:20],
        },
    )


@router.get("/admin/support")
async def admin_support_page(request: Request, user: dict = Depends(require_user_or_redirect)):
    ctx = build_shell_context(user, active_nav="settings")
    if not is_founder_user(user):
        return RedirectResponse(url="/support", status_code=303)
    tickets = sb.select("support_tickets", order="created_at.desc")
    return templates.TemplateResponse(request, "support/list.html", {**ctx, "tickets": tickets, "error": None, "admin_mode": True})


@router.get("/admin/support/{ticket_id}")
async def admin_support_detail_page(request: Request, ticket_id: str, user: dict = Depends(require_user_or_redirect)):
    ctx = build_shell_context(user, active_nav="settings")
    if not is_founder_user(user):
        return RedirectResponse(url=f"/support/{ticket_id}", status_code=303)
    rows = sb.select("support_tickets", filters={"id": f"eq.{ticket_id}"}, limit=1)
    if not rows:
        return RedirectResponse(url="/admin/support", status_code=303)
    replies = sb.select("support_replies", filters={"ticket_id": f"eq.{ticket_id}"}, order="created_at.asc")
    return templates.TemplateResponse(
        request,
        "support/detail.html",
        {**ctx, "ticket": rows[0], "replies": replies, "is_admin_view": True},
    )


# --- Utility APIs & SEO ---

@router.post("/api/parse-receipt")
async def parse_receipt_api(payload: dict = Body(...), user: dict = Depends(require_user_or_redirect)):
    text = str(payload.get("text") or "")
    amount_m = re.search(r"(?:₹|Rs\.?|INR|\$)\s*([0-9,]+(?:\.[0-9]{1,2})?)", text, re.I)
    utr_m = re.search(r"\b([A-Z0-9]{10,22})\b", text)
    return JSONResponse(
        {
            "success": True,
            "amount": amount_m.group(1).replace(",", "") if amount_m else "",
            "reference": utr_m.group(1) if utr_m else "",
        }
    )


@router.get("/api/debug-db")
async def debug_db_api(user: dict = Depends(require_user_or_redirect)):
    db = sb.read_db(user["id"])
    return JSONResponse(
        {
            "ok": True,
            "projects": len(db.get("projects") or []),
            "clients": len(db.get("clients") or []),
            "designers": len(db.get("designers") or []),
        }
    )


@router.get("/robots.txt")
async def robots_txt(request: Request):
    origin = get_app_origin(request)
    body = f"User-agent: *\nAllow: /home\nAllow: /explore\nAllow: /pricing\nSitemap: {origin}/sitemap.xml\n"
    return PlainTextResponse(body)


@router.get("/sitemap.xml")
async def sitemap_xml(request: Request):
    origin = get_app_origin(request)
    urls = ["", "/home", "/explore", "/pricing", "/transfer", "/render"]
    items = "".join(f"<url><loc>{origin}{u}</loc></url>" for u in urls)
    xml = f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{items}</urlset>'
    return Response(content=xml, media_type="application/xml")
