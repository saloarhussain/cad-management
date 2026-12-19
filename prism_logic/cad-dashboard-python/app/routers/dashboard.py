import csv
import io
from datetime import datetime
from typing import Optional
from fastapi import APIRouter, Body, Depends, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from app.auth import get_current_user, require_user_or_redirect
from app.config import BASE_DIR
from app.services.currency import (
    convert_currency,
    get_currency_symbol,
    get_live_rates,
    parse_numeric_amount,
    resolve_currency_code,
)
from app.services.dashboard import (
    compute_dashboard_context,
    get_effective_expense,
    get_invoice_number,
    is_project_paid_out,
)
from app.services.homepage import load_homepage_config
from app.services.invoice import normalize_seller_org_settings
from app.supabase_client import SupabaseError, sb

router = APIRouter()
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


@router.get("/dashboard")
async def dashboard_redirect(request: Request):
    user = get_current_user(request)
    role = str(((user or {}).get("user_metadata") or {}).get("role") or "").lower()
    if user and role == "designer":
        return RedirectResponse(url="/designer", status_code=302)
    return RedirectResponse(url="/", status_code=302)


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
):
    user = get_current_user(request)
    if not user:
        return templates.TemplateResponse(
            request,
            "home.html",
            {"user": None, "is_authenticated": False, "hp": load_homepage_config()},
        )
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
    currency: str = "₹",
    user: dict = Depends(require_user_or_redirect),
):
    db = sb.read_db(user["id"])
    target_code = resolve_currency_code(currency, "INR")
    target_sym = get_currency_symbol(target_code)
    rates = get_live_rates()
    ctx = compute_dashboard_context(
        db,
        filter_mode=filter_mode if filter_mode in {"day", "month", "year", "custom"} else "month",
        selected_date_str=selected_date,
        start_date_str=start_date,
        end_date_str=end_date,
        display_currency=target_sym,
    )
    rows = ctx["metric_lists"].get("Total Revenue") or []
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "InvoiceNo",
            "Title",
            "Client",
            "Designer",
            "Status",
            f"Revenue ({target_code})",
            f"Expense ({target_code})",
            "PaymentStatus",
            "PayoutStatus",
            "CreatedAt",
            "Deadline",
        ]
    )
    for p in rows:
        rev_conv = convert_currency(
            parse_numeric_amount(p.get("revenue")),
            p.get("revenueCurrency"),
            target_code,
            rates,
            "USD",
        )
        exp_conv = convert_currency(
            get_effective_expense(p),
            p.get("expenseCurrency"),
            target_code,
            rates,
            "INR",
        )
        writer.writerow([
            get_invoice_number(p),
            p.get("title") or "",
            p.get("client") or "",
            p.get("designer") or "Unassigned",
            p.get("status") or "",
            f"{target_sym}{rev_conv}",
            f"{target_sym}{exp_conv}",
            p.get("paymentStatus") or "Unpaid",
            "Paid" if is_project_paid_out(p) else (p.get("payoutStatus") or "Pending"),
            p.get("createdAt") or "N/A",
            p.get("deadlineDate") or "N/A",
        ])

    buf.seek(0)
    filename = f"CADONCE_Export_{filter_mode}_{target_code}_{datetime.now().strftime('%Y-%m-%d')}.csv"
    csv_bytes = buf.getvalue().encode("utf-8-sig")
    return StreamingResponse(
        iter([csv_bytes]),
        media_type="text/csv; charset=utf-8",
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


@router.get("/{module_path:path}")
async def not_found_fallback(
    request: Request,
    module_path: str,
    user: dict = Depends(require_user_or_redirect),
):
    clean = module_path.strip("/")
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
            "active_nav": "",
            "plan_name": sub.get("plan") or "Free",
            "points": org.get("pointsBalance") or 0,
            "notifications": notifications,
            "unread_count": unread_count,
            "module_title": "Page Not Found",
            "module_icon": "help",
            "module_desc": f"Route /{clean} was not found.",
        },
        status_code=404,
    )
