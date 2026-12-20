import csv
import io
import json
import re
import time
from datetime import datetime
from typing import Any, Dict, List, Optional
from urllib.parse import quote, unquote
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from app.auth import require_user_or_redirect
from app.config import BASE_DIR
from app.services.currency import (
    convert_currency,
    get_currency_symbol,
    get_live_rates,
    parse_numeric_amount,
)
from app.services.dashboard import (
    get_effective_expense,
    get_project_date,
    is_project_cancelled,
    is_project_paid_out,
    parse_project_date,
)
from app.services.invoice import normalize_seller_org_settings
from app.services.tax import COUNTRY_OPTIONS, get_country_badge
from app.supabase_client import SupabaseError, sb

router = APIRouter()
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def _parse_skills(val: Any) -> List[str]:
    if isinstance(val, list):
        return [str(s).strip() for s in val if str(s).strip()]
    if isinstance(val, str):
        s = val.strip()
        if s.startswith("["):
            try:
                parsed = json.loads(s)
                if isinstance(parsed, list):
                    return [str(x).strip() for x in parsed if str(x).strip()]
            except Exception:
                pass
        return [x.strip() for x in s.split(",") if x.strip()]
    return []


def _parse_manual_payment(desc: Optional[str]) -> Optional[Dict[str, str]]:
    if not desc or "[MANUAL_PAYMENT]" not in desc:
        return None
    info: Dict[str, str] = {}
    in_block = False
    for line in desc.splitlines():
        trimmed = line.strip()
        if trimmed.startswith("[MANUAL_PAYMENT]"):
            in_block = True
        elif in_block and ":" in trimmed:
            key, value = trimmed.split(":", 1)
            info[key.strip()] = value.strip()
        elif trimmed and in_block and trimmed.startswith("["):
            in_block = False
    if not info:
        return None
    amount_num = parse_numeric_amount(info.get("Amount Paid", "0"))
    info["amount_formatted"] = (
        f"₹{int(amount_num):,}" if amount_num == int(amount_num) else f"₹{amount_num:,.2f}"
    )
    return info


def _format_display_date(val: Any) -> str:
    if not val:
        return "N/A"
    dt = val if isinstance(val, datetime) else parse_project_date(val)
    if not dt:
        return str(val)
    return f"{dt.strftime('%b')} {dt.day}, {dt.year}"


def _format_native_payout(amount: float, currency_code: Optional[str]) -> str:
    sym = get_currency_symbol(currency_code or "INR")
    if amount == int(amount):
        return f"{sym}{int(amount):,}"
    return f"{sym}{amount:,.2f}"


def _build_team_cards(db: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw_designers = db.get("designers") or []
    projects = db.get("projects") or []

    cards: List[Dict[str, Any]] = []
    seen_names = set()

    for d in raw_designers:
        name = (d.get("fullName") or d.get("name") or "Designer").strip()
        seen_names.add(name.lower())
        skills = _parse_skills(d.get("skills"))
        country_val = d.get("country") or ""
        mobile_val = d.get("mobile") or ""
        flag, loc_code = get_country_badge(country_val, mobile_val)
        perf = d.get("performance")
        try:
            perf_num = max(0, min(100, int(float(perf)))) if perf is not None else 90
        except Exception:
            perf_num = 90

        d_projects = [
            p for p in projects if (p.get("designer") or "").strip().lower() == name.lower()
        ]
        cards.append({
            **d,
            "id_str": str(d.get("id")),
            "name": name,
            "fullName": name,
            "role": d.get("specialty") or d.get("role") or "Senior CAD Engineer",
            "experience": d.get("experience") or "5+ Years",
            "employmentType": d.get("employmentType") or "Freelancer",
            "performance": perf_num,
            "tags": skills[:4],
            "skills_list": skills,
            "location": loc_code,
            "flag": flag,
            "project_count": len(d_projects),
            "is_virtual": False,
        })

    # Include designers inferred from projects if not yet in designers table
    for p in projects:
        dname = (p.get("designer") or "").strip()
        if not dname or dname.lower() in {"unassigned", "none", ""}:
            continue
        if dname.lower() in seen_names:
            continue
        seen_names.add(dname.lower())
        d_projects = [
            pr for pr in projects if (pr.get("designer") or "").strip().lower() == dname.lower()
        ]
        flag, loc_code = get_country_badge("", "")
        cards.append({
            "id": f"name:{quote(dname)}",
            "id_str": f"name:{quote(dname)}",
            "name": dname,
            "fullName": dname,
            "role": "CAD Specialist",
            "specialty": "CAD Specialist",
            "experience": "Project Contributor",
            "employmentType": "Freelancer",
            "performance": 92,
            "tags": ["CAD"],
            "skills_list": ["CAD"],
            "email": "",
            "mobile": "",
            "country": "",
            "hasPortalAccess": False,
            "location": loc_code,
            "flag": flag,
            "project_count": len(d_projects),
            "is_virtual": True,
        })

    return cards


@router.get("/team")
async def team_list_page(
    request: Request,
    q: str = "",
    country: str = "All",
    skill: str = "All",
    employment: str = "All",
    sort: str = "none",
    user: dict = Depends(require_user_or_redirect),
):
    db = sb.read_db(user["id"])
    settings_row = db.get("settings") or {}
    org = normalize_seller_org_settings(settings_row)
    sub = settings_row.get("subscription") or {}
    notifications = db.get("notifications") or []
    unread_count = sum(1 for n in notifications if not n.get("is_read"))

    all_cards = _build_team_cards(db)
    countries = ["All"] + sorted({c["location"] for c in all_cards if c.get("location")})
    all_skills = sorted({s for c in all_cards for s in (c.get("skills_list") or [])})
    skills = ["All"] + all_skills

    filtered = all_cards
    if q.strip():
        ql = q.strip().lower()
        filtered = [
            c
            for c in filtered
            if ql in c["name"].lower()
            or ql in (c.get("role") or "").lower()
            or ql in (c.get("email") or "").lower()
            or any(ql in s.lower() for s in (c.get("skills_list") or []))
        ]
    if country != "All":
        filtered = [c for c in filtered if c.get("location") == country]
    if skill != "All":
        filtered = [c for c in filtered if skill in (c.get("skills_list") or [])]
    if employment != "All":
        filtered = [c for c in filtered if (c.get("employmentType") or "Freelancer") == employment]

    if sort == "performance_desc":
        filtered = sorted(filtered, key=lambda c: c.get("performance", 0), reverse=True)
    elif sort == "role_asc":
        filtered = sorted(filtered, key=lambda c: (c.get("role") or "").lower())

    avg_perf = (
        round(sum(c["performance"] for c in all_cards) / len(all_cards))
        if all_cards
        else 0
    )

    return templates.TemplateResponse(
        request,
        "team/list.html",
        {
            "user": user,
            "org": org,
            "active_nav": "team",
            "plan_name": sub.get("plan") or "Free",
            "points": org.get("pointsBalance") or 0,
            "notifications": notifications,
            "unread_count": unread_count,
            "designers": filtered,
            "active_talent": len(all_cards),
            "avg_performance": avg_perf,
            "countries": countries,
            "skills": skills,
            "q": q,
            "selected_country": country,
            "selected_skill": skill,
            "selected_employment": employment,
            "sort": sort,
        },
    )


@router.get("/api/team/export")
async def export_team_csv(user: dict = Depends(require_user_or_redirect)):
    db = sb.read_db(user["id"])
    cards = _build_team_cards(db)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["ID", "Full Name", "Specialty", "Country", "Employment Type", "Performance %", "Experience", "Email", "Mobile", "Skills"])
    for c in cards:
        writer.writerow([
            c["id_str"],
            c["name"],
            c.get("role") or "",
            c.get("country") or c.get("location") or "",
            c.get("employmentType") or "Freelancer",
            c.get("performance") or 90,
            c.get("experience") or "",
            c.get("email") or "",
            c.get("mobile") or "",
            ", ".join(c.get("skills_list") or []),
        ])
    buf.seek(0)
    csv_bytes = buf.getvalue().encode("utf-8-sig")
    return StreamingResponse(
        iter([csv_bytes]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="cadonce_team_export.csv"'},
    )


@router.get("/team/new")
async def new_designer_page(
    request: Request,
    mode: str = "new",
    user: dict = Depends(require_user_or_redirect),
):
    db = sb.read_db(user["id"])
    settings_row = db.get("settings") or {}
    org = normalize_seller_org_settings(settings_row)
    sub = settings_row.get("subscription") or {}
    notifications = db.get("notifications") or []
    unread_count = sum(1 for n in notifications if not n.get("is_read"))

    return templates.TemplateResponse(
        request,
        "team/new.html",
        {
            "user": user,
            "org": org,
            "active_nav": "team",
            "plan_name": sub.get("plan") or "Free",
            "points": org.get("pointsBalance") or 0,
            "notifications": notifications,
            "unread_count": unread_count,
            "mode": mode if mode in {"new", "registered"} else "new",
            "countries": COUNTRY_OPTIONS,
            "error": None,
        },
    )


@router.post("/team/new")
async def create_designer(
    request: Request,
    onboardingMode: str = Form("new"),
    fullName: str = Form(""),
    specialty: str = Form("CAD Modeler"),
    skills: str = Form(""),
    experience: str = Form("3+ Years"),
    mobile: str = Form(""),
    country: str = Form("India"),
    email: str = Form(""),
    employmentType: str = Form("Freelancer"),
    performance: int = Form(90),
    hasPortalAccess: Optional[str] = Form(None),
    user: dict = Depends(require_user_or_redirect),
):
    clean_name = fullName.strip() or (email.split("@")[0].replace(".", " ").title() if email else "Designer")
    now_iso = datetime.utcnow().isoformat() + "Z"
    new_id = str(int(time.time() * 1000))
    payload = {
        "id": new_id,
        "user_id": user["id"],
        "fullName": clean_name,
        "specialty": specialty.strip() or "CAD Modeler",
        "skills": _parse_skills(skills),
        "experience": experience.strip() or "3+ Years",
        "mobile": mobile.strip(),
        "country": country.strip() or "India",
        "email": email.strip(),
        "employmentType": employmentType or "Freelancer",
        "performance": max(0, min(100, int(performance))),
        "hasPortalAccess": bool(hasPortalAccess),
        "createdAt": now_iso,
        "updatedAt": now_iso,
    }

    try:
        sb.insert("designers", payload)
        return RedirectResponse(url=f"/team/{new_id}", status_code=303)
    except SupabaseError as exc:
        db = sb.read_db(user["id"])
        settings_row = db.get("settings") or {}
        org = normalize_seller_org_settings(settings_row)
        sub = settings_row.get("subscription") or {}
        notifications = db.get("notifications") or []
        return templates.TemplateResponse(
            request,
            "team/new.html",
            {
                "user": user,
                "org": org,
                "active_nav": "team",
                "plan_name": sub.get("plan") or "Free",
                "points": org.get("pointsBalance") or 0,
                "notifications": notifications,
                "unread_count": sum(1 for n in notifications if not n.get("is_read")),
                "mode": onboardingMode,
                "countries": COUNTRY_OPTIONS,
                "error": str(exc),
            },
            status_code=400,
        )


def _find_designer_and_projects(db: Dict[str, Any], designer_id: str):
    designers = db.get("designers") or []
    projects = db.get("projects") or []

    designer = next((d for d in designers if str(d.get("id")) == designer_id), None)
    is_virtual = False
    if not designer and designer_id.startswith("name:"):
        target_name = unquote(designer_id[len("name:"):]).strip()
        designer = {
            "id": designer_id,
            "fullName": target_name,
            "specialty": "CAD Specialist",
            "experience": "Project Contributor",
            "employmentType": "Freelancer",
            "skills": ["CAD"],
            "email": "",
            "mobile": "",
            "country": "",
            "performance": 92,
            "hasPortalAccess": False,
        }
        is_virtual = True
    if not designer:
        return None, [], False

    d_name = (designer.get("fullName") or designer.get("name") or "").strip().lower()
    d_projects = [
        p for p in projects if (p.get("designer") or "").strip().lower() == d_name
    ]
    return designer, d_projects, is_virtual


@router.get("/team/{designer_id}")
async def designer_detail_page(
    request: Request,
    designer_id: str,
    tab: str = "profile",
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

    designer, d_projects, is_virtual = _find_designer_and_projects(db, designer_id)
    if not designer:
        return RedirectResponse(url="/team", status_code=303)

    rates = get_live_rates()
    skills_list = _parse_skills(designer.get("skills"))
    flag, loc_code = get_country_badge(designer.get("country") or "", designer.get("mobile") or "")

    paid_usd = 0.0
    paid_inr = 0.0
    pending_usd = 0.0
    pending_inr = 0.0
    paid_count = 0
    pending_count = 0
    escrow_count = 0
    advance_count = 0
    cancelled_count = 0
    latest_dt: Optional[datetime] = None
    project_rows: List[Dict[str, Any]] = []

    for p in d_projects:
        cancelled = is_project_cancelled(p)
        exp = get_effective_expense(p)
        exp_curr = p.get("expenseCurrency") or "USD"
        usd = convert_currency(exp, exp_curr, "USD", rates, "USD") if not cancelled else 0.0
        inr = convert_currency(exp, exp_curr, "INR", rates, "USD") if not cancelled else 0.0
        paid = is_project_paid_out(p)
        desc = p.get("description") or ""
        has_manual_record = "[MANUAL_PAYMENT]" in desc
        manual_payment = _parse_manual_payment(desc)
        manual_date = manual_payment.get("Date") if manual_payment else None
        dt = get_project_date(p)
        raw_date = manual_date if (has_manual_record and manual_date) else (p.get("orderDate") or p.get("createdAt") or dt)
        sort_dt = (raw_date if isinstance(raw_date, datetime) else parse_project_date(raw_date)) or dt
        if sort_dt and (latest_dt is None or sort_dt > latest_dt):
            latest_dt = sort_dt
        payment_status_lower = str(p.get("paymentStatus") or "").strip().lower()
        is_escrow = (not paid) and (not cancelled) and payment_status_lower == "escrow secured"
        is_advance = (not paid) and (not cancelled) and payment_status_lower == "50% advance"

        if cancelled:
            cancelled_count += 1
            filter_status = "cancelled"
        elif paid:
            paid_usd += usd
            paid_inr += inr
            paid_count += 1
            filter_status = "paid"
        else:
            pending_usd += usd
            pending_inr += inr
            pending_count += 1
            if is_escrow:
                escrow_count += 1
                filter_status = "escrow"
            elif is_advance:
                advance_count += 1
                filter_status = "advance"
            else:
                filter_status = "pending"

        project_rows.append({
            **p,
            "date_str": _format_display_date(raw_date),
            "sort_ts": sort_dt.timestamp() if sort_dt else 0.0,
            "payout_display": _format_native_payout(exp, p.get("expenseCurrency") or "INR"),
            "payout_usd": f"${usd:,.2f}",
            "payout_inr": f"₹{inr:,.0f}",
            "is_paid": paid,
            "is_escrow": is_escrow,
            "is_advance": is_advance,
            "is_cancelled": cancelled,
            "filter_status": filter_status,
            "has_manual_record": has_manual_record,
            "manual_payment": manual_payment,
        })

    project_rows.sort(key=lambda r: r["sort_ts"], reverse=True)
    active_assignments = len(project_rows) - cancelled_count
    total_usd = paid_usd + pending_usd
    total_inr = paid_inr + pending_inr
    avg_usd = (total_usd / active_assignments) if active_assignments > 0 else 0.0
    avg_inr = (total_inr / active_assignments) if active_assignments > 0 else 0.0
    payout_rate = round((paid_count / active_assignments) * 100) if active_assignments > 0 else 0
    mobile_raw = str(designer.get("mobile") or "")
    whatsapp_digits = re.sub(r"\D+", "", mobile_raw)
    member_since = _format_display_date(designer.get("createdAt")) if designer.get("createdAt") else "—"
    last_active = _format_display_date(latest_dt) if latest_dt else "—"

    try:
        perf_val = max(0, min(100, int(float(designer.get("performance") or 90))))
    except Exception:
        perf_val = 90

    return templates.TemplateResponse(
        request,
        "team/detail.html",
        {
            "user": user,
            "org": org,
            "active_nav": "team",
            "plan_name": sub.get("plan") or "Free",
            "points": org.get("pointsBalance") or 0,
            "notifications": notifications,
            "unread_count": unread_count,
            "designer": {
                **designer,
                "id_str": str(designer.get("id")),
                "fullName": designer.get("fullName") or designer.get("name") or "Designer",
                "performance": perf_val,
                "skills_list": skills_list,
                "skills_csv": ", ".join(skills_list),
                "flag": flag,
                "location": loc_code,
                "whatsapp_digits": whatsapp_digits,
                "member_since": member_since,
                "last_active": last_active,
            },
            "is_virtual": is_virtual,
            "active_tab": tab if tab in {"profile", "payments"} else "profile",
            "projects": project_rows,
            "paid_summary": f"${paid_usd:,.2f} (₹{paid_inr:,.0f})",
            "pending_summary": f"${pending_usd:,.2f} (₹{pending_inr:,.0f})",
            "total_summary": f"${total_usd:,.2f} (₹{total_inr:,.0f})",
            "avg_summary": f"${avg_usd:,.2f} (₹{avg_inr:,.0f})",
            "paid_usd_str": f"${paid_usd:,.2f}",
            "paid_inr_str": f"₹{paid_inr:,.0f}",
            "pending_usd_str": f"${pending_usd:,.2f}",
            "pending_inr_str": f"₹{pending_inr:,.0f}",
            "total_usd_str": f"${total_usd:,.2f}",
            "total_inr_str": f"₹{total_inr:,.0f}",
            "avg_inr_str": f"₹{avg_inr:,.0f}",
            "avg_usd_str": f"${avg_usd:,.2f}",
            "ledger_stats": {
                "total": len(project_rows),
                "active": active_assignments,
                "paid": paid_count,
                "pending": pending_count,
                "escrow": escrow_count,
                "advance": advance_count,
                "cancelled": cancelled_count,
                "payout_rate": payout_rate,
            },
            "countries": COUNTRY_OPTIONS,
            "saved": bool(saved),
            "error": error,
        },
    )


@router.get("/team/{designer_id}/export-ledger")
async def export_designer_ledger_csv(
    designer_id: str,
    user: dict = Depends(require_user_or_redirect),
):
    db = sb.read_db(user["id"])
    designer, d_projects, _ = _find_designer_and_projects(db, designer_id)
    if not designer:
        return RedirectResponse(url="/team", status_code=303)

    rates = get_live_rates()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "Project", "Order ID", "Client", "Date", "Payout Native", "Currency",
        "Payout USD", "Payout INR", "Status", "Platform", "Bank Account Used", "Transaction ID", "Recipient Name"
    ])
    for p in d_projects:
        cancelled = is_project_cancelled(p)
        exp = get_effective_expense(p)
        exp_curr = p.get("expenseCurrency") or "INR"
        usd = convert_currency(exp, exp_curr, "USD", rates, "USD") if not cancelled else 0.0
        inr = convert_currency(exp, exp_curr, "INR", rates, "USD") if not cancelled else 0.0
        paid = is_project_paid_out(p)
        desc = p.get("description") or ""
        mp = _parse_manual_payment(desc) or {}
        dt = get_project_date(p)
        raw_date = mp.get("Date") if (mp and mp.get("Date")) else (p.get("orderDate") or p.get("createdAt") or dt)
        status_label = "CANCELLED" if cancelled else ("PAID" if paid else str(p.get("paymentStatus") or "PENDING").upper())
        writer.writerow([
            p.get("title") or "Untitled",
            p.get("orderId") or p.get("id") or "",
            p.get("client") or "",
            _format_display_date(raw_date),
            _format_native_payout(exp, exp_curr),
            exp_curr,
            f"{usd:.2f}",
            f"{inr:.0f}",
            status_label,
            mp.get("Platform") or mp.get("Method") or "",
            mp.get("Bank Account") or "",
            mp.get("Transaction ID") or "",
            mp.get("Recipient Name") or "",
        ])
    buf.seek(0)
    safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", (designer.get("fullName") or "designer").strip()).strip("_").lower()
    return StreamingResponse(
        iter([buf.getvalue().encode("utf-8-sig")]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}_payout_ledger.csv"'},
    )


@router.post("/team/{designer_id}")
async def update_designer(
    designer_id: str,
    fullName: str = Form(...),
    specialty: str = Form(""),
    experience: str = Form(""),
    employmentType: str = Form("Freelancer"),
    skills: str = Form(""),
    email: str = Form(""),
    mobile: str = Form(""),
    country: str = Form(""),
    performance: int = Form(90),
    hasPortalAccess: Optional[str] = Form(None),
    user: dict = Depends(require_user_or_redirect),
):
    now_iso = datetime.utcnow().isoformat() + "Z"
    payload = {
        "fullName": fullName.strip(),
        "specialty": specialty.strip(),
        "experience": experience.strip(),
        "employmentType": employmentType or "Freelancer",
        "skills": _parse_skills(skills),
        "email": email.strip(),
        "mobile": mobile.strip(),
        "country": country.strip(),
        "performance": max(0, min(100, int(performance))),
        "hasPortalAccess": bool(hasPortalAccess),
        "updatedAt": now_iso,
    }

    try:
        if designer_id.startswith("name:"):
            new_id = str(int(time.time() * 1000))
            sb.insert("designers", {
                "id": new_id,
                "user_id": user["id"],
                "createdAt": now_iso,
                **payload,
            })
            return RedirectResponse(url=f"/team/{new_id}?saved=1", status_code=303)

        updated = sb.update(
            "designers",
            payload,
            filters={"id": f"eq.{designer_id}", "user_id": f"eq.{user['id']}"},
        )
        if not updated:
            return RedirectResponse(
                url=f"/team/{quote(designer_id)}?error={quote('Designer record not updated')}",
                status_code=303,
            )
        return RedirectResponse(url=f"/team/{quote(designer_id)}?saved=1", status_code=303)
    except SupabaseError as exc:
        return RedirectResponse(
            url=f"/team/{quote(designer_id)}?error={quote(str(exc))}",
            status_code=303,
        )


@router.post("/team/{designer_id}/delete")
async def delete_designer(
    designer_id: str,
    user: dict = Depends(require_user_or_redirect),
):
    if not designer_id.startswith("name:"):
        try:
            sb.delete("designers", filters={"id": f"eq.{designer_id}", "user_id": f"eq.{user['id']}"})
        except SupabaseError:
            pass
    return RedirectResponse(url="/team", status_code=303)
