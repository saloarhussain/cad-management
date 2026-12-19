import math
import re
from datetime import datetime
from typing import Any, Dict, List, Optional
from app.services.currency import (
    convert_currency,
    get_currency_symbol,
    get_live_rates,
    parse_numeric_amount,
)

MONTH_NAMES_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def is_project_cancelled(p: Dict[str, Any]) -> bool:
    s = str(p.get("status") or "").lower()
    tags = p.get("tags") or []
    return s == "cancelled" or bool(p.get("cancelled_at")) or (isinstance(tags, list) and "STATUS:CANCELLED" in tags)


def is_project_completed(p: Dict[str, Any]) -> bool:
    s = str(p.get("status") or "").lower()
    return any(k in s for k in ("complete", "done", "delivered", "approved"))


def is_project_paid_out(p: Dict[str, Any]) -> bool:
    payout = str(p.get("payoutStatus") or "").lower()
    desc = p.get("description") or ""
    return payout == "paid" or ("[MANUAL_PAYMENT]" in desc)


def get_effective_expense(project: Dict[str, Any]) -> float:
    direct = parse_numeric_amount(project.get("expense"))
    if direct > 0:
        return direct
    desc = project.get("description") or project.get("brief") or ""
    if isinstance(desc, str) and "[MANUAL_PAYMENT]" in desc:
        matches = re.findall(r"Amount Paid:\s*([^\n\r]+)", desc, flags=re.IGNORECASE)
        total = sum(parse_numeric_amount(m) for m in matches if parse_numeric_amount(m) > 0)
        if total > 0:
            return total
    return 0.0


def parse_project_date(val: Any) -> Optional[datetime]:
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        try:
            return datetime.fromtimestamp(val / 1000.0 if val > 1e12 else val)
        except Exception:
            return None
    s = str(val).strip()
    if not s:
        return None
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", s)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    try:
        iso = s.replace("Z", "+00:00")
        return datetime.fromisoformat(iso).replace(tzinfo=None)
    except ValueError:
        return None


def get_project_date(p: Dict[str, Any]) -> Optional[datetime]:
    d = parse_project_date(p.get("orderDate"))
    if d:
        return d
    d = parse_project_date(p.get("createdAt"))
    if d:
        return d
    pid = p.get("id")
    if pid is not None and str(pid).isdigit() and int(pid) > 1_000_000_000_000:
        return parse_project_date(int(pid))
    return None


def get_invoice_number(p: Dict[str, Any]) -> str:
    oid = str(p.get("orderId") or "").strip()
    if oid and oid not in ("Pending", "Generating..."):
        return oid
    for k in ("invoiceNo", "invoiceNumber"):
        v = str(p.get(k) or "").strip()
        if v:
            return v
    pid = str(p.get("id") or "").strip()
    if pid:
        return f"MC/26-27/{pid[-4:].zfill(4)}"
    return "MC/26-27/0001"


def get_project_source(p: Dict[str, Any]) -> str:
    if p.get("source"):
        return str(p["source"])
    tags = p.get("tags") or []
    if isinstance(tags, list):
        for t in tags:
            if isinstance(t, str) and t.startswith("SOURCE:"):
                return t[len("SOURCE:") :]
    oid = str(p.get("orderId") or "")
    if oid.startswith("FO") or oid.startswith("#FO"):
        return "Fiverr"
    return "Direct"


def get_project_source_ref(p: Dict[str, Any]) -> Optional[str]:
    if p.get("source_ref") and str(p["source_ref"]).strip():
        return str(p["source_ref"]).strip()
    tags = p.get("tags") or []
    if isinstance(tags, list):
        for t in tags:
            if isinstance(t, str) and t.startswith("REF:"):
                val = t[len("REF:") :].strip()
                if val:
                    return val
    oid = str(p.get("orderId") or "")
    if oid.startswith("FO") or oid.startswith("#FO"):
        return oid.lstrip("#").strip()
    return None


def format_chart_tick(val: int) -> str:
    if val >= 1_000_000:
        m = val / 1_000_000.0
        return f"{int(round(m))}M" if abs(m - round(m)) < 0.05 else f"{m:.1f}M"
    if val >= 1_000:
        k = val / 1_000.0
        return f"{int(round(k))}k" if abs(k - round(k)) < 0.05 else f"{k:.1f}k"
    return str(val)


def build_bezier_svg(points: List[Dict[str, Any]], highlight_idx: int) -> Dict[str, str]:
    def curve(pts: List[Dict[str, Any]]) -> str:
        if not pts:
            return ""
        if len(pts) == 1:
            return f"M {pts[0]['x']:.1f},{pts[0]['y']:.1f}"
        d = [f"M {pts[0]['x']:.1f},{pts[0]['y']:.1f}"]
        for i in range(len(pts) - 1):
            p0 = pts[i]
            p1 = pts[i + 1]
            cx = (p0["x"] + p1["x"]) / 2.0
            d.append(f"C {cx:.1f},{p0['y']:.1f} {cx:.1f},{p1['y']:.1f} {p1['x']:.1f},{p1['y']:.1f}")
        return " ".join(d)

    actual_pts = points[: highlight_idx + 1]
    future_pts = points[highlight_idx:]
    line_path = curve(actual_pts)
    area_path = f"{line_path} L {actual_pts[-1]['x']:.1f},90 L 0,90 Z" if actual_pts else ""
    projected_path = curve(future_pts) if len(future_pts) > 1 else ""
    return {"line_path": line_path, "area_path": area_path, "projected_path": projected_path}


def compute_dashboard_context(
    db: Dict[str, Any],
    *,
    filter_mode: str = "month",
    selected_date_str: Optional[str] = None,
    start_date_str: Optional[str] = None,
    end_date_str: Optional[str] = None,
    display_currency: str = "₹",
    earnings_view: str = "MONTHLY",
    earnings_year: Optional[int] = None,
) -> Dict[str, Any]:
    projects = [
        p for p in (db.get("projects") or [])
        if str(p.get("status") or "").strip().lower() != "direct message"
    ]
    clients = db.get("clients") or []
    designers = db.get("designers") or []
    products = db.get("products") or []
    rates = get_live_rates()

    now = datetime.now()
    selected_dt = parse_project_date(selected_date_str) or now
    start_dt = parse_project_date(start_date_str) or selected_dt.replace(day=1)
    end_dt = parse_project_date(end_date_str) or selected_dt
    target_year = earnings_year or now.year

    filtered_projects: List[Dict[str, Any]] = []
    for p in projects:
        pd = get_project_date(p)
        if not pd:
            continue
        if filter_mode == "day" and pd.date() == selected_dt.date():
            filtered_projects.append(p)
        elif filter_mode == "month" and pd.year == selected_dt.year and pd.month == selected_dt.month:
            filtered_projects.append(p)
        elif filter_mode == "year" and pd.year == selected_dt.year:
            filtered_projects.append(p)
        elif filter_mode == "custom":
            if start_dt.date() <= pd.date() <= end_dt.date():
                filtered_projects.append(p)

    total_revenue = 0
    total_expense = 0
    for p in filtered_projects:
        if is_project_cancelled(p):
            continue
        rev = parse_numeric_amount(p.get("revenue"))
        exp = get_effective_expense(p)
        total_revenue += convert_currency(rev, p.get("revenueCurrency"), display_currency, rates, "USD")
        total_expense += convert_currency(exp, p.get("expenseCurrency"), display_currency, rates, "INR")

    active_projects = [p for p in projects if not is_project_cancelled(p) and not is_project_completed(p)]
    pending_revenue = sum(
        convert_currency(parse_numeric_amount(p.get("revenue")), p.get("revenueCurrency"), display_currency, rates, "USD")
        for p in active_projects
    )

    payouts_due_projects = [
        p for p in projects if not is_project_cancelled(p) and is_project_completed(p) and not is_project_paid_out(p)
    ]
    payouts_due = sum(
        convert_currency(get_effective_expense(p), p.get("expenseCurrency"), display_currency, rates, "INR")
        for p in payouts_due_projects
    )

    active_clients_count = len({str(p.get("client") or "").strip() for p in active_projects if str(p.get("client") or "").strip()})
    active_designers_count = len({str(p.get("designer") or "").strip() for p in active_projects if str(p.get("designer") or "").strip()})

    upcoming_deadlines = [p for p in active_projects if str(p.get("deadlineDate") or "").strip()]
    upcoming_deadlines.sort(key=lambda x: str(x.get("deadlineDate") or "9999-99-99"))

    years_set = {now.year, now.year - 1}
    for p in projects:
        pd = get_project_date(p)
        if pd:
            years_set.add(pd.year)
    available_years = sorted(years_set, reverse=True)

    # Earnings overview dataset
    if earnings_view == "YEARLY":
        latest_yr = max(now.year, *available_years)
        raw_series = []
        for yr in range(latest_yr - 4, latest_yr + 1):
            val = 0
            cnt = 0
            for p in projects:
                if is_project_cancelled(p):
                    continue
                pd = get_project_date(p)
                if pd and pd.year == yr:
                    rev = parse_numeric_amount(p.get("revenue") or p.get("paidAmount"))
                    if rev > 0:
                        val += convert_currency(rev, p.get("revenueCurrency"), display_currency, rates, "USD")
                        cnt += 1
            raw_series.append({"label": str(yr), "full_label": str(yr), "value": val, "count": cnt, "is_future": yr > now.year})
    else:
        raw_series = [
            {
                "label": MONTH_NAMES_SHORT[i],
                "full_label": f"{MONTH_NAMES_SHORT[i]} {target_year}",
                "value": 0,
                "count": 0,
                "is_future": (i + 1 > now.month) if target_year == now.year else (target_year > now.year),
            }
            for i in range(12)
        ]
        for p in projects:
            if is_project_cancelled(p):
                continue
            pd = get_project_date(p)
            if pd and pd.year == target_year:
                rev = parse_numeric_amount(p.get("revenue") or p.get("paidAmount"))
                if rev > 0:
                    raw_series[pd.month - 1]["value"] += convert_currency(rev, p.get("revenueCurrency"), display_currency, rates, "USD")
                    raw_series[pd.month - 1]["count"] += 1

    earnings_total = sum(pt["value"] for pt in raw_series)

    # Growth %
    if earnings_view == "MONTHLY":
        prev_total = 0
        for p in projects:
            if is_project_cancelled(p):
                continue
            pd = get_project_date(p)
            if pd and pd.year == target_year - 1:
                rev = parse_numeric_amount(p.get("revenue") or p.get("paidAmount"))
                if rev > 0:
                    prev_total += convert_currency(rev, p.get("revenueCurrency"), display_currency, rates, "USD")
        if prev_total > 0:
            growth_pct = ((earnings_total - prev_total) / prev_total) * 100.0
        else:
            growth_pct = 100.0 if earnings_total > 0 else 0.0
    else:
        if len(raw_series) >= 2:
            last_v = raw_series[-1]["value"]
            prev_v = raw_series[-2]["value"]
            growth_pct = ((last_v - prev_v) / prev_v) * 100.0 if prev_v > 0 else (100.0 if last_v > 0 else 0.0)
        else:
            growth_pct = 0.0

    # Best period, average & projected
    best_period = max(raw_series, key=lambda d: d["value"]) if raw_series else {"label": "—", "value": 0}
    if earnings_view == "MONTHLY":
        is_cur_yr = target_year == now.year
        elapsed = now.month if is_cur_yr else 12
        avg_period = round(earnings_total / elapsed) if elapsed > 0 else 0
        if is_cur_yr:
            projected_val = earnings_total + (avg_period * (12 - elapsed))
        elif target_year > now.year:
            projected_val = avg_period * 12
        else:
            projected_val = earnings_total
    else:
        avg_period = round(earnings_total / len(raw_series)) if raw_series else 0
        projected_val = round(avg_period * 1.15)

    # Dynamic Y ceiling with clean step increments
    raw_max = max([pt["value"] for pt in raw_series] or [0])
    if raw_max <= 0:
        y_ceiling = 30000
    else:
        mag = math.pow(10, math.floor(math.log10(raw_max)))
        ratio_to_mag = raw_max / mag
        nice_step = next((s for s in (1.0, 1.2, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 7.5, 8.0, 10.0) if s >= ratio_to_mag), 10.0)
        y_ceiling = max(int(round(nice_step * mag)), 1000)

    y_ticks = [
        format_chart_tick(y_ceiling),
        format_chart_tick(round(y_ceiling * 2 / 3)),
        format_chart_tick(round(y_ceiling / 3)),
        "0",
    ]

    n_pts = len(raw_series)
    chart_points: List[Dict[str, Any]] = []
    for idx, pt in enumerate(raw_series):
        x = (idx / max(1, n_pts - 1)) * 500.0 if n_pts > 1 else 250.0
        ratio = min(1.0, max(0.0, pt["value"] / y_ceiling))
        y = 78.0 - (ratio * 66.0)
        chart_points.append({**pt, "x": round(x, 1), "y": round(y, 1), "pct": round(ratio * 100.0, 1)})

    if earnings_view == "MONTHLY":
        if target_year == now.year:
            highlight_idx = min(now.month - 1, max(0, n_pts - 1))
        elif target_year < now.year:
            highlight_idx = max(range(n_pts), key=lambda i: chart_points[i]["value"]) if n_pts else 0
        else:
            highlight_idx = 0
    else:
        highlight_idx = max(0, n_pts - 1)

    svg_paths = build_bezier_svg(chart_points, highlight_idx)
    margin = f"{(((total_revenue - total_expense) / total_revenue) * 100):.1f}" if total_revenue > 0 else "0.0"

    if filter_mode == "day":
        viewing_label = selected_dt.strftime("%d %B %Y")
    elif filter_mode == "month":
        viewing_label = selected_dt.strftime("%B %Y")
    elif filter_mode == "year":
        viewing_label = str(selected_dt.year)
    else:
        viewing_label = f"{start_dt.strftime('%b %d')} - {end_dt.strftime('%b %d, %Y')}"

    if earnings_view == "MONTHLY":
        end_lbl = MONTH_NAMES_SHORT[highlight_idx] if chart_points else "Dec"
        earnings_subtitle = f"Total Earned • Jan - {end_lbl} {target_year}"
    else:
        earnings_subtitle = f"Total Earned • {raw_series[0]['label']} - {raw_series[-1]['label']}" if raw_series else "Total Earned"

    def enrich_project(p: Dict[str, Any]) -> Dict[str, Any]:
        images = p.get("images")
        thumb = ""
        if isinstance(images, list) and images and isinstance(images[0], dict):
            thumb = images[0].get("url") or ""
        elif isinstance(images, str):
            s = images.strip()
            if s.startswith("["):
                try:
                    import json
                    arr = json.loads(s)
                    if arr and isinstance(arr[0], dict):
                        thumb = arr[0].get("url") or ""
                except Exception:
                    pass
            elif s:
                thumb = s.split(",")[0].strip()
        return {
            **p,
            "thumb": thumb,
            "invoice_no": get_invoice_number(p),
            "source_label": get_project_source(p),
            "source_ref_label": get_project_source_ref(p),
            "is_cancelled": is_project_cancelled(p),
            "is_completed": is_project_completed(p),
            "is_paid_out": is_project_paid_out(p),
            "rev_symbol": get_currency_symbol(p.get("revenueCurrency") or "USD"),
            "exp_symbol": get_currency_symbol(p.get("expenseCurrency") or "INR"),
            "rev_num": parse_numeric_amount(p.get("revenue")),
            "exp_num": get_effective_expense(p),
        }

    return {
        "stats": {
            "total_revenue": total_revenue,
            "total_expense": total_expense,
            "pending_revenue": pending_revenue,
            "active_projects": len(active_projects),
            "total_clients": len(clients),
            "total_designers": len(designers),
            "active_clients": active_clients_count,
            "active_designers": active_designers_count,
            "payouts_due": payouts_due,
            "payouts_due_count": len(payouts_due_projects),
            "currency": get_currency_symbol(display_currency),
            "margin": margin,
        },
        "viewing_label": viewing_label,
        "filter_mode": filter_mode,
        "selected_date_iso": selected_dt.strftime("%Y-%m-%d"),
        "selected_month": selected_dt.month,
        "selected_year": selected_dt.year,
        "start_date_iso": start_dt.strftime("%Y-%m-%d"),
        "end_date_iso": end_dt.strftime("%Y-%m-%d"),
        "available_years": available_years,
        "earnings_view": earnings_view,
        "earnings_year": target_year,
        "earnings_total": earnings_total,
        "earnings_growth_pct": round(growth_pct, 1),
        "earnings_subtitle": earnings_subtitle,
        "avg_period_value": avg_period,
        "best_period": best_period,
        "projected_value": projected_val,
        "y_ticks": y_ticks,
        "chart_points": chart_points,
        "highlight_idx": highlight_idx,
        "highlight_point": chart_points[highlight_idx] if chart_points else None,
        "svg_paths": svg_paths,
        "products": products,
        "active_projects": [enrich_project(p) for p in active_projects],
        "upcoming_deadlines": [enrich_project(p) for p in upcoming_deadlines],
        "metric_lists": {
            "Total Revenue": [enrich_project(p) for p in filtered_projects if not is_project_cancelled(p)],
            "Expenses": [enrich_project(p) for p in filtered_projects if not is_project_cancelled(p) and str(p.get("designer") or "").strip()],
            "Pending": [enrich_project(p) for p in active_projects],
            "Deadlines": [enrich_project(p) for p in upcoming_deadlines],
            "Payouts Due": [enrich_project(p) for p in payouts_due_projects],
        },
    }
