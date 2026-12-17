import calendar
import csv
import io
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from fastapi.templating import Jinja2Templates
from app.auth import require_user_or_redirect
from app.config import BASE_DIR
from app.services.currency import convert_currency, get_live_rates, parse_numeric_amount
from app.services.dashboard import (
    get_project_date,
    get_project_source,
    get_project_source_ref,
    is_project_cancelled,
)
from app.services.invoice import normalize_seller_org_settings
from app.services.invoice_series import get_indian_financial_year, parse_gst_invoice_number
from app.supabase_client import sb

router = APIRouter()
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def _resolve_period_dates(
    fy: str, period: str, start_date: str = "", end_date: str = ""
) -> Tuple[datetime, datetime, str, str]:
    parts = fy.split("-")
    try:
        start_yr = 2000 + int(parts[0])
        end_yr = 2000 + int(parts[1])
    except Exception:
        now = datetime.now()
        start_yr = now.year if now.month >= 4 else now.year - 1
        end_yr = start_yr + 1

    now = datetime.now()
    if period == "this_month":
        last_day = calendar.monthrange(now.year, now.month)[1]
        s_dt = datetime(now.year, now.month, 1)
        e_dt = datetime(now.year, now.month, last_day, 23, 59, 59)
    elif period == "last_month":
        m = now.month - 1 or 12
        y = now.year if now.month > 1 else now.year - 1
        last_day = calendar.monthrange(y, m)[1]
        s_dt = datetime(y, m, 1)
        e_dt = datetime(y, m, last_day, 23, 59, 59)
    elif period == "q1":
        s_dt = datetime(start_yr, 4, 1)
        e_dt = datetime(start_yr, 6, 30, 23, 59, 59)
    elif period == "q2":
        s_dt = datetime(start_yr, 7, 1)
        e_dt = datetime(start_yr, 9, 30, 23, 59, 59)
    elif period == "q3":
        s_dt = datetime(start_yr, 10, 1)
        e_dt = datetime(start_yr, 12, 31, 23, 59, 59)
    elif period == "q4":
        s_dt = datetime(end_yr, 1, 1)
        e_dt = datetime(end_yr, 3, 31, 23, 59, 59)
    elif period == "custom" and start_date and end_date:
        try:
            s_dt = datetime.strptime(start_date, "%Y-%m-%d")
            e_dt = datetime.strptime(end_date, "%Y-%m-%d").replace(hour=23, minute=59, second=59)
        except ValueError:
            s_dt = datetime(start_yr, 4, 1)
            e_dt = datetime(end_yr, 3, 31, 23, 59, 59)
    else:
        s_dt = datetime(start_yr, 4, 1)
        e_dt = datetime(end_yr, 3, 31, 23, 59, 59)

    return s_dt, e_dt, s_dt.strftime("%Y-%m-%d"), e_dt.strftime("%Y-%m-%d")


def _compute_table13(
    projects: List[Dict[str, Any]],
    selected_fy: str,
    period: str,
    start_date: str = "",
    end_date: str = "",
) -> Dict[str, Any]:
    s_dt, e_dt, s_str, e_str = _resolve_period_dates(selected_fy, period, start_date, end_date)
    rates = get_live_rates()

    rows: List[Dict[str, Any]] = []
    for p in projects:
        parsed = parse_gst_invoice_number(p.get("orderId"))
        if not parsed:
            continue
        fy_code, serial = parsed
        if fy_code != selected_fy:
            continue
        p_dt = get_project_date(p)
        if not p_dt:
            continue
        if p_dt < s_dt or p_dt > e_dt:
            continue

        cancelled = is_project_cancelled(p)
        amt = parse_numeric_amount(p.get("revenue"))
        rev_curr = p.get("revenueCurrency") or "USD"
        usd_val = convert_currency(amt, rev_curr, "USD", rates, "USD")
        inr_val = convert_currency(amt, rev_curr, "INR", rates, "USD")

        rows.append({
            "id": p.get("id"),
            "gst_no": p.get("orderId"),
            "serial": serial,
            "date": p_dt,
            "date_str": p_dt.strftime("%d %b %Y"),
            "source": get_project_source(p),
            "source_ref": get_project_source_ref(p) or "—",
            "client": p.get("client") or "Client",
            "title": p.get("title") or "Untitled Project",
            "usd_val": usd_val,
            "inr_val": inr_val,
            "usd_formatted": f"${usd_val:,.2f}",
            "inr_formatted": f"₹{inr_val:,.2f}",
            "status": p.get("status") or "Ongoing",
            "cancelled": cancelled,
        })

    rows.sort(key=lambda r: r["serial"])

    if rows:
        min_s = rows[0]["serial"]
        max_s = rows[-1]["serial"]
        from_sr = rows[0]["gst_no"]
        to_sr = rows[-1]["gst_no"]
        total_number = max_s - min_s + 1
        cancelled_count = sum(1 for r in rows if r["cancelled"])
        net_issued = max(0, total_number - cancelled_count)
        present_serials = {r["serial"] for r in rows}
        gaps = [f"MC/{selected_fy}/{str(n).zfill(4)}" for n in range(min_s, max_s + 1) if n not in present_serials]
        total_usd = sum(r["usd_val"] for r in rows if not r["cancelled"])
        total_inr = sum(r["inr_val"] for r in rows if not r["cancelled"])
    else:
        from_sr = "—"
        to_sr = "—"
        total_number = 0
        cancelled_count = 0
        net_issued = 0
        gaps = []
        total_usd = 0.0
        total_inr = 0.0

    return {
        "rows": rows,
        "from_sr": from_sr,
        "to_sr": to_sr,
        "total_number": total_number,
        "cancelled_count": cancelled_count,
        "net_issued": net_issued,
        "gaps": gaps,
        "start_date_str": s_str,
        "end_date_str": e_str,
        "total_usd_formatted": f"${total_usd:,.2f}",
        "total_inr_formatted": f"₹{total_inr:,.2f}",
    }


@router.get("/gst-table-13")
async def gst_table_13_page(
    request: Request,
    fy: Optional[str] = None,
    period: str = "full_fy",
    start_date: str = "",
    end_date: str = "",
    user: dict = Depends(require_user_or_redirect),
):
    db = sb.read_db(user["id"])
    settings_row = db.get("settings") or {}
    org = normalize_seller_org_settings(settings_row)
    sub = settings_row.get("subscription") or {}
    notifications = db.get("notifications") or []
    unread_count = sum(1 for n in notifications if not n.get("is_read"))

    current_fy = get_indian_financial_year()
    fy_options = ["25-26", "26-27", "27-28"]
    if current_fy not in fy_options:
        fy_options.append(current_fy)
    fy_options = sorted(set(fy_options))

    selected_fy = fy if fy in fy_options else current_fy
    valid_periods = {"full_fy", "this_month", "last_month", "q1", "q2", "q3", "q4", "custom"}
    selected_period = period if period in valid_periods else "full_fy"

    report = _compute_table13(db.get("projects") or [], selected_fy, selected_period, start_date, end_date)

    return templates.TemplateResponse(
        request,
        "gst/table13.html",
        {
            "user": user,
            "org": org,
            "active_nav": "gst-table-13",
            "plan_name": sub.get("plan") or "Free",
            "points": org.get("pointsBalance") or 0,
            "notifications": notifications,
            "unread_count": unread_count,
            "fy_options": fy_options,
            "selected_fy": selected_fy,
            "selected_period": selected_period,
            **report,
        },
    )


@router.get("/api/gst-table-13/export")
async def gst_table_13_export(
    fy: Optional[str] = None,
    period: str = "full_fy",
    start_date: str = "",
    end_date: str = "",
    user: dict = Depends(require_user_or_redirect),
):
    db = sb.read_db(user["id"])
    selected_fy = fy or get_indian_financial_year()
    report = _compute_table13(db.get("projects") or [], selected_fy, period, start_date, end_date)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["GST Invoice No", "Date", "Source", "Source Ref", "Client", "Amount (USD)", "Amount (INR)", "Status", "Cancelled"])
    for r in report["rows"]:
        writer.writerow([
            r["gst_no"],
            r["date_str"],
            r["source"],
            r["source_ref"],
            r["client"],
            f"{r['usd_val']:.2f}",
            f"{r['inr_val']:.2f}",
            r["status"],
            "Yes" if r["cancelled"] else "No",
        ])

    buf.seek(0)
    filename = f"gstr1_table13_FY_{selected_fy}_{period}.csv"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
