import base64
import json
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import requests
from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from app.auth import require_user_or_redirect
from app.config import BASE_DIR, settings
from app.services.currency import (
    GLOBAL_CURRENCIES,
    convert_currency,
    get_currency_symbol,
    get_live_rates,
    parse_numeric_amount,
)
from app.services.dashboard import (
    get_effective_expense,
    get_invoice_number,
    get_project_date,
    get_project_source,
    get_project_source_ref,
    is_project_cancelled,
    is_project_completed,
    is_project_paid_out,
    parse_project_date,
)
from app.services.incoming_orders import get_pending_incoming_count
from app.services.invoice import (
    extract_project_payment_prefs,
    extract_receiving_accounts,
    normalize_seller_org_settings,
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

PRESET_SKILLS = [
    "High-Poly",
    "Ray-Tracing",
    "Pavé Setting",
    "Matrix Gold",
    "Rhino 3D",
    "SubD Modeling",
    "Enameling",
    "Bezel Setting",
    "Micro-Prong",
]


def _parse_images(raw: Any) -> List[Dict[str, str]]:
    if isinstance(raw, list):
        return [i for i in raw if isinstance(i, dict) and i.get("url")]
    if isinstance(raw, str) and raw.strip():
        s = raw.strip()
        if s.startswith("[") or s.startswith("{"):
            try:
                parsed = json.loads(s)
                if isinstance(parsed, list):
                    return [i for i in parsed if isinstance(i, dict) and i.get("url")]
                if isinstance(parsed, dict) and parsed.get("url"):
                    return [parsed]
            except Exception:
                pass
        return [{"url": u.strip(), "type": "image"} for u in re.split(r"[\n,]+", s) if u.strip()]
    return []


def _extract_feedback_rating(desc: Optional[str]) -> Optional[float]:
    if not desc:
        return None
    for line in desc.splitlines():
        if line.strip().startswith("[FEEDBACK]"):
            m = re.search(r"Rating:\s*(\d+)", line)
            if m:
                return float(m.group(1))
    return None


def _parse_structured_brief(raw_desc: str) -> Dict[str, Any]:
    """Parse bracketed intake sections into structured UI cards, with plain-text fallback."""
    text = (raw_desc or "").strip()
    if not text:
        return {"is_structured": False, "plain": ""}

    pattern = re.compile(r"^\[([A-Z0-9 &()/.,_-]+)\]\s*$", re.M)
    matches = list(pattern.finditer(text))
    if not matches:
        return {"is_structured": False, "plain": text}

    sections: Dict[str, str] = {}
    for idx, m in enumerate(matches):
        heading = m.group(1).strip().upper()
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        body = text[start:end].strip()
        if body:
            sections[heading] = body

    def _kv_list(heading: str) -> List[Dict[str, str]]:
        body = sections.get(heading, "")
        items: List[Dict[str, str]] = []
        for line in body.splitlines():
            clean = line.strip()
            if clean.startswith("- ") and ":" in clean:
                k, v = clean[2:].split(":", 1)
                val = v.strip()
                if val:
                    items.append({"label": k.strip(), "value": val})
        return items

    summary_items = _kv_list("PROJECT SUMMARY")
    tech_items = _kv_list("TECHNICAL SPECIFICATIONS")
    deliverables_items = _kv_list("DELIVERABLES & STYLE")
    cert_items = _kv_list("GEMSTONE CERTIFICATE (AI EXTRACTED)")
    contact_items = _kv_list("CLIENT CONTACT")

    # Map icons to spec labels for fast scanning by CAD designers
    icon_map = {
        "metal alloy": "toll",
        "surface finish": "auto_fix_high",
        "ring size": "straighten",
        "overall dimensions": "aspect_ratio",
        "target metal weight": "scale",
        "band / shank": "line_weight",
        "center stone": "diamond",
        "setting style": "grain",
        "accent / melee": "flare",
        "engraving": "draw",
        "casting & tolerance": "precision_manufacturing",
    }
    tech_cards: List[Dict[str, Any]] = []
    for item in tech_items:
        lbl_lower = item["label"].lower()
        icon = next((ic for kw, ic in icon_map.items() if kw in lbl_lower), "tune")
        is_wide = any(kw in lbl_lower for kw in ("center stone", "casting", "band / shank", "accent", "engraving"))
        tech_cards.append({**item, "icon": icon, "wide": is_wide})

    # Pull out priority for hero badge
    priority = next((i["value"] for i in summary_items if "priority" in i["label"].lower()), "")

    # Deliverables chips
    deliverables: List[str] = []
    style_tags: List[str] = []
    for item in deliverables_items:
        parts = [p.strip() for p in item["value"].split(",") if p.strip()]
        if "deliverable" in item["label"].lower():
            deliverables.extend(parts)
        elif "style" in item["label"].lower():
            style_tags.extend(parts)

    # Structured gemstone certificate block
    cert_map: Dict[str, str] = {i["label"]: i["value"] for i in cert_items}
    cert_extra_pills: List[Dict[str, str]] = []
    raw_extra = cert_map.get("Additional Lab Details", "")
    if raw_extra:
        for part in raw_extra.split("|"):
            p = part.strip()
            if ":" in p:
                k, v = p.split(":", 1)
                if v.strip():
                    cert_extra_pills.append({"label": k.strip(), "value": v.strip()})
            elif p:
                cert_extra_pills.append({"label": "Note", "value": p})

    certificate = None
    if cert_map:
        certificate = {
            "lab": cert_map.get("Lab / Institute", ""),
            "report_no": cert_map.get("Report / Certificate #", ""),
            "color": cert_map.get("Color Grade", ""),
            "clarity": cert_map.get("Clarity Grade", ""),
            "cut": cert_map.get("Cut / Polish / Symmetry", ""),
            "pills": cert_extra_pills,
        }

    # Clickable safe external reference links
    ext_links: List[str] = []
    for line in sections.get("EXTERNAL REFERENCE LINKS", "").splitlines():
        u = line.strip()
        if u and u.lower().startswith(("http://", "https://")):
            ext_links.append(u)

    # Any preamble before first [SECTION]
    preamble = text[: matches[0].start()].strip()
    brief_text = sections.get("DESIGN BRIEF", "").strip()
    if preamble:
        brief_text = f"{preamble}\n\n{brief_text}".strip()

    return {
        "is_structured": True,
        "summary": summary_items,
        "priority": priority,
        "tech_cards": tech_cards,
        "deliverables": deliverables,
        "style_tags": style_tags,
        "certificate": certificate,
        "brief_text": brief_text,
        "external_links": ext_links,
        "contact": contact_items,
        "plain": text,
    }


def _normalize_currency_code(curr: Optional[str], fallback: str = "USD") -> str:
    if not curr:
        return fallback
    t = curr.strip()
    sym_map = {"$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY", "₹": "INR", "A$": "AUD", "C$": "CAD"}
    if t in sym_map:
        return sym_map[t]
    upper = t.upper()
    for c in GLOBAL_CURRENCIES:
        if c["code"] == upper or c["symbol"] == t:
            return c["code"]
    return upper or fallback


def _common_chrome(db: Dict[str, Any]) -> Dict[str, Any]:
    settings_row = db.get("settings") or {}
    org = normalize_seller_org_settings(settings_row)
    sub = settings_row.get("subscription") or {}
    notifications = db.get("notifications") or []
    unread_count = sum(1 for n in notifications if not n.get("is_read"))
    return {
        "org": org,
        "plan_name": sub.get("plan") or "Free",
        "points": org.get("pointsBalance") or 0,
        "notifications": notifications,
        "unread_count": unread_count,
    }


@router.get("/projects")
async def projects_list_page(
    request: Request,
    tab: str = "active",
    filter_mode: str = "all",
    selected_date: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    q: str = "",
    user: dict = Depends(require_user_or_redirect),
):
    db = sb.read_db(user["id"])
    projects = db.get("projects") or []
    clients = db.get("clients") or []

    now = datetime.now()
    sel_dt = parse_project_date(selected_date) or now
    start_dt = parse_project_date(start_date) or sel_dt.replace(day=1)
    end_dt = parse_project_date(end_date) or sel_dt

    active_tab = "completed" if tab == "completed" else "active"
    mode = filter_mode if filter_mode in {"all", "day", "month", "year", "custom"} else "all"

    enriched: List[Dict[str, Any]] = []
    for p in projects:
        status_str = str(p.get("status") or "Pending")
        if status_str.strip().lower() == "direct message":
            continue
        is_comp = status_str == "Completed"
        if active_tab == "completed" and not is_comp:
            continue
        if active_tab == "active" and is_comp:
            continue

        if mode != "all":
            pd = get_project_date(p)
            if not pd:
                continue
            if mode == "day" and pd.date() != sel_dt.date():
                continue
            if mode == "month" and (pd.year != sel_dt.year or pd.month != sel_dt.month):
                continue
            if mode == "year" and pd.year != sel_dt.year:
                continue
            if mode == "custom" and not (start_dt.date() <= pd.date() <= end_dt.date()):
                continue

        if q.strip():
            ql = q.strip().lower()
            hay = " ".join([
                str(p.get("title") or ""),
                str(p.get("orderId") or ""),
                str(p.get("client") or ""),
                str(p.get("designer") or ""),
                str(get_project_source_ref(p) or ""),
            ]).lower()
            if ql not in hay:
                continue

        c_info = next((c for c in clients if p.get("client") in {c.get("name"), c.get("companyName")}), None)
        company = (c_info or {}).get("companyName") or "Independent Partner"
        short_name = ((c_info or {}).get("companyName") or (c_info or {}).get("name") or p.get("client") or "??")[:2].upper()
        raw_tags = p.get("tags") or ["High-Poly", "Ray-Tracing", "Nodes"]
        display_tags = [
            t for t in raw_tags
            if isinstance(t, str) and not t.startswith(("SOURCE:", "REF:", "PAYMODE:", "BANKID:", "STATUS:"))
        ]
        rev_sym = get_currency_symbol(p.get("revenueCurrency") or "USD")
        exp_sym = get_currency_symbol(p.get("expenseCurrency") or "INR")

        enriched.append({
            **p,
            "client_company": company,
            "client_short": short_name,
            "display_tags": display_tags or ["CAD"],
            "rev_symbol": rev_sym,
            "exp_symbol": exp_sym,
            "effective_expense": get_effective_expense(p),
            "is_paid_out": is_project_paid_out(p),
            "rating": _extract_feedback_rating(p.get("description")),
            "source_label": get_project_source(p),
        })

    return templates.TemplateResponse(
        request,
        "projects/list.html",
        {
            "user": user,
            "active_nav": "projects",
            "projects": enriched,
            "active_tab": active_tab,
            "filter_mode": mode,
            "selected_date_iso": sel_dt.strftime("%Y-%m-%d"),
            "start_date_iso": start_dt.strftime("%Y-%m-%d"),
            "end_date_iso": end_dt.strftime("%Y-%m-%d"),
            "q": q,
            "pending_incoming_count": get_pending_incoming_count(user["id"]),
            **_common_chrome(db),
        },
    )


@router.get("/projects/new")
async def new_project_page(request: Request, user: dict = Depends(require_user_or_redirect)):
    db = sb.read_db(user["id"])
    settings_row = db.get("settings") or {}
    receiving_accounts = extract_receiving_accounts(settings_row)

    # Merge any clients/designers appearing on existing projects so searchable lists match previous app
    db_clients: List[Dict[str, Any]] = list(db.get("clients") or [])
    db_designers: List[Dict[str, Any]] = list(db.get("designers") or [])
    db_projects: List[Dict[str, Any]] = db.get("projects") or []

    existing_client_names = {
        str(c.get("companyName") or c.get("name") or "").lower().strip()
        for c in db_clients
        if str(c.get("companyName") or c.get("name") or "").strip()
    }
    for p in db_projects:
        p_client = str(p.get("client") or p.get("clientCompany") or "").strip()
        if p_client and p_client.lower() not in existing_client_names:
            existing_client_names.add(p_client.lower())
            db_clients.append({
                "id": f"proj-client-{p_client}",
                "name": p_client,
                "companyName": p_client,
            })

    existing_designer_names = {
        str(d.get("fullName") or d.get("name") or "").lower().strip()
        for d in db_designers
        if str(d.get("fullName") or d.get("name") or "").strip()
    }
    for p in db_projects:
        p_designer = str(p.get("designer") or "").strip()
        if p_designer and p_designer.lower() not in existing_designer_names:
            existing_designer_names.add(p_designer.lower())
            db_designers.append({
                "id": f"proj-designer-{p_designer}",
                "fullName": p_designer,
                "name": p_designer,
                "specialty": "CAD Designer",
                "employmentType": "In-House",
            })

    return templates.TemplateResponse(
        request,
        "projects/new.html",
        {
            "user": user,
            "active_nav": "projects",
            "clients": db_clients,
            "designers": db_designers,
            "currencies": GLOBAL_CURRENCIES,
            "preset_skills": PRESET_SKILLS,
            "receiving_accounts": receiving_accounts,
            "today_iso": datetime.now().strftime("%Y-%m-%d"),
            "error": None,
            **_common_chrome(db),
        },
    )


@router.post("/api/projects/upload-media")
async def upload_project_media(
    file: UploadFile = File(...),
    user: dict = Depends(require_user_or_redirect),
):
    if not file or not file.filename:
        return JSONResponse({"success": False, "error": "No file selected."}, status_code=400)
    raw = await file.read()
    if not raw:
        return JSONResponse({"success": False, "error": "Uploaded file is empty."}, status_code=400)
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", file.filename).strip("_") or "asset"
    path = f"{user['id']}/project-media/{uuid.uuid4()}_{safe_name}"
    content_type = file.content_type or "application/octet-stream"
    ext = safe_name.rsplit(".", 1)[-1].lower() if "." in safe_name else ""
    if content_type.startswith("video/") or ext in {"mp4", "mov", "webm"}:
        media_type = "video"
    elif ext in {"3dm", "stl", "obj", "step", "stp", "igs", "iges"}:
        media_type = "cad"
    else:
        media_type = "image"

    try:
        try:
            sb.upload_storage_file("portfolio-assets", path, raw, content_type)
            public_url = sb.get_public_url("portfolio-assets", path)
        except SupabaseError:
            sb.upload_storage_file("file-transfers", path, raw, content_type)
            public_url = sb.create_signed_url("file-transfers", path, expires_in=31536000)
        return JSONResponse({
            "success": True,
            "url": public_url,
            "type": media_type,
            "name": file.filename,
            "uploadedAt": datetime.utcnow().isoformat() + "Z",
        })
    except Exception as err:
        return JSONResponse({"success": False, "error": str(err)}, status_code=500)


@router.post("/projects/new")
async def create_project_submit(
    request: Request,
    title: str = Form(...),
    client: str = Form(...),
    designer: str = Form(""),
    source: str = Form("Direct"),
    source_ref: str = Form(""),
    brief: str = Form(""),
    orderDate: str = Form(""),
    deadlineDate: str = Form(""),
    revenue: str = Form("0"),
    revenueCurrency: str = Form("USD"),
    expense: str = Form("0"),
    expenseCurrency: str = Form("INR"),
    paymentStatus: str = Form("Unpaid"),
    paidAmount: str = Form("0"),
    receivingBankId: str = Form(""),
    tags_json: str = Form("[]"),
    images_json: str = Form("[]"),
    images_urls: str = Form(""),
    useEscrow: Optional[str] = Form(None),
    user: dict = Depends(require_user_or_redirect),
):
    try:
        try:
            raw_tags = json.loads(tags_json) if tags_json else []
        except Exception:
            raw_tags = [t.strip() for t in tags_json.split(",") if t.strip()]

        norm_source = normalize_project_source(source)
        all_tags = sync_source_tags(raw_tags, norm_source, source_ref)
        all_tags = sync_payment_tags(all_tags, norm_source, receivingBankId)

        order_id = get_next_gst_invoice_number(user["id"], orderDate or None)
        new_id = str(int(time.time() * 1000))
        images_list: List[Dict[str, Any]] = []
        if images_json:
            try:
                parsed_imgs = json.loads(images_json)
                if isinstance(parsed_imgs, list):
                    for item in parsed_imgs:
                        if isinstance(item, dict) and item.get("url"):
                            images_list.append(item)
                        elif isinstance(item, str) and item.strip():
                            images_list.append({"url": item.strip(), "type": "image"})
            except Exception:
                pass
        for u in re.split(r"[\n,]+", images_urls):
            if u.strip():
                images_list.append({"url": u.strip(), "type": "image"})

        payload = {
            "id": new_id,
            "title": title.strip(),
            "orderId": order_id,
            "client": client.strip(),
            "designer": designer.strip(),
            "revenue": revenue.strip() or "0",
            "revenueCurrency": revenueCurrency.strip() or "USD",
            "expense": expense.strip() or "0",
            "expenseCurrency": expenseCurrency.strip() or "INR",
            "orderDate": orderDate.strip() or datetime.now().strftime("%Y-%m-%d"),
            "deadlineDate": deadlineDate.strip(),
            "description": brief.strip(),
            "images": json.dumps(images_list) if images_list else "[]",
            "status": "In Progress",
            "paymentStatus": paymentStatus.strip() or "Unpaid",
            "paidAmount": paidAmount.strip() or "0",
            "payoutStatus": "PAID" if "[MANUAL_PAYMENT]" in brief else "PENDING",
            "useEscrow": useEscrow == "on",
            "source": norm_source,
            "source_ref": source_ref.strip() or None,
            "tags": all_tags,
            "createdAt": datetime.utcnow().isoformat() + "Z",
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

        return RedirectResponse(url=f"/projects/{new_id}", status_code=303)
    except Exception as exc:
        db = sb.read_db(user["id"])
        settings_row = db.get("settings") or {}
        return templates.TemplateResponse(
            request,
            "projects/new.html",
            {
                "user": user,
                "active_nav": "projects",
                "clients": db.get("clients") or [],
                "designers": db.get("designers") or [],
                "currencies": GLOBAL_CURRENCIES,
                "preset_skills": PRESET_SKILLS,
                "receiving_accounts": extract_receiving_accounts(settings_row),
                "today_iso": datetime.now().strftime("%Y-%m-%d"),
                "error": str(exc),
                **_common_chrome(db),
            },
            status_code=400,
        )


_RECEIPT_CANDIDATE_MODELS = [
    "gemini-2.5-flash",
    "gemini-2.0-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash",
]
_RECEIPT_MIME_MAP = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "gif": "image/gif",
    "pdf": "application/pdf",
}
_RECEIPT_ALLOWED_EXTS = set(_RECEIPT_MIME_MAP.keys())
_RECEIPT_MAX_BYTES = 15 * 1024 * 1024


def _parse_manual_payment_block(desc: str) -> Optional[Dict[str, str]]:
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
    return info or None


def _strip_metadata_blocks(desc: str) -> str:
    if not desc:
        return ""
    out_lines: List[str] = []
    skip_block = False
    for line in desc.splitlines():
        trimmed = line.strip()
        if trimmed.startswith("[MANUAL_PAYMENT]") or trimmed.startswith("[FEEDBACK]"):
            skip_block = True
            continue
        if trimmed.startswith("[ESCROW]"):
            continue
        if skip_block:
            if trimmed.startswith("[") and trimmed.endswith("]"):
                skip_block = False
                out_lines.append(line)
            continue
        out_lines.append(line)
    return "\n".join(out_lines).strip()


def _upsert_manual_payment_block(desc: str, block: str) -> str:
    cleaned = _strip_metadata_blocks(desc)
    # Preserve [FEEDBACK] / [ESCROW] blocks if present
    preserved: List[str] = []
    in_keep = False
    for line in (desc or "").splitlines():
        trimmed = line.strip()
        if trimmed.startswith("[FEEDBACK]") or trimmed.startswith("[ESCROW]"):
            in_keep = True
            preserved.append(line)
        elif trimmed.startswith("[MANUAL_PAYMENT]"):
            in_keep = False
        elif in_keep:
            if trimmed.startswith("[") and not (trimmed.startswith("[FEEDBACK]") or trimmed.startswith("[ESCROW]")):
                in_keep = False
            else:
                preserved.append(line)
    parts = [p for p in [cleaned, "\n".join(preserved).strip(), block.strip()] if p]
    return "\n\n".join(parts)


def _compute_deadline_info(deadline_str: Optional[str], is_done: bool, is_cancelled: bool) -> Optional[Dict[str, str]]:
    if not deadline_str or is_done or is_cancelled:
        return None
    dt = parse_project_date(deadline_str)
    if not dt:
        return None
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    target = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    diff_days = (target - today).days
    if diff_days < 0:
        return {"text": f"{abs(diff_days)}d overdue", "cls": "bg-red-500/15 border-red-500/35 text-red-300"}
    if diff_days == 0:
        return {"text": "Due today", "cls": "bg-[#F59E0B]/15 border-[#F59E0B]/35 text-[#F59E0B]"}
    if diff_days <= 3:
        return {"text": f"{diff_days}d left", "cls": "bg-amber-500/15 border-amber-500/30 text-amber-300"}
    return {"text": f"{diff_days}d left", "cls": "bg-[#2DD4BF]/10 border-[#2DD4BF]/25 text-[#2DD4BF]"}


def _scan_receipt_bytes(raw: bytes, mime_type: str) -> Dict[str, Any]:
    if not settings.GEMINI_API_KEY:
        return {
            "ok": False,
            "error": "AI receipt scanner is not configured. Please enter details manually below.",
            "data": None,
        }
    prompt = (
        "Extract the following manual payment details from the attached receipt image or PDF. "
        "Respond strictly in JSON format with no markdown formatting or backticks. "
        "Use these exact keys:\n"
        "- platform: The bank name or payment app (e.g. Kotak811, GPay, PhonePe, Paytm, Wise, PayPal, Chase, Wire Transfer).\n"
        "- bankAccount: The sender/payer bank account debited from (e.g. 'Kotak Mahindra Bank ****1234', 'HDFC Bank XX5678', 'SBI ****8910', look under 'Debited from', 'Paid from', 'From', or 'Source Account'). Include last 4 digits if shown.\n"
        "- transactionId: The unique transaction ID, UTR, or reference number.\n"
        "- recipientName: The name of the person or business that received the money.\n"
        "- date: The date of the transaction in YYYY-MM-DD format.\n"
        "- time: The time of the transaction in HH:MM (24-hour) format.\n"
        "- amountPaid: The exact numeric amount paid (omit currency symbols and commas, just the number).\n"
        "If you cannot find a specific field, leave it as an empty string."
    )
    body = {
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {
                        "inline_data": {
                            "mime_type": mime_type or "image/jpeg",
                            "data": base64.b64encode(raw).decode("ascii"),
                        }
                    },
                ]
            }
        ],
        "generationConfig": {"temperature": 0.1},
    }
    last_err = ""
    for model_name in _RECEIPT_CANDIDATE_MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={settings.GEMINI_API_KEY}"
        for attempt in range(2):
            try:
                resp = requests.post(url, json=body, timeout=30)
                if resp.status_code in (429, 503):
                    last_err = f"{model_name} busy ({resp.status_code})"
                    time.sleep(0.5 * (attempt + 1))
                    continue
                if not resp.ok:
                    last_err = f"{model_name} HTTP {resp.status_code}"
                    break
                payload = resp.json()
                txt = (
                    ((payload.get("candidates") or [{}])[0].get("content") or {})
                    .get("parts", [{}])[0]
                    .get("text", "")
                    .strip()
                )
                if not txt:
                    last_err = f"Empty response from {model_name}"
                    break
                cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt, flags=re.I).strip()
                try:
                    parsed = json.loads(cleaned)
                except Exception:
                    m = re.search(r"\{[\s\S]*\}", cleaned)
                    if not m:
                        last_err = "Invalid JSON from AI"
                        break
                    parsed = json.loads(m.group(0))
                if not isinstance(parsed, dict):
                    last_err = "Unexpected AI format"
                    break
                amt_clean = str(parsed.get("amountPaid") or "").replace(",", "").strip()
                amt_m = re.search(r"\d+(?:\.\d{1,2})?", amt_clean)
                return {
                    "ok": True,
                    "model": model_name,
                    "data": {
                        "platform": str(parsed.get("platform") or "").strip(),
                        "bankAccount": str(parsed.get("bankAccount") or "").strip(),
                        "transactionId": str(parsed.get("transactionId") or "").strip(),
                        "recipientName": str(parsed.get("recipientName") or "").strip(),
                        "date": str(parsed.get("date") or "").strip(),
                        "time": str(parsed.get("time") or "").strip(),
                        "amountPaid": amt_m.group(0) if amt_m else "",
                    },
                }
            except Exception as exc:
                last_err = str(exc)
                break
    return {
        "ok": False,
        "error": f"AI scanner is currently unavailable ({last_err or 'busy'}). Please enter details manually.",
        "data": None,
    }


def _store_project_file(user_id: str, folder: str, filename: str, raw: bytes, content_type: str) -> str:
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", filename).strip("_") or "file"
    path = f"{user_id}/{folder}/{uuid.uuid4()}_{safe_name}"
    try:
        sb.upload_storage_file("portfolio-assets", path, raw, content_type)
        return sb.get_public_url("portfolio-assets", path)
    except SupabaseError:
        sb.upload_storage_file("file-transfers", path, raw, content_type)
        return sb.create_signed_url("file-transfers", path, expires_in=31536000)


@router.get("/projects/{project_id}")
async def project_detail_page(
    request: Request,
    project_id: str,
    tab: str = "overview",
    saved: str = "",
    error: str = "",
    user: dict = Depends(require_user_or_redirect),
):
    db = sb.read_db(user["id"])
    projects = db.get("projects") or []
    clients = db.get("clients") or []
    designers = db.get("designers") or []
    project = next((p for p in projects if str(p.get("id")) == str(project_id)), None)

    if not project:
        return templates.TemplateResponse(
            request,
            "projects/detail.html",
            {"user": user, "active_nav": "projects", "project": None, **_common_chrome(db)},
            status_code=404,
        )

    client_obj = next((c for c in clients if project.get("client") in {c.get("name"), c.get("companyName")}), None)
    designer_name = str(project.get("designer") or "").strip()
    designer_obj = next(
        (d for d in designers if designer_name and (d.get("fullName") or d.get("name") or "").strip().lower() == designer_name.lower()),
        None,
    )
    assets = _parse_images(project.get("images"))
    rates = get_live_rates()
    rev_curr_code = _normalize_currency_code(project.get("revenueCurrency"), "USD")
    exp_curr_code = _normalize_currency_code(project.get("expenseCurrency"), "INR")
    rev_num = parse_numeric_amount(project.get("revenue"))
    raw_paid_num = parse_numeric_amount(project.get("paidAmount"))
    is_client_paid = str(project.get("paymentStatus") or "").strip().lower() == "paid"
    paid_num = rev_num if (is_client_paid and raw_paid_num <= 0 and rev_num > 0) else raw_paid_num
    balance_due = max(0.0, rev_num - paid_num)
    pay_pct = 100 if (is_client_paid and rev_num > 0) else (min(100, round((paid_num / rev_num) * 100)) if rev_num > 0 else 0)
    rev_sym = get_currency_symbol(rev_curr_code)
    exp_sym = get_currency_symbol(exp_curr_code)
    exp_num = get_effective_expense(project)
    rev_usd = convert_currency(rev_num, rev_curr_code, "USD", rates, "USD")
    exp_usd = convert_currency(exp_num, exp_curr_code, "USD", rates, "USD")
    net_margin_usd = rev_usd - exp_usd
    inr_rate = float(rates.get("INR") or 83.5)

    raw_desc = str(project.get("description") or project.get("brief") or "")
    clean_desc = _strip_metadata_blocks(raw_desc)
    manual_payment = _parse_manual_payment_block(raw_desc)
    if manual_payment:
        amt_mp = parse_numeric_amount(manual_payment.get("Amount Paid", "0"))
        manual_payment["_amount_display"] = (
            f"{exp_sym}{int(amt_mp):,}" if amt_mp == int(amt_mp) else f"{exp_sym}{amt_mp:,.2f}"
        )

    is_cancelled = is_project_cancelled(project)
    is_completed = is_project_completed(project)
    is_paid_out = is_project_paid_out(project)
    deadline_info = _compute_deadline_info(project.get("deadlineDate"), is_completed, is_cancelled)

    raw_tags = project.get("tags") or []
    display_tags = [
        t for t in raw_tags
        if isinstance(t, str) and not t.startswith(("SOURCE:", "REF:", "PAYMODE:", "BANKID:", "STATUS:"))
    ]

    saved_messages = {
        "1": "Project updated successfully.",
        "receipt": "Payment details saved and designer payout marked as PAID.",
        "asset": "File uploaded to project gallery.",
        "asset_deleted": "Asset removed from project gallery.",
        "complete": "Project marked as completed.",
    }
    saved_message = saved_messages.get(saved, "")

    whatsapp_client = re.sub(r"\D+", "", str((client_obj or {}).get("phone") or (client_obj or {}).get("mobile") or ""))
    whatsapp_designer = re.sub(r"\D+", "", str((designer_obj or {}).get("mobile") or ""))

    today_str = datetime.now().strftime("%Y-%m-%d")
    now_time_str = datetime.now().strftime("%H:%M")

    # Build quick-pick payout bank account options from Settings
    saved_bank_options: List[str] = []
    for acc in extract_receiving_accounts(db.get("settings") or {}):
        bname = str(acc.get("bankName") or acc.get("type") or acc.get("label") or "").strip()
        val = str(acc.get("value") or "").strip()
        digits = re.sub(r"\D+", "", val)
        if bname and digits and len(digits) >= 4:
            label = f"{bname} •••• {digits[-4:]}"
        elif bname and val and "@" in val:
            label = f"{bname} ({val})"
        elif bname:
            label = bname
        elif val:
            label = val
        else:
            continue
        if label not in saved_bank_options:
            saved_bank_options.append(label)

    return templates.TemplateResponse(
        request,
        "projects/detail.html",
        {
            "user": user,
            "active_nav": "projects",
            "project": project,
            "client": client_obj,
            "designer_obj": designer_obj,
            "whatsapp_client": whatsapp_client,
            "whatsapp_designer": whatsapp_designer,
            "assets": assets,
            "has_cad_asset": any(a.get("type") == "cad" for a in assets),
            "rev_num": rev_num,
            "paid_num": paid_num,
            "balance_due": balance_due,
            "pay_pct": pay_pct,
            "rev_sym": rev_sym,
            "exp_sym": exp_sym,
            "rev_curr_code": rev_curr_code,
            "exp_curr_code": exp_curr_code,
            "exp_num": exp_num,
            "net_margin_usd": net_margin_usd,
            "inr_rate": inr_rate,
            "clean_desc": clean_desc,
            "brief_data": _parse_structured_brief(clean_desc),
            "manual_payment": manual_payment,
            "saved_bank_options": saved_bank_options,
            "display_tags": display_tags,
            "invoice_no": get_invoice_number(project),
            "source_label": get_project_source(project),
            "source_ref": get_project_source_ref(project),
            "is_cancelled": is_cancelled,
            "is_completed": is_completed,
            "is_paid_out": is_paid_out,
            "deadline_info": deadline_info,
            "today_str": today_str,
            "now_time_str": now_time_str,
            "active_tab": tab if tab in {"overview", "financials", "gallery"} else "overview",
            "saved_banner": bool(saved_message),
            "saved_message": saved_message,
            "error_banner": error,
            **_common_chrome(db),
        },
    )


@router.post("/api/projects/{project_id}/parse-receipt")
async def parse_project_receipt_api(
    project_id: str,
    file: UploadFile = File(...),
    user: dict = Depends(require_user_or_redirect),
):
    rows = sb.select("projects", filters={"id": f"eq.{project_id}", "user_id": f"eq.{user['id']}"}, limit=1)
    if not rows:
        return JSONResponse({"success": False, "error": "Project not found."}, status_code=404)
    if not file or not file.filename:
        return JSONResponse({"success": False, "error": "No receipt file selected."}, status_code=400)

    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", file.filename).strip("_") or "receipt"
    ext = safe_name.rsplit(".", 1)[-1].lower() if "." in safe_name else ""
    if ext not in _RECEIPT_ALLOWED_EXTS:
        return JSONResponse(
            {"success": False, "error": "Please upload a JPG, PNG, WEBP, GIF, or PDF receipt."},
            status_code=400,
        )

    raw = await file.read()
    if not raw:
        return JSONResponse({"success": False, "error": "Uploaded receipt file is empty."}, status_code=400)
    if len(raw) > _RECEIPT_MAX_BYTES:
        return JSONResponse({"success": False, "error": "Receipt file exceeds 15 MB limit."}, status_code=400)

    mime_type = _RECEIPT_MIME_MAP.get(ext) or file.content_type or "application/octet-stream"
    scan = _scan_receipt_bytes(raw, mime_type)
    return JSONResponse({
        "success": True,
        "aiParsed": bool(scan.get("ok")),
        "model": scan.get("model") or "",
        "message": scan.get("error") or "Receipt scanned successfully! Review and confirm below.",
        "data": scan.get("data") or {},
    })


@router.post("/projects/{project_id}/manual-payment")
async def record_manual_payment_submit(
    project_id: str,
    platform: str = Form(""),
    bankAccount: str = Form(""),
    transactionId: str = Form(""),
    recipientName: str = Form(""),
    date: str = Form(""),
    time_val: str = Form("", alias="time"),
    amountPaid: str = Form(""),
    notes: str = Form(""),
    markCompleted: Optional[str] = Form(None),
    user: dict = Depends(require_user_or_redirect),
):
    rows = sb.select("projects", filters={"id": f"eq.{project_id}", "user_id": f"eq.{user['id']}"}, limit=1)
    if not rows:
        return RedirectResponse(url="/projects", status_code=303)
    proj = rows[0]

    clean_platform = platform.strip()
    clean_txn = transactionId.strip()
    clean_amount = amountPaid.strip()
    if not clean_platform or not clean_txn or not clean_amount:
        return RedirectResponse(
            url=f"/projects/{project_id}?tab=financials&error=Platform,+Transaction+ID,+and+Amount+Paid+are+required.",
            status_code=303,
        )

    lines = [
        "[MANUAL_PAYMENT]",
        f"Platform: {clean_platform}",
    ]
    if bankAccount.strip():
        lines.append(f"Bank Account: {bankAccount.strip()}")
    lines.extend([
        f"Transaction ID: {clean_txn}",
        f"Recipient Name: {recipientName.strip() or proj.get('designer') or ''}",
        f"Date: {date.strip() or datetime.now().strftime('%Y-%m-%d')}",
        f"Time: {time_val.strip() or datetime.now().strftime('%H:%M')}",
        f"Amount Paid: {clean_amount}",
    ])
    if notes.strip():
        lines.append(f"Notes: {notes.strip()}")

    new_desc = _upsert_manual_payment_block(str(proj.get("description") or ""), "\n".join(lines))
    payload: Dict[str, Any] = {
        "description": new_desc,
        "payoutStatus": "PAID",
        "updatedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }

    parsed_paid = parse_numeric_amount(clean_amount)
    existing_exp = parse_numeric_amount(proj.get("expense"))
    if existing_exp <= 0 and parsed_paid > 0:
        payload["expense"] = str(int(parsed_paid) if parsed_paid == int(parsed_paid) else round(parsed_paid, 2))

    if markCompleted:
        payload["status"] = "Completed"

    sb.update("projects", payload, filters={"id": f"eq.{project_id}", "user_id": f"eq.{user['id']}"})
    return RedirectResponse(url=f"/projects/{project_id}?tab=financials&saved=receipt", status_code=303)


@router.post("/projects/{project_id}/upload-asset")
async def upload_project_asset_submit(
    request: Request,
    project_id: str,
    file: UploadFile = File(...),
    user: dict = Depends(require_user_or_redirect),
):
    wants_json = "application/json" in (request.headers.get("accept") or "").lower()
    rows = sb.select("projects", filters={"id": f"eq.{project_id}", "user_id": f"eq.{user['id']}"}, limit=1)
    if not rows:
        if wants_json:
            return JSONResponse({"success": False, "error": "Project not found."}, status_code=404)
        return RedirectResponse(url="/projects", status_code=303)
    proj = rows[0]
    if not file or not file.filename:
        if wants_json:
            return JSONResponse({"success": False, "error": "No file selected."}, status_code=400)
        return RedirectResponse(url=f"/projects/{project_id}?tab=gallery&error=No+file+selected.", status_code=303)

    raw = await file.read()
    if not raw:
        if wants_json:
            return JSONResponse({"success": False, "error": "File is empty."}, status_code=400)
        return RedirectResponse(url=f"/projects/{project_id}?tab=gallery&error=File+is+empty.", status_code=303)
    if len(raw) > 25 * 1024 * 1024:
        if wants_json:
            return JSONResponse({"success": False, "error": "File exceeds 25MB limit."}, status_code=400)
        return RedirectResponse(url=f"/projects/{project_id}?tab=gallery&error=File+exceeds+25MB+limit.", status_code=303)

    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    content_type = file.content_type or "application/octet-stream"
    if content_type.startswith("video/") or ext in {"mp4", "mov", "webm"}:
        media_type = "video"
    elif ext in {"3dm", "stl", "obj", "step", "stp", "igs", "iges", "dxf"}:
        media_type = "cad"
    elif ext in {"pdf", "zip"}:
        media_type = "document"
    else:
        media_type = "image"

    try:
        url = _store_project_file(user["id"], f"project-media/{project_id}", file.filename, raw, content_type)
    except Exception as exc:
        if wants_json:
            return JSONResponse({"success": False, "error": str(exc)[:200]}, status_code=500)
        return RedirectResponse(url=f"/projects/{project_id}?tab=gallery&error={str(exc)[:120]}", status_code=303)

    new_asset = {
        "url": url,
        "type": media_type,
        "name": file.filename,
        "uploadedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    assets = _parse_images(proj.get("images"))
    assets.append(new_asset)
    sb.update(
        "projects",
        {"images": assets, "updatedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")},
        filters={"id": f"eq.{project_id}", "user_id": f"eq.{user['id']}"},
    )
    if wants_json:
        return JSONResponse({"success": True, "asset": new_asset, "assets": assets})
    return RedirectResponse(url=f"/projects/{project_id}?tab=gallery&saved=asset", status_code=303)


@router.post("/projects/{project_id}/delete-asset")
async def delete_project_asset_submit(
    request: Request,
    project_id: str,
    url: str = Form(...),
    user: dict = Depends(require_user_or_redirect),
):
    wants_json = "application/json" in (request.headers.get("accept") or "").lower()
    rows = sb.select("projects", filters={"id": f"eq.{project_id}", "user_id": f"eq.{user['id']}"}, limit=1)
    if not rows:
        if wants_json:
            return JSONResponse({"success": False, "error": "Project not found."}, status_code=404)
        return RedirectResponse(url="/projects", status_code=303)
    proj = rows[0]
    assets = [a for a in _parse_images(proj.get("images")) if a.get("url") != url]
    sb.update(
        "projects",
        {"images": assets, "updatedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")},
        filters={"id": f"eq.{project_id}", "user_id": f"eq.{user['id']}"},
    )
    if wants_json:
        return JSONResponse({"success": True, "assets": assets})
    return RedirectResponse(url=f"/projects/{project_id}?tab=gallery&saved=asset_deleted", status_code=303)


@router.post("/projects/{project_id}/complete")
async def mark_project_complete(
    project_id: str,
    paymentStatus: str = Form("Paid"),
    payoutStatus: str = Form("PAID"),
    user: dict = Depends(require_user_or_redirect),
):
    rows = sb.select("projects", filters={"id": f"eq.{project_id}", "user_id": f"eq.{user['id']}"}, limit=1)
    if not rows:
        return RedirectResponse(url="/projects", status_code=303)
    proj = rows[0]
    payload: Dict[str, Any] = {
        "status": "Completed",
        "paymentStatus": paymentStatus,
        "payoutStatus": payoutStatus,
        "updatedAt": datetime.utcnow().isoformat() + "Z",
    }
    if paymentStatus.lower() == "paid":
        payload["paidAmount"] = proj.get("revenue") or proj.get("paidAmount") or "0"
    sb.update("projects", payload, filters={"id": f"eq.{project_id}", "user_id": f"eq.{user['id']}"})
    return RedirectResponse(url=f"/projects/{project_id}?saved=complete", status_code=303)


@router.post("/projects/{project_id}/delete")
async def delete_project_submit(project_id: str, user: dict = Depends(require_user_or_redirect)):
    sb.delete("projects", filters={"id": f"eq.{project_id}", "user_id": f"eq.{user['id']}"})
    return RedirectResponse(url="/projects", status_code=303)


@router.get("/projects/{project_id}/edit")
async def edit_project_page(
    request: Request,
    project_id: str,
    error: str = "",
    user: dict = Depends(require_user_or_redirect),
):
    db = sb.read_db(user["id"])
    projects = db.get("projects") or []
    clients = list(db.get("clients") or [])
    designers = list(db.get("designers") or [])
    settings_row = db.get("settings") or {}

    project = next((p for p in projects if str(p.get("id")) == str(project_id)), None)
    if not project:
        return templates.TemplateResponse(
            request,
            "projects/edit.html",
            {"user": user, "active_nav": "projects", "project": None, **_common_chrome(db)},
            status_code=404,
        )

    existing_clients = {(c.get("companyName") or c.get("name") or "").strip().lower() for c in clients}
    for p in projects:
        pc = str(p.get("client") or "").strip()
        if pc and pc.lower() not in existing_clients:
            existing_clients.add(pc.lower())
            clients.append({"id": f"proj-{pc}", "name": pc, "companyName": pc})

    existing_designers = {(d.get("fullName") or d.get("name") or "").strip().lower() for d in designers}
    for p in projects:
        pd = str(p.get("designer") or "").strip()
        if pd and pd.lower() not in existing_designers:
            existing_designers.add(pd.lower())
            designers.append({"id": f"proj-{pd}", "fullName": pd, "specialty": "CAD Designer"})

    pay_mode, bank_id = extract_project_payment_prefs(project)
    raw_tags = project.get("tags") or []
    display_tags = [
        t for t in raw_tags
        if isinstance(t, str) and not t.startswith(("SOURCE:", "REF:", "PAYMODE:", "BANKID:", "STATUS:"))
    ]

    return templates.TemplateResponse(
        request,
        "projects/edit.html",
        {
            "user": user,
            "active_nav": "projects",
            "project": project,
            "clients": clients,
            "designers": designers,
            "currencies": GLOBAL_CURRENCIES,
            "receiving_accounts": extract_receiving_accounts(settings_row),
            "receiving_bank_id": bank_id or "",
            "payment_mode": pay_mode or "",
            "source_val": get_project_source(project),
            "source_ref_val": get_project_source_ref(project) or "",
            "rev_curr": _normalize_currency_code(project.get("revenueCurrency"), "USD"),
            "exp_curr": _normalize_currency_code(project.get("expenseCurrency"), "INR"),
            "order_date": str(project.get("orderDate") or "")[:10],
            "deadline_date": str(project.get("deadlineDate") or "")[:10],
            "brief_val": project.get("description") or project.get("brief") or "",
            "tags_csv": ", ".join(display_tags),
            "assets": _parse_images(project.get("images")),
            "error_banner": error,
            **_common_chrome(db),
        },
    )


@router.post("/projects/{project_id}/edit")
async def update_project_submit(
    project_id: str,
    title: str = Form(...),
    orderId: str = Form(""),
    client: str = Form(""),
    designer: str = Form(""),
    source: str = Form("Direct"),
    source_ref: str = Form(""),
    status: str = Form("In Progress"),
    revenue: str = Form("0"),
    revenueCurrency: str = Form("USD"),
    expense: str = Form("0"),
    expenseCurrency: str = Form("INR"),
    paymentStatus: str = Form("Unpaid"),
    payoutStatus: str = Form("PENDING"),
    paidAmount: str = Form("0"),
    receivingBankId: str = Form(""),
    orderDate: str = Form(""),
    deadlineDate: str = Form(""),
    brief: str = Form(""),
    tags_csv: str = Form(""),
    user: dict = Depends(require_user_or_redirect),
):
    try:
        rows = sb.select("projects", filters={"id": f"eq.{project_id}", "user_id": f"eq.{user['id']}"}, limit=1)
        if not rows:
            return RedirectResponse(url=f"/projects/{project_id}/edit?error=Project+not+found.", status_code=303)
        existing = rows[0]

        resolved_oid = existing.get("orderId") or orderId.strip()
        if not resolved_oid or not str(resolved_oid).startswith("MC/"):
            resolved_oid = get_next_gst_invoice_number(user["id"], orderDate or None)

        base_tags = [t.strip() for t in tags_csv.split(",") if t.strip()]
        norm_source = normalize_project_source(source)
        all_tags = sync_source_tags(base_tags, norm_source, source_ref)
        all_tags = sync_payment_tags(all_tags, norm_source, receivingBankId)

        resolved_payout = "PAID" if ("[MANUAL_PAYMENT]" in brief or payoutStatus.lower() == "paid") else (payoutStatus or "PENDING")

        payload = {
            "title": title.strip(),
            "orderId": resolved_oid,
            "client": client.strip(),
            "designer": designer.strip(),
            "status": status.strip() or existing.get("status") or "In Progress",
            "revenue": revenue.strip() or "0",
            "revenueCurrency": revenueCurrency.strip() or "USD",
            "expense": expense.strip() or "0",
            "expenseCurrency": expenseCurrency.strip() or "INR",
            "paymentStatus": paymentStatus.strip() or "Unpaid",
            "payoutStatus": resolved_payout,
            "paidAmount": paidAmount.strip() or "0",
            "orderDate": orderDate.strip(),
            "deadlineDate": deadlineDate.strip(),
            "description": brief,
            "source": norm_source,
            "source_ref": source_ref.strip() or None,
            "tags": all_tags,
            "updatedAt": datetime.utcnow().isoformat() + "Z",
        }

        try:
            updated = sb.update("projects", payload, filters={"id": f"eq.{project_id}", "user_id": f"eq.{user['id']}"})
        except SupabaseError as err:
            if "PGRST204" in str(err):
                payload.pop("source", None)
                payload.pop("source_ref", None)
                updated = sb.update("projects", payload, filters={"id": f"eq.{project_id}", "user_id": f"eq.{user['id']}"})
            else:
                raise

        if not updated:
            return RedirectResponse(url=f"/projects/{project_id}/edit?error=Failed+to+update+project.", status_code=303)
        return RedirectResponse(url=f"/projects/{project_id}?saved=1", status_code=303)
    except Exception as exc:
        return RedirectResponse(url=f"/projects/{project_id}/edit?error={str(exc)}", status_code=303)
