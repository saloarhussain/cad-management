import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import requests
from fastapi import APIRouter, Body, Depends, Form, Request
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


@router.get("/projects/request")
async def project_request_page(
    request: Request,
    clientId: str = "",
    clientName: str = "",
    submitted: str = "",
):
    return templates.TemplateResponse(
        request,
        "projects/request.html",
        {
            "show_chrome": False,
            "client_id": clientId,
            "client_name": clientName,
            "submitted": submitted == "1",
            "error": None,
        },
    )


@router.post("/projects/request")
async def project_request_submit(
    request: Request,
    clientId: str = Form(...),
    clientName: str = Form(...),
    title: str = Form(...),
    description: str = Form(""),
    budget: str = Form("0"),
    currency: str = Form("USD"),
    deadlineDate: str = Form(""),
):
    client_rows = sb.select("clients", filters={"id": f"eq.{clientId}"}, limit=1)
    owner_id = client_rows[0].get("user_id") if client_rows else None
    if not owner_id:
        return templates.TemplateResponse(
            request,
            "projects/request.html",
            {"show_chrome": False, "client_id": clientId, "client_name": clientName, "submitted": False, "error": "Invalid client link."},
            status_code=400,
        )
    sb.insert(
        "projects",
        {
            "id": str(uuid.uuid4()),
            "user_id": owner_id,
            "title": title.strip(),
            "client": clientName.strip(),
            "notes": description.strip(),
            "revenue": str(budget or "0"),
            "revenueCurrency": currency,
            "deadlineDate": deadlineDate or None,
            "status": "Pending",
            "createdAt": datetime.now(timezone.utc).isoformat(),
        },
    )
    return RedirectResponse(
        url=f"/projects/request?clientId={clientId}&clientName={clientName}&submitted=1",
        status_code=303,
    )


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
