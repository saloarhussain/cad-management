import time
from typing import Any, Dict, List, Optional
from urllib.parse import quote
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from app.auth import require_user_or_redirect
from app.config import BASE_DIR
from app.services.currency import GLOBAL_CURRENCIES
from app.services.invoice import _parse_payment_methods, normalize_seller_org_settings
from app.services.tax import COUNTRY_OPTIONS, get_tax_id_label
from app.supabase_client import SupabaseError, sb

router = APIRouter()
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

GATEWAY_TYPES = [
    ("Bank Account", "account_balance", "Recommended"),
    ("UPI (India)", "bolt", "Recommended"),
    ("Binance", "currency_bitcoin", "0% Fee"),
    ("Payoneer", "language", "Recommended"),
    ("PayPal", "payments", "+6% Fee"),
    ("Airtm", "cloud", "Global"),
    ("Wise", "public", "Global"),
    ("Razorpay", "account_balance_wallet", "India"),
    ("Stripe", "credit_card", "Global"),
]


def _get_user_settings_row(user_id: str) -> Dict[str, Any]:
    rows = sb.select("settings", filters={"user_id": f"eq.{user_id}"}, limit=1)
    return rows[0] if rows else {}


def _save_settings_row(user_id: str, settings_row: Dict[str, Any], payload: Dict[str, Any]) -> None:
    if settings_row.get("id") is not None:
        updated = sb.update(
            "settings",
            payload,
            filters={"id": f"eq.{settings_row['id']}"},
        )
        if not updated:
            raise SupabaseError("Failed to update settings row.")
    else:
        max_rows = sb.select("settings", order="id.desc", limit=1)
        next_id = (int(max_rows[0]["id"]) + 1) if max_rows and str(max_rows[0].get("id")).isdigit() else int(time.time())
        sb.insert("settings", {"id": next_id, **payload})


@router.get("/settings")
async def settings_page(
    request: Request,
    tab: str = "user",
    saved: Optional[str] = None,
    error: Optional[str] = None,
    user: dict = Depends(require_user_or_redirect),
):
    db = sb.read_db(user["id"])
    settings_row = db.get("settings") or {}
    org = normalize_seller_org_settings(settings_row)
    sub = settings_row.get("subscription") or {}
    notifications = db.get("notifications") or []
    unread_count = sum(1 for n in notifications if not n.get("is_read"))

    all_methods = _parse_payment_methods(settings_row)
    sys_cfg = next((m for m in all_methods if m.get("id") == "system_config"), {})
    gateways = [m for m in all_methods if m.get("id") != "system_config"]

    org_country = org.get("orgCountry") or "India"
    tax_label = get_tax_id_label(org_country)
    valid_tabs = {"user", "email", "alerts", "payment", "wallet"}

    return templates.TemplateResponse(
        request,
        "settings.html",
        {
            "user": user,
            "org": org,
            "settings_row": settings_row,
            "sys_cfg": sys_cfg,
            "gateways": gateways,
            "gateway_types": GATEWAY_TYPES,
            "countries": COUNTRY_OPTIONS,
            "currencies": GLOBAL_CURRENCIES,
            "tax_label": tax_label,
            "active_tab": tab if tab in valid_tabs else "user",
            "active_nav": "settings",
            "plan_name": sub.get("plan") or "Free",
            "points": settings_row.get("points_balance") or org.get("pointsBalance") or 0,
            "notifications": notifications,
            "unread_count": unread_count,
            "saved": bool(saved),
            "error": error,
        },
    )


@router.post("/settings")
async def save_settings(
    request: Request,
    user: dict = Depends(require_user_or_redirect),
):
    form = await request.form()
    active_tab = str(form.get("active_tab") or "user")

    settings_row = _get_user_settings_row(user["id"])
    all_methods = _parse_payment_methods(settings_row)
    old_sys = next((m for m in all_methods if m.get("id") == "system_config"), {})
    existing_gateways = [m for m in all_methods if m.get("id") != "system_config"]

    # Update payment gateway cards if submitted
    submitted_ids = form.getlist("method_id")
    updated_gateways: List[Dict[str, Any]] = []
    if submitted_ids:
        existing_by_id = {str(m.get("id")): m for m in existing_gateways}
        for mid in submitted_ids:
            base = dict(existing_by_id.get(str(mid), {"id": mid}))
            mtype = str(form.get(f"method_type_{mid}") or base.get("type") or "Bank Account")
            base["id"] = mid
            base["type"] = mtype
            base["label"] = str(form.get(f"method_label_{mid}") or "").strip()

            if "bank" in mtype.lower():
                base["holder"] = str(form.get(f"method_holder_{mid}") or "").strip()
                base["value"] = str(form.get(f"method_value_{mid}") or "").strip()
                base["routing"] = str(form.get(f"method_routing_{mid}") or "").strip()
                base["bankName"] = str(form.get(f"method_bankName_{mid}") or "").strip()
            elif mtype == "Razorpay":
                base["key_id"] = str(form.get(f"method_key_id_{mid}") or "").strip()
                base["key_secret"] = str(form.get(f"method_key_secret_{mid}") or "").strip()
                base["value"] = base["key_id"]
            elif mtype == "Stripe":
                base["publishable_key"] = str(form.get(f"method_key_id_{mid}") or "").strip()
                base["secret_key"] = str(form.get(f"method_key_secret_{mid}") or "").strip()
                base["value"] = base["publishable_key"]
            elif mtype == "PayPal":
                base["email"] = str(form.get(f"method_email_{mid}") or "").strip()
                base["client_id"] = str(form.get(f"method_client_id_{mid}") or "").strip()
                base["client_secret"] = str(form.get(f"method_client_secret_{mid}") or "").strip()
                base["value"] = base["email"]
            else:
                base["value"] = str(form.get(f"method_value_{mid}") or "").strip()
            updated_gateways.append(base)
    else:
        updated_gateways = existing_gateways

    def val(key: str, default: Any = "") -> str:
        if key in form:
            return str(form.get(key) or "").strip()
        return str(old_sys.get(key) or settings_row.get(key) or default)

    org_name = val("organizationName")
    owner_name = val("ownerName")
    username = val("username")
    whatsapp = val("whatsapp")
    avatar_url = val("avatarUrl")
    gmail_user = val("gmailUser")
    gmail_pass = val("gmailAppPassword")
    sender_name = val("senderName")
    points_val = old_sys.get("pointsBalance") or settings_row.get("points_balance") or 0

    new_sys_cfg = {
        **old_sys,
        "id": "system_config",
        "type": "INTERNAL_CONFIG",
        "organization_name": org_name,
        "organizationName": org_name,
        "owner_name": owner_name,
        "ownerName": owner_name,
        "username": username,
        "whatsapp": whatsapp,
        "avatar_url": avatar_url,
        "invoiceLogoUrl": val("invoiceLogoUrl"),
        "country": val("orgCountry", "India"),
        "orgCountry": val("orgCountry", "India"),
        "orgTaxId": val("orgTaxId"),
        "orgAddress": val("orgAddress"),
        "orgCity": val("orgCity"),
        "orgPincode": val("orgPincode"),
        "orgState": val("orgState"),
        "registeredEmail": val("registeredEmail") or gmail_user,
        "smtpHost": val("smtpHost", "smtp.gmail.com"),
        "smtpPort": val("smtpPort", "465"),
        "smtpSecure": ("smtpSecure" in form) if "smtpHost" in form else bool(old_sys.get("smtpSecure", True)),
        "freelanceEmail": val("freelanceEmail"),
        "freelanceAppPassword": val("freelanceAppPassword"),
        "binanceApiKey": val("binanceApiKey"),
        "binanceApiSecret": val("binanceApiSecret"),
        "twilioPhoneTo": val("twilioPhoneTo"),
        "preferredCurrency": val("preferredCurrency", "USD"),
        "pointsBalance": points_val,
    }

    settings_payload = {
        "user_id": user["id"],
        "gmailUser": gmail_user,
        "gmailAppPassword": gmail_pass,
        "senderName": sender_name,
        "organization_name": org_name,
        "owner_name": owner_name,
        "username": username,
        "whatsapp": whatsapp,
        "avatar_url": avatar_url,
        "points_balance": int(points_val or 0),
        "payment_methods": updated_gateways + [new_sys_cfg],
    }

    try:
        _save_settings_row(user["id"], settings_row, settings_payload)
        return RedirectResponse(url=f"/settings?tab={quote(active_tab)}&saved=1", status_code=303)
    except SupabaseError as exc:
        return RedirectResponse(url=f"/settings?tab={quote(active_tab)}&error={quote(str(exc))}", status_code=303)


@router.post("/settings/payment-methods/add")
async def add_payment_method(
    method_type: str = Form("Bank Account"),
    user: dict = Depends(require_user_or_redirect),
):
    settings_row = _get_user_settings_row(user["id"])
    all_methods = _parse_payment_methods(settings_row)
    sys_cfg = next((m for m in all_methods if m.get("id") == "system_config"), {"id": "system_config", "type": "INTERNAL_CONFIG"})
    gateways = [m for m in all_methods if m.get("id") != "system_config"]

    new_method = {
        "id": f"pm_{int(time.time() * 1000)}",
        "type": method_type,
        "label": "",
        "value": "",
    }
    gateways.append(new_method)

    try:
        _save_settings_row(
            user["id"],
            settings_row,
            {"user_id": user["id"], "payment_methods": gateways + [sys_cfg]},
        )
        return RedirectResponse(url="/settings?tab=payment", status_code=303)
    except SupabaseError as exc:
        return RedirectResponse(url=f"/settings?tab=payment&error={quote(str(exc))}", status_code=303)


@router.post("/settings/payment-methods/{method_id}/delete")
async def delete_payment_method(
    method_id: str,
    user: dict = Depends(require_user_or_redirect),
):
    settings_row = _get_user_settings_row(user["id"])
    all_methods = _parse_payment_methods(settings_row)
    sys_cfg = next((m for m in all_methods if m.get("id") == "system_config"), None)
    gateways = [m for m in all_methods if m.get("id") != "system_config" and str(m.get("id")) != method_id]
    new_list = gateways + ([sys_cfg] if sys_cfg else [])

    try:
        _save_settings_row(
            user["id"],
            settings_row,
            {"user_id": user["id"], "payment_methods": new_list},
        )
        return RedirectResponse(url="/settings?tab=payment&saved=1", status_code=303)
    except SupabaseError as exc:
        return RedirectResponse(url=f"/settings?tab=payment&error={quote(str(exc))}", status_code=303)
