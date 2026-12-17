import re
from datetime import datetime
from typing import Any, List, Optional, Tuple
from app.services.dashboard import parse_project_date
from app.supabase_client import sb


def get_indian_financial_year(date_input: Any = None) -> str:
    d = parse_project_date(date_input) if date_input else None
    if not d:
        d = datetime.now()
    year = d.year
    month = d.month
    if month < 4:
        start_y, end_y = year - 1, year
    else:
        start_y, end_y = year, year + 1
    return f"{str(start_y)[-2:]}-{str(end_y)[-2:]}"


def parse_gst_invoice_number(invoice_no: Optional[str]) -> Optional[Tuple[str, int]]:
    if not invoice_no:
        return None
    m = re.match(r"^MC/(\d{2}-\d{2})/(\d+)$", str(invoice_no).strip(), flags=re.IGNORECASE)
    if not m:
        return None
    return m.group(1), int(m.group(2))


def get_next_gst_invoice_number(user_id: str, date_input: Any = None) -> str:
    fy = get_indian_financial_year(date_input)
    existing = sb.select(
        "projects",
        filters={"user_id": f"eq.{user_id}", "orderId": f"ilike.MC/{fy}/%"},
    )
    max_serial = 0
    for p in existing:
        parsed = parse_gst_invoice_number(p.get("orderId"))
        if parsed and parsed[0] == fy and parsed[1] > max_serial:
            max_serial = parsed[1]
    return f"MC/{fy}/{str(max_serial + 1).zfill(4)}"


def normalize_project_source(source: Optional[str]) -> str:
    s = (source or "").strip().lower()
    if s == "fiverr":
        return "Fiverr"
    if s == "upwork":
        return "Upwork"
    if s == "other":
        return "Other"
    return "Direct"


def sync_source_tags(tags: Optional[List[str]], source: str, source_ref: str = "") -> List[str]:
    base = [
        str(t).strip()
        for t in (tags or [])
        if isinstance(t, str) and not t.startswith("SOURCE:") and not t.startswith("REF:")
    ]
    base.append(f"SOURCE:{normalize_project_source(source)}")
    if source_ref.strip():
        base.append(f"REF:{source_ref.strip()}")
    return base


def sync_payment_tags(tags: Optional[List[str]], payment_mode: str = "", bank_id: str = "") -> List[str]:
    base = [
        str(t).strip()
        for t in (tags or [])
        if isinstance(t, str) and not t.startswith("PAYMODE:") and not t.startswith("BANKID:")
    ]
    if payment_mode.strip():
        base.append(f"PAYMODE:{payment_mode.strip()}")
    if bank_id.strip():
        base.append(f"BANKID:{bank_id.strip()}")
    return base
