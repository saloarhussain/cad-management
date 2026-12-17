import csv
import io
from datetime import datetime
from typing import Optional
from fastapi import APIRouter, Body, Depends, Form, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from app.auth import require_user_or_redirect
from app.config import BASE_DIR
from app.services.currency import get_currency_symbol
from app.services.dashboard import (
    compute_dashboard_context,
    get_effective_expense,
    get_invoice_number,
    is_project_paid_out,
)
from app.services.invoice import normalize_seller_org_settings
from app.supabase_client import SupabaseError, sb

router = APIRouter()
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


@router.get("/")
async def dashboard_page(
    request: Request,
    filter_mode: str = "month",
    selected_date: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    currency: str = "₹",
    earnings_view: str = "MONTHLY",
    earnings_year: Optional[int] = None,
    user: dict = Depends(require_user_or_redirect),
):
    db = sb.read_db(user["id"])
    org = normalize_seller_org_settings(db.get("settings"))
    notifications = db.get("notifications") or []
    unread_count = sum(1 for n in notifications if not n.get("is_read"))
    ctx = compute_dashboard_context(
        db,
        filter_mode=filter_mode if filter_mode in {"day", "month", "year", "custom"} else "month",
        selected_date_str=selected_date,
        start_date_str=start_date,
        end_date_str=end_date,
        display_currency=currency,
        earnings_view=earnings_view if earnings_view in {"MONTHLY", "YEARLY"} else "MONTHLY",
        earnings_year=earnings_year,
    )
    sub = (db.get("settings") or {}).get("subscription") or {}
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "user": user,
            "org": org,
            "active_nav": "home",
            "plan_name": sub.get("plan") or "Free",
            "points": org.get("pointsBalance") or 0,
            "notifications": notifications,
            "unread_count": unread_count,
            **ctx,
        },
    )


@router.post("/api/notifications/mark-read")
async def mark_notification_read(
    payload: dict = Body(...),
    user: dict = Depends(require_user_or_redirect),
):
    nid = str(payload.get("id") or "")
    if not nid:
        return JSONResponse({"success": False}, status_code=400)
    sb.update("notifications", {"is_read": True}, filters={"id": f"eq.{nid}", "user_id": f"eq.{user['id']}"})
    return JSONResponse({"success": True})


@router.post("/api/notifications/mark-all-read")
async def mark_all_notifications_read(user: dict = Depends(require_user_or_redirect)):
    sb.update("notifications", {"is_read": True}, filters={"user_id": f"eq.{user['id']}", "is_read": "eq.false"})
    return JSONResponse({"success": True})


@router.get("/api/dashboard/export")
async def export_dashboard_csv(
    filter_mode: str = "month",
    selected_date: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    user: dict = Depends(require_user_or_redirect),
):
    db = sb.read_db(user["id"])
    ctx = compute_dashboard_context(
        db,
        filter_mode=filter_mode,
        selected_date_str=selected_date,
        start_date_str=start_date,
        end_date_str=end_date,
    )
    rows = ctx["metric_lists"].get("Total Revenue") or []
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["InvoiceNo", "Title", "Client", "Designer", "Status", "Revenue", "Expense", "PaymentStatus", "PayoutStatus", "CreatedAt", "Deadline"]
    )
    for p in rows:
        writer.writerow([
            get_invoice_number(p),
            p.get("title") or "",
            p.get("client") or "",
            p.get("designer") or "Unassigned",
            p.get("status") or "",
            f"{get_currency_symbol(p.get('revenueCurrency') or 'USD')}{p.get('revenue') or 0}",
            f"{get_currency_symbol(p.get('expenseCurrency') or 'INR')}{get_effective_expense(p)}",
            p.get("paymentStatus") or "Unpaid",
            "Paid" if is_project_paid_out(p) else (p.get("payoutStatus") or "Pending"),
            p.get("createdAt") or "N/A",
            p.get("deadlineDate") or "N/A",
        ])

    buf.seek(0)
    filename = f"CADONCE_Export_{filter_mode}_{datetime.now().strftime('%Y-%m-%d')}.csv"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/api/projects/{project_id}/cancel-invoice")
async def cancel_invoice(
    project_id: str,
    reason: str = Form("Cancelled by client request"),
    user: dict = Depends(require_user_or_redirect),
):
    try:
        rows = sb.select("projects", filters={"id": f"eq.{project_id}", "user_id": f"eq.{user['id']}"}, limit=1)
        if not rows:
            return JSONResponse({"success": False, "error": "Project not found."}, status_code=404)
        proj = rows[0]
        tags = list(proj.get("tags") or [])
        if "STATUS:CANCELLED" not in tags:
            tags.append("STATUS:CANCELLED")
        updated = sb.update(
            "projects",
            {
                "status": "Cancelled",
                "cancelled_at": datetime.utcnow().isoformat() + "Z",
                "cancellation_reason": reason.strip() or "Cancelled by client request",
                "tags": tags,
                "updatedAt": datetime.utcnow().isoformat() + "Z",
            },
            filters={"id": f"eq.{project_id}", "user_id": f"eq.{user['id']}"},
        )
        if not updated:
            return JSONResponse({"success": False, "error": "Update failed."}, status_code=400)
        return JSONResponse({"success": True})
    except SupabaseError as exc:
        return JSONResponse({"success": False, "error": str(exc)}, status_code=500)


# Phase 2 module placeholders so all sidebar links render cleanly
_PHASE2_MODULES = {
    "explore": ("Explore", "explore", "Marketplace & Curated Design Tools"),
    "inbox": ("Inbox", "mail", "Gmail Sync & Client Messaging"),
    "transfer": ("Transfers", "cloud_upload", "Encrypted Asset Transfers"),
    "render": ("Render", "photo_camera", "Cloud CAD Render Studio"),
    "portfolio": ("Portfolio", "folder_special", "Public Portfolio & Product Gallery"),
    "pricing": ("Pricing", "workspace_premium", "Subscription & Organization Plan"),
}


@router.get("/{module_path:path}")
async def phase2_module_placeholder(
    request: Request,
    module_path: str,
    user: dict = Depends(require_user_or_redirect),
):
    clean = module_path.strip("/")
    if clean not in _PHASE2_MODULES:
        return templates.TemplateResponse(
            request,
            "module_placeholder.html",
            {
                "user": user,
                "org": {},
                "active_nav": "",
                "plan_name": "Free",
                "points": 0,
                "notifications": [],
                "unread_count": 0,
                "module_title": "Page Not Found",
                "module_icon": "help",
                "module_desc": f"Route /{clean} is not yet migrated in the Python edition.",
            },
            status_code=404,
        )
    title, icon, desc = _PHASE2_MODULES[clean]
    db = sb.read_db(user["id"])
    org = normalize_seller_org_settings(db.get("settings"))
    notifications = db.get("notifications") or []
    unread_count = sum(1 for n in notifications if not n.get("is_read"))
    sub = (db.get("settings") or {}).get("subscription") or {}
    return templates.TemplateResponse(
        request,
        "module_placeholder.html",
        {
            "user": user,
            "org": org,
            "active_nav": clean.split("/")[0],
            "plan_name": sub.get("plan") or "Free",
            "points": org.get("pointsBalance") or 0,
            "notifications": notifications,
            "unread_count": unread_count,
            "module_title": title,
            "module_icon": icon,
            "module_desc": desc,
        },
    )
