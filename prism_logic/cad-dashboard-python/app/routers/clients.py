import csv
import io
import json
import re
import time
from datetime import datetime
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Body, Depends, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from app.auth import require_user_or_redirect
from app.config import BASE_DIR
from app.services.currency import convert_currency, get_live_rates, parse_numeric_amount
from app.services.dashboard import is_project_cancelled, is_project_completed
from app.services.invoice import (
    extract_project_payment_prefs,
    extract_receiving_accounts,
    normalize_seller_org_settings,
)
from app.services.tax import COUNTRY_OPTIONS, get_country_badge, get_tax_id_label
from app.supabase_client import SupabaseError, sb

router = APIRouter()
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def _parse_project_assets(raw: Any) -> List[Dict[str, str]]:
    items: List[Dict[str, str]] = []
    if isinstance(raw, list):
        items = [i for i in raw if isinstance(i, dict) and i.get("url")]
    elif isinstance(raw, str) and raw.strip():
        s = raw.strip()
        if s.startswith("[") or s.startswith("{"):
            try:
                parsed = json.loads(s)
                if isinstance(parsed, list):
                    items = [i for i in parsed if isinstance(i, dict) and i.get("url")]
                elif isinstance(parsed, dict) and parsed.get("url"):
                    items = [parsed]
            except Exception:
                pass
        if not items and not s.startswith(("[", "{")):
            items = [{"url": u.strip(), "type": "image"} for u in re.split(r"[\n,]+", s) if u.strip()]

    normalized: List[Dict[str, str]] = []
    for item in items:
        url = str(item.get("url") or "").strip()
        if not url:
            continue
        lower = url.lower()
        atype = str(item.get("type") or "").strip().lower()
        if not atype:
            if "/video/upload/" in lower or lower.endswith((".mp4", ".mov", ".webm")):
                atype = "video"
            elif lower.endswith((".3dm", ".stl", ".obj", ".step", ".stp", ".igs", ".iges", ".dxf")):
                atype = "cad"
            elif lower.endswith((".pdf", ".zip")):
                atype = "document"
            else:
                atype = "image"
        normalized.append({
            "url": url,
            "type": atype,
            "name": str(item.get("name") or "").strip(),
        })
    return normalized


def _build_client_cards(db: Dict[str, Any]) -> List[Dict[str, Any]]:
    clients = db.get("clients") or []
    projects = db.get("projects") or []
    rates = get_live_rates()
    cards: List[Dict[str, Any]] = []
    for c in clients:
        flag, code = get_country_badge(c.get("country") or "", c.get("mobile") or "")
        person_name = c.get("companyName") or c.get("name") or "Partner"
        company_label = c.get("name") if c.get("companyName") else "Independent Partner"
        c_projects = [
            p
            for p in projects
            if p.get("client") in {c.get("name"), c.get("companyName"), person_name}
        ]
        done_count = sum(1 for p in c_projects if is_project_completed(p))
        live_count = len(c_projects) - done_count
        total_usd = 0.0
        for p in c_projects:
            if is_project_cancelled(p):
                continue
            amt = parse_numeric_amount(p.get("revenue"))
            curr = p.get("revenueCurrency") or (
                "GBP" if code == "GBR" else "EUR" if code in {"FRA", "DEU", "ITA", "ESP", "BEL"} else "INR" if code == "IND" else "AUD" if code == "AUS" else "USD"
            )
            total_usd += convert_currency(amt, curr, "USD", rates, "USD")

        cards.append({
            **c,
            "display_name": person_name,
            "contact_label": company_label,
            "location_code": code,
            "flag": flag,
            "earnings_value": total_usd,
            "earnings_formatted": f"${total_usd:,.2f}".rstrip("0").rstrip(".") if total_usd % 1 else f"${int(total_usd):,}",
            "done_count": done_count,
            "live_count": live_count,
        })
    return cards


@router.get("/clients")
async def clients_list_page(
    request: Request,
    q: str = "",
    country: str = "All",
    sort: str = "none",
    favs: str = "0",
    user: dict = Depends(require_user_or_redirect),
):
    db = sb.read_db(user["id"])
    settings_row = db.get("settings") or {}
    org = normalize_seller_org_settings(settings_row)
    sub = settings_row.get("subscription") or {}
    favorites = [str(x) for x in (settings_row.get("favorite_clients") or [])]

    cards = _build_client_cards(db)
    countries = ["All"] + sorted({c["location_code"] for c in cards})

    filtered = cards
    if q.strip():
        ql = q.strip().lower()
        filtered = [
            c
            for c in filtered
            if ql in (c.get("display_name") or "").lower()
            or ql in (c.get("name") or "").lower()
            or ql in (c.get("companyName") or "").lower()
            or ql in (c.get("location_code") or "").lower()
            or ql in (c.get("email") or "").lower()
        ]
    if country != "All":
        filtered = [c for c in filtered if c["location_code"] == country]
    if favs == "1":
        filtered = [c for c in filtered if str(c.get("id")) in favorites]

    if sort == "revenue_desc":
        filtered.sort(key=lambda c: c["earnings_value"], reverse=True)
    elif sort == "revenue_asc":
        filtered.sort(key=lambda c: c["earnings_value"])
    elif sort == "name_asc":
        filtered.sort(key=lambda c: (c["display_name"] or "").lower())

    notifications = db.get("notifications") or []
    unread_count = sum(1 for n in notifications if not n.get("is_read"))

    total_value = sum(c["earnings_value"] for c in filtered)
    return templates.TemplateResponse(
        request,
        "clients/list.html",
        {
            "user": user,
            "org": org,
            "active_nav": "clients",
            "plan_name": sub.get("plan") or "Free",
            "points": org.get("pointsBalance") or 0,
            "notifications": notifications,
            "unread_count": unread_count,
            "clients": filtered,
            "countries": countries,
            "favorites": favorites,
            "q": q,
            "selected_country": country,
            "sort": sort,
            "favs": favs == "1",
            "total_value": f"${total_value:,.2f}" if total_value % 1 else f"${int(total_value):,}",
        },
    )


@router.post("/api/clients/favorites")
async def save_favorite_clients(
    payload: Dict[str, Any] = Body(...),
    user: dict = Depends(require_user_or_redirect),
):
    favs = [str(x) for x in (payload.get("favorites") or [])]
    sb.update("settings", {"favorite_clients": favs}, filters={"user_id": f"eq.{user['id']}"})
    return JSONResponse({"success": True, "favorites": favs})


@router.get("/api/clients/export")
async def export_clients_csv(user: dict = Depends(require_user_or_redirect)):
    db = sb.read_db(user["id"])
    cards = _build_client_cards(db)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Name", "Company", "Email", "Mobile", "Country", "Tax ID", "Address", "City", "State", "Zip Code", "Total Revenue USD", "Done", "Live"])
    for c in cards:
        writer.writerow([
            c.get("name") or "",
            c.get("companyName") or "",
            c.get("email") or "",
            c.get("mobile") or "",
            c.get("country") or "",
            c.get("taxId") or "",
            c.get("address") or "",
            c.get("city") or "",
            c.get("state") or "",
            c.get("pincode") or "",
            round(c["earnings_value"], 2),
            c["done_count"],
            c["live_count"],
        ])
    buf.seek(0)
    csv_bytes = buf.getvalue().encode("utf-8-sig")
    return StreamingResponse(
        iter([csv_bytes]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="CADONCE_Clients.csv"'},
    )


@router.get("/clients/new")
async def new_client_page(request: Request, user: dict = Depends(require_user_or_redirect)):
    db = sb.read_db(user["id"])
    settings_row = db.get("settings") or {}
    org = normalize_seller_org_settings(settings_row)
    sub = settings_row.get("subscription") or {}
    notifications = db.get("notifications") or []
    unread_count = sum(1 for n in notifications if not n.get("is_read"))
    return templates.TemplateResponse(
        request,
        "clients/new.html",
        {
            "user": user,
            "org": org,
            "active_nav": "clients",
            "plan_name": sub.get("plan") or "Free",
            "points": org.get("pointsBalance") or 0,
            "notifications": notifications,
            "unread_count": unread_count,
            "countries": COUNTRY_OPTIONS,
            "error": None,
        },
    )


@router.post("/clients/new")
async def create_client_submit(
    request: Request,
    name: str = Form(...),
    companyName: str = Form(""),
    website: str = Form(""),
    email: str = Form(""),
    mobile: str = Form(""),
    platform: str = Form("Direct Referral"),
    country: str = Form(""),
    taxId: str = Form(""),
    address: str = Form(""),
    city: str = Form(""),
    state: str = Form(""),
    pincode: str = Form(""),
    user: dict = Depends(require_user_or_redirect),
):
    try:
        new_id = str(int(time.time() * 1000))
        payload = {
            "id": new_id,
            "name": name.strip(),
            "companyName": companyName.strip(),
            "website": website.strip(),
            "email": email.strip().lower(),
            "mobile": mobile.strip(),
            "platform": platform.strip() or "Direct Referral",
            "country": country.strip(),
            "taxId": taxId.strip(),
            "address": address.strip(),
            "city": city.strip(),
            "state": state.strip(),
            "pincode": pincode.strip(),
            "createdAt": datetime.utcnow().isoformat() + "Z",
            "user_id": user["id"],
        }
        sb.insert("clients", payload)
        return RedirectResponse(url=f"/clients/{new_id}", status_code=303)
    except SupabaseError as exc:
        db = sb.read_db(user["id"])
        settings_row = db.get("settings") or {}
        org = normalize_seller_org_settings(settings_row)
        sub = settings_row.get("subscription") or {}
        return templates.TemplateResponse(
            request,
            "clients/new.html",
            {
                "user": user,
                "org": org,
                "active_nav": "clients",
                "plan_name": sub.get("plan") or "Free",
                "points": org.get("pointsBalance") or 0,
                "countries": COUNTRY_OPTIONS,
                "error": str(exc),
            },
            status_code=400,
        )


@router.get("/clients/{client_id}")
async def client_detail_page(
    request: Request,
    client_id: str,
    tab: str = "profile",
    saved: str = "",
    error: str = "",
    user: dict = Depends(require_user_or_redirect),
):
    db = sb.read_db(user["id"])
    settings_row = db.get("settings") or {}
    org = normalize_seller_org_settings(settings_row)
    sub = settings_row.get("subscription") or {}
    receiving_accounts = extract_receiving_accounts(settings_row)
    saved_banks = [a for a in receiving_accounts if "bank" in str(a.get("type") or "").lower()]
    saved_gateways = [a for a in receiving_accounts if "bank" not in str(a.get("type") or "").lower()]

    client = next((c for c in (db.get("clients") or []) if str(c.get("id")) == str(client_id)), None)
    if not client:
        return templates.TemplateResponse(
            request,
            "clients/detail.html",
            {
                "user": user,
                "org": org,
                "active_nav": "clients",
                "plan_name": sub.get("plan") or "Free",
                "points": org.get("pointsBalance") or 0,
                "client": None,
            },
            status_code=404,
        )

    person_name = client.get("companyName") or client.get("name")
    raw_projects = [
        p
        for p in (db.get("projects") or [])
        if p.get("client") in {client.get("name"), client.get("companyName"), person_name}
    ]
    computed_projects = []
    total_budget = 0.0
    active_count = 0
    for idx, p in enumerate(raw_projects):
        budget = parse_numeric_amount(p.get("revenue"))
        total_budget += budget
        status_str = str(p.get("status") or "Pending")
        if status_str.lower() not in {"completed", "cancelled"}:
            active_count += 1
        pay_status = str(p.get("paymentStatus") or "Unpaid")
        norm_pay = pay_status.lower()
        is_paid = norm_pay in {"paid", "funds released", "escrow released"}
        paid = budget if (is_paid and parse_numeric_amount(p.get("paidAmount")) == 0) else parse_numeric_amount(p.get("paidAmount"))
        balance = max(0.0, budget - paid)
        pay_mode, bank_id = extract_project_payment_prefs(p)
        assets = _parse_project_assets(p.get("images"))
        thumb_url = next((a["url"] for a in assets if a["type"] == "image"), "")
        has_video = any(a["type"] == "video" for a in assets)
        has_cad = any(a["type"] == "cad" for a in assets)
        has_doc = any(a["type"] == "document" for a in assets)
        computed_projects.append({
            **p,
            "row_key": str(p.get("id") or idx),
            "budget": budget,
            "paid": paid,
            "balance": balance,
            "invoice_amount": balance if balance > 0 else budget,
            "is_fully_paid": is_paid,
            "pay_mode": pay_mode or "",
            "bank_id": bank_id or "",
            "assets": assets,
            "asset_count": len(assets),
            "thumb_url": thumb_url,
            "has_video": has_video,
            "has_cad": has_cad,
            "has_doc": has_doc,
        })

    created_since = "N/A"
    if client.get("createdAt"):
        try:
            dt = datetime.fromisoformat(str(client["createdAt"]).replace("Z", "+00:00"))
            created_since = dt.strftime("%d %b %Y")
        except Exception:
            created_since = str(client["createdAt"])[:10]

    website = str(client.get("website") or "").strip()
    website_href = (website if website.startswith(("http://", "https://")) else f"https://{website}") if website else ""

    notifications = db.get("notifications") or []
    unread_count = sum(1 for n in notifications if not n.get("is_read"))

    return templates.TemplateResponse(
        request,
        "clients/detail.html",
        {
            "user": user,
            "org": org,
            "active_nav": "clients",
            "plan_name": sub.get("plan") or "Free",
            "points": org.get("pointsBalance") or 0,
            "notifications": notifications,
            "unread_count": unread_count,
            "client": client,
            "projects": computed_projects,
            "total_budget": total_budget,
            "active_projects_count": active_count,
            "client_since": created_since,
            "tax_label": get_tax_id_label(client.get("country") or ""),
            "website_href": website_href,
            "countries": COUNTRY_OPTIONS,
            "saved_banks": saved_banks,
            "saved_gateways": saved_gateways,
            "default_bank_id": str(saved_banks[0]["id"]) if saved_banks else "custom",
            "active_tab": tab if tab in {"profile", "projects"} else "profile",
            "saved_banner": saved == "1",
            "error_banner": error,
        },
    )


@router.post("/clients/{client_id}")
async def update_client_submit(
    client_id: str,
    name: str = Form(""),
    companyName: str = Form(""),
    website: str = Form(""),
    email: str = Form(""),
    mobile: str = Form(""),
    platform: str = Form("Direct Referral"),
    country: str = Form(""),
    taxId: str = Form(""),
    address: str = Form(""),
    city: str = Form(""),
    state: str = Form(""),
    pincode: str = Form(""),
    user: dict = Depends(require_user_or_redirect),
):
    try:
        payload = {
            "name": name.strip(),
            "companyName": companyName.strip(),
            "website": website.strip(),
            "email": email.strip().lower(),
            "mobile": mobile.strip(),
            "platform": platform.strip() or "Direct Referral",
            "country": country.strip(),
            "taxId": taxId.strip(),
            "address": address.strip(),
            "city": city.strip(),
            "state": state.strip(),
            "pincode": pincode.strip(),
            "updatedAt": datetime.utcnow().isoformat() + "Z",
        }
        updated_rows = sb.update(
            "clients",
            payload,
            filters={"id": f"eq.{client_id}", "user_id": f"eq.{user['id']}"},
        )
        if not updated_rows:
            return RedirectResponse(
                url=f"/clients/{client_id}?error=Client+record+not+found+or+permission+denied.",
                status_code=303,
            )
        return RedirectResponse(url=f"/clients/{client_id}?saved=1", status_code=303)
    except SupabaseError as exc:
        return RedirectResponse(url=f"/clients/{client_id}?error={str(exc)}", status_code=303)


@router.post("/clients/{client_id}/delete")
async def delete_client_submit(client_id: str, user: dict = Depends(require_user_or_redirect)):
    sb.delete("clients", filters={"id": f"eq.{client_id}", "user_id": f"eq.{user['id']}"})
    return RedirectResponse(url="/clients", status_code=303)


@router.post("/api/settings/bank")
async def save_receiving_bank_account(
    payload: Dict[str, Any] = Body(...),
    user: dict = Depends(require_user_or_redirect),
):
    settings_rows = sb.select("settings", filters={"user_id": f"eq.{user['id']}"}, limit=1)
    settings_row = settings_rows[0] if settings_rows else {}
    raw_methods = settings_row.get("payment_methods") or []
    methods = list(raw_methods) if isinstance(raw_methods, list) else []

    new_acc = {
        "id": f"bank_{int(time.time() * 1000)}",
        "type": "Bank Account",
        "label": str(payload.get("label") or payload.get("bankName") or "Bank Account").strip(),
        "bankName": str(payload.get("bankName") or "").strip(),
        "holder": str(payload.get("holder") or "").strip(),
        "value": str(payload.get("value") or "").strip(),
        "routing": str(payload.get("routing") or "").strip(),
    }
    methods.insert(0, new_acc)
    sb.update("settings", {"payment_methods": methods}, filters={"user_id": f"eq.{user['id']}"})
    return JSONResponse({"success": True, "account": new_acc})
