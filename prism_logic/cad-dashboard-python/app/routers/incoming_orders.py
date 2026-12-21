import json
import os
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.auth import require_user_or_redirect
from app.config import BASE_DIR
from app.services.context import build_shell_context
from app.services.currency import GLOBAL_CURRENCIES
from app.services.incoming_orders import (
    create_incoming_order_draft,
    get_incoming_order,
    load_incoming_orders,
    mark_order_notification_read,
    parse_order_text,
    sync_incoming_orders_from_gmail,
    update_incoming_order,
)
from app.services.invoice_series import (
    get_next_gst_invoice_number,
    normalize_project_source,
    sync_payment_tags,
    sync_source_tags,
)
from app.supabase_client import SupabaseError, sb

router = APIRouter()
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def _currency_symbol(code: str) -> str:
    return {"USD": "$", "EUR": "€", "GBP": "£", "INR": "₹"}.get((code or "USD").upper(), f"{code} ")


def _ensure_client_exists(user_id: str, client_name: str, platform: str) -> Optional[str]:
    """Create a client record automatically on order acceptance if not already saved."""
    clean_name = re.sub(r"\s+", " ", (client_name or "").strip())
    if not clean_name or clean_name.lower() in ("client", "unknown", "buyer"):
        return None
    target_l = clean_name.lower()
    try:
        existing_clients = sb.select("clients", filters={"user_id": f"eq.{user_id}"})
        for c in existing_clients:
            c_name = re.sub(r"\s+", " ", str(c.get("name") or "").strip()).lower()
            c_comp = re.sub(r"\s+", " ", str(c.get("companyName") or "").strip()).lower()
            if c_name == target_l or (c_comp and c_comp == target_l):
                return str(c.get("id") or "")
        new_cid = str(int(time.time() * 1000))
        norm_plat = platform if platform in ("Fiverr", "Upwork", "Other") else "Direct Referral"
        sb.insert(
            "clients",
            {
                "id": new_cid,
                "name": clean_name,
                "companyName": "",
                "website": "",
                "email": "",
                "mobile": "",
                "platform": norm_plat,
                "country": "",
                "taxId": "",
                "address": "",
                "city": "",
                "state": "",
                "pincode": "",
                "createdAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "user_id": user_id,
            },
        )
        return new_cid
    except Exception:
        return None


def _enrich_incoming(order: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(order)
    out["curr_symbol"] = _currency_symbol(out.get("revenueCurrency") or "USD")
    out["created_short"] = str(out.get("created_at") or "")[:10]
    return out


@router.get("/orders/incoming")
async def incoming_orders_page(
    request: Request,
    tab: str = "pending",
    notice: Optional[str] = None,
    error: Optional[str] = None,
    user: dict = Depends(require_user_or_redirect),
):
    ctx = build_shell_context(user, active_nav="projects")
    db = ctx["db"]
    settings_row = db.get("settings") or {}
    gmail_connected = bool(settings_row.get("gmailAccessToken"))

    all_orders = [_enrich_incoming(o) for o in load_incoming_orders(user["id"])]
    counts = {
        "pending": sum(1 for o in all_orders if o.get("status") == "pending"),
        "accepted": sum(1 for o in all_orders if o.get("status") == "accepted"),
        "declined": sum(1 for o in all_orders if o.get("status") == "declined"),
    }
    active_tab = tab if tab in ("pending", "accepted", "declined") else "pending"
    filtered = [o for o in all_orders if o.get("status") == active_tab]

    return templates.TemplateResponse(
        request,
        "orders/incoming_list.html",
        {
            **ctx,
            "orders": filtered,
            "counts": counts,
            "active_tab": active_tab,
            "gmail_connected": gmail_connected,
            "notice": notice,
            "error": error,
        },
    )


@router.post("/orders/incoming/sync")
async def incoming_orders_sync(
    request: Request,
    user: dict = Depends(require_user_or_redirect),
):
    result = sync_incoming_orders_from_gmail(user["id"])
    accept = (request.headers.get("accept") or "").lower()
    if "application/json" in accept and "text/html" not in accept:
        return JSONResponse(result, status_code=200 if result.get("ok") else 400)
    param = "notice" if result.get("ok") else "error"
    return RedirectResponse(
        url=f"/orders/incoming?{urlencode({param: result.get('message') or 'Sync completed.'})}",
        status_code=303,
    )


@router.post("/orders/incoming/create-manual")
async def incoming_orders_create_manual(
    platform: str = Form("Fiverr"),
    subject: str = Form(""),
    raw_text: str = Form(""),
    user: dict = Depends(require_user_or_redirect),
):
    text = (raw_text or "").strip()
    subj = (subject or "").strip()
    if not text and not subj:
        return RedirectResponse(
            url=f"/orders/incoming?{urlencode({'error': 'Please paste order email text or enter a subject.'})}",
            status_code=303,
        )
    parsed = parse_order_text(subj or f"New {platform} Order", text, default_platform=platform)
    order, is_new = create_incoming_order_draft(
        user["id"],
        parsed,
        email_subject=subj or parsed.get("title") or "",
        raw_snippet=text[:4000],
        origin="manual",
    )
    if not order:
        return RedirectResponse(
            url=f"/orders/incoming?{urlencode({'error': 'Could not create incoming order draft.'})}",
            status_code=303,
        )
    if not is_new:
        return RedirectResponse(
            url=f"/orders/incoming/{order['id']}?{urlencode({'notice': 'This order reference already exists in Incoming Orders.'})}",
            status_code=303,
        )
    return RedirectResponse(
        url=f"/orders/incoming/{order['id']}?{urlencode({'notice': 'Notification sent! Review, modify, and accept when ready.'})}",
        status_code=303,
    )


@router.get("/orders/incoming/{incoming_id}")
async def incoming_order_detail(
    request: Request,
    incoming_id: str,
    notice: Optional[str] = None,
    error: Optional[str] = None,
    user: dict = Depends(require_user_or_redirect),
):
    ctx = build_shell_context(user, active_nav="projects")
    db = ctx["db"]
    order = get_incoming_order(user["id"], incoming_id)
    if not order:
        return RedirectResponse(
            url=f"/orders/incoming?{urlencode({'error': 'Incoming order not found.'})}",
            status_code=303,
        )

    return templates.TemplateResponse(
        request,
        "orders/incoming_detail.html",
        {
            **ctx,
            "order": _enrich_incoming(order),
            "clients": db.get("clients") or [],
            "designers": db.get("designers") or [],
            "currencies": GLOBAL_CURRENCIES,
            "notice": notice,
            "error": error,
        },
    )


@router.post("/orders/incoming/{incoming_id}/save")
async def incoming_order_save(
    incoming_id: str,
    title: str = Form(""),
    client: str = Form(""),
    designer: str = Form(""),
    platform: str = Form("Fiverr"),
    source_ref: str = Form(""),
    revenue: str = Form("0"),
    revenueCurrency: str = Form("USD"),
    expense: str = Form("0"),
    expenseCurrency: str = Form("INR"),
    paymentStatus: str = Form("Unpaid"),
    paidAmount: str = Form("0"),
    orderDate: str = Form(""),
    deadlineDate: str = Form(""),
    order_url: str = Form(""),
    brief: str = Form(""),
    images_urls: str = Form(""),
    user: dict = Depends(require_user_or_redirect),
):
    existing = get_incoming_order(user["id"], incoming_id)
    if not existing:
        return RedirectResponse(
            url=f"/orders/incoming?{urlencode({'error': 'Incoming order not found.'})}",
            status_code=303,
        )
    updates = {
        "title": title.strip() or existing.get("title") or "Untitled Order",
        "client": client.strip(),
        "designer": designer.strip(),
        "platform": normalize_project_source(platform),
        "source_ref": source_ref.strip(),
        "revenue": revenue.strip() or "0",
        "revenueCurrency": revenueCurrency.strip().upper() or "USD",
        "expense": expense.strip() or "0",
        "expenseCurrency": expenseCurrency.strip().upper() or "INR",
        "paymentStatus": paymentStatus.strip() or "Unpaid",
        "paidAmount": paidAmount.strip() or "0",
        "orderDate": orderDate.strip() or existing.get("orderDate") or datetime.now().strftime("%Y-%m-%d"),
        "deadlineDate": deadlineDate.strip(),
        "order_url": order_url.strip(),
        "brief": brief.strip(),
        "images_urls": images_urls.strip(),
    }
    update_incoming_order(user["id"], incoming_id, updates)
    return RedirectResponse(
        url=f"/orders/incoming/{incoming_id}?{urlencode({'notice': 'Changes saved to incoming order draft.'})}",
        status_code=303,
    )


@router.post("/orders/incoming/{incoming_id}/accept")
async def incoming_order_accept(
    incoming_id: str,
    title: str = Form(""),
    client: str = Form(""),
    designer: str = Form(""),
    platform: str = Form("Fiverr"),
    source_ref: str = Form(""),
    revenue: str = Form("0"),
    revenueCurrency: str = Form("USD"),
    expense: str = Form("0"),
    expenseCurrency: str = Form("INR"),
    paymentStatus: str = Form("Unpaid"),
    paidAmount: str = Form("0"),
    orderDate: str = Form(""),
    deadlineDate: str = Form(""),
    order_url: str = Form(""),
    brief: str = Form(""),
    images_urls: str = Form(""),
    user: dict = Depends(require_user_or_redirect),
):
    existing = get_incoming_order(user["id"], incoming_id)
    if not existing:
        return RedirectResponse(
            url=f"/orders/incoming?{urlencode({'error': 'Incoming order not found.'})}",
            status_code=303,
        )
    if existing.get("status") == "accepted" and existing.get("created_project_id"):
        return RedirectResponse(url=f"/projects/{existing['created_project_id']}", status_code=303)

    norm_source = normalize_project_source(platform)
    final_title = title.strip() or existing.get("title") or f"{norm_source} Order"
    final_client = client.strip() or existing.get("client") or "Client"
    final_ref = source_ref.strip()
    final_order_date = orderDate.strip() or existing.get("orderDate") or datetime.now().strftime("%Y-%m-%d")
    final_brief = brief.strip()
    if order_url.strip() and order_url.strip() not in final_brief:
        final_brief = (f"{final_brief}\n\nOrder Link: {order_url.strip()}").strip()

    all_tags = sync_source_tags([], norm_source, final_ref)
    all_tags = sync_payment_tags(all_tags, norm_source, "")

    images_list: List[Dict[str, str]] = []
    for u in re.split(r"[\n,]+", images_urls or ""):
        if u.strip():
            images_list.append({"url": u.strip(), "type": "image"})

    try:
        order_id = get_next_gst_invoice_number(user["id"], final_order_date)
        new_id = str(int(time.time() * 1000))
        payload: Dict[str, Any] = {
            "id": new_id,
            "title": final_title,
            "orderId": order_id,
            "client": final_client,
            "designer": designer.strip(),
            "revenue": revenue.strip() or "0",
            "revenueCurrency": revenueCurrency.strip().upper() or "USD",
            "expense": expense.strip() or "0",
            "expenseCurrency": expenseCurrency.strip().upper() or "INR",
            "orderDate": final_order_date,
            "deadlineDate": deadlineDate.strip(),
            "description": final_brief,
            "images": json.dumps(images_list) if images_list else "[]",
            "status": "In Progress",
            "paymentStatus": paymentStatus.strip() or "Unpaid",
            "paidAmount": paidAmount.strip() or "0",
            "payoutStatus": "PENDING",
            "useEscrow": False,
            "source": norm_source,
            "source_ref": final_ref or None,
            "tags": all_tags,
            "createdAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "user_id": user["id"],
        }
        try:
            sb.insert("projects", payload)
        except SupabaseError as err:
            if "PGRST204" in str(err):
                payload.pop("source", None)
                payload.pop("source_ref", None)
                sb.insert("projects", payload)
            else:
                raise

        _ensure_client_exists(user["id"], final_client, norm_source)

        updated = update_incoming_order(
            user["id"],
            incoming_id,
            {
                "status": "accepted",
                "title": final_title,
                "client": final_client,
                "designer": designer.strip(),
                "platform": norm_source,
                "source_ref": final_ref,
                "revenue": revenue.strip() or "0",
                "revenueCurrency": revenueCurrency.strip().upper() or "USD",
                "expense": expense.strip() or "0",
                "expenseCurrency": expenseCurrency.strip().upper() or "INR",
                "paymentStatus": paymentStatus.strip() or "Unpaid",
                "paidAmount": paidAmount.strip() or "0",
                "orderDate": final_order_date,
                "deadlineDate": deadlineDate.strip(),
                "order_url": order_url.strip(),
                "brief": brief.strip(),
                "images_urls": images_urls.strip(),
                "created_project_id": new_id,
                "accepted_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        mark_order_notification_read(user["id"], updated or existing)
        return RedirectResponse(url=f"/projects/{new_id}", status_code=303)
    except Exception as exc:
        return RedirectResponse(
            url=f"/orders/incoming/{incoming_id}?{urlencode({'error': f'Failed to create project: {exc}'})}",
            status_code=303,
        )


@router.post("/orders/incoming/{incoming_id}/decline")
async def incoming_order_decline(
    incoming_id: str,
    user: dict = Depends(require_user_or_redirect),
):
    existing = get_incoming_order(user["id"], incoming_id)
    if not existing:
        return RedirectResponse(
            url=f"/orders/incoming?{urlencode({'error': 'Incoming order not found.'})}",
            status_code=303,
        )
    updated = update_incoming_order(
        user["id"],
        incoming_id,
        {"status": "declined", "declined_at": datetime.now(timezone.utc).isoformat()},
    )
    mark_order_notification_read(user["id"], updated or existing)
    return RedirectResponse(
        url=f"/orders/incoming?tab=declined&{urlencode({'notice': 'Order declined and removed from pending queue.'})}",
        status_code=303,
    )


@router.api_route("/api/cron/sync-marketplace-orders", methods=["GET", "POST"])
async def cron_sync_marketplace_orders(request: Request):
    """Scheduled endpoint to scan Gmail-connected accounts for new Fiverr/Upwork orders."""
    cron_secret = os.getenv("CRON_SECRET", "").strip()
    if cron_secret:
        auth_hdr = request.headers.get("authorization", "")
        if auth_hdr != f"Bearer {cron_secret}" and request.query_params.get("secret") != cron_secret:
            return JSONResponse({"ok": False, "error": "Unauthorized"}, status_code=401)

    try:
        rows = sb.select("settings")
    except Exception as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=500)

    results = []
    total_new = 0
    for row in rows:
        uid = row.get("user_id")
        if uid and row.get("gmailAccessToken"):
            res = sync_incoming_orders_from_gmail(str(uid))
            total_new += int(res.get("new_count") or 0)
            results.append({"user_id": uid, "new_count": res.get("new_count", 0), "ok": res.get("ok", False)})

    return JSONResponse({"ok": True, "accounts_checked": len(results), "total_new": total_new, "results": results})
