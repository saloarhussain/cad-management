import base64
import html
import json
import re
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
import requests

from app.config import settings
from app.supabase_client import SupabaseError, sb

STORAGE_BUCKET = "portfolio-assets"
STORAGE_FALLBACK_BUCKET = "file-transfers"
_storage_lock = threading.Lock()

VALID_STATUSES = ("pending", "accepted", "declined")
NON_ORDER_SUBJECT_KEYWORDS = (
    "password",
    "verify your",
    "verification code",
    "newsletter",
    "digest",
    "promotional",
    "tips for",
    "how to",
    "withdrawal",
    "payout",
    "fund cleared",
    "review your experience",
    "leave a review",
    "security alert",
    "sign-in",
    "login",
    "two-factor",
    "2fa",
    "policy update",
    "terms of service",
    "weekly summary",
)
ORDER_SIGNAL_KEYWORDS = (
    "new order",
    "placed an order",
    "order received",
    "you received an order",
    "you've received a new order",
    "order started",
    "offer accepted",
    "started a contract",
    "new contract",
    "contract started",
    "you've been hired",
    "you have been hired",
    "hired you",
    "accepted your offer",
    "milestone funded",
    "new offer",
    "received an offer",
    "order #fo",
)


def _storage_path(user_id: str) -> str:
    safe_uid = re.sub(r"[^a-zA-Z0-9_-]", "", str(user_id or "default"))
    return f"incoming-orders/{safe_uid}.json"


def load_incoming_orders(user_id: str) -> List[Dict[str, Any]]:
    if not user_id:
        return []
    path = _storage_path(user_id)
    raw_bytes = None
    for bucket in (STORAGE_BUCKET, STORAGE_FALLBACK_BUCKET):
        try:
            raw_bytes = sb.download_storage_file(bucket, path)
            if raw_bytes:
                break
        except Exception:
            continue
    if not raw_bytes:
        return []
    try:
        data = json.loads(raw_bytes.decode("utf-8"))
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict) and x.get("id")]
    except Exception:
        pass
    return []


def save_incoming_orders(user_id: str, orders: List[Dict[str, Any]]) -> None:
    if not user_id:
        return
    path = _storage_path(user_id)
    # Cap stored history to latest 300 orders to keep JSON compact
    trimmed = sorted(
        orders,
        key=lambda o: str(o.get("created_at") or ""),
        reverse=True,
    )[:300]
    payload = json.dumps(trimmed, ensure_ascii=False, indent=2).encode("utf-8")
    last_err = None
    for bucket in (STORAGE_BUCKET, STORAGE_FALLBACK_BUCKET):
        try:
            sb.upload_storage_file(bucket, path, payload, content_type="application/json")
            return
        except Exception as exc:
            last_err = exc
            continue
    raise SupabaseError(f"Failed to save incoming orders: {last_err}")


def get_pending_incoming_count(user_id: str) -> int:
    try:
        return sum(1 for o in load_incoming_orders(user_id) if o.get("status") == "pending")
    except Exception:
        return 0


def get_incoming_order(user_id: str, incoming_id: str) -> Optional[Dict[str, Any]]:
    target = str(incoming_id or "").strip()
    for order in load_incoming_orders(user_id):
        if str(order.get("id")) == target:
            return order
    return None


def update_incoming_order(user_id: str, incoming_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    with _storage_lock:
        orders = load_incoming_orders(user_id)
        updated_item = None
        for idx, order in enumerate(orders):
            if str(order.get("id")) == str(incoming_id):
                merged = {**order, **updates, "updated_at": datetime.now(timezone.utc).isoformat()}
                orders[idx] = merged
                updated_item = merged
                break
        if updated_item is None:
            return None
        save_incoming_orders(user_id, orders)
        return updated_item


def _strip_html(raw_html: str) -> str:
    if not raw_html:
        return ""
    cleaned = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw_html, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"<br\s*/?>", "\n", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"</(p|div|tr|li|h[1-6])>", "\n", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n\s*\n+", "\n\n", cleaned)
    return cleaned.strip()


def _detect_platform(sender: str, subject: str, body: str) -> Optional[str]:
    hay = f"{sender}\n{subject}\n{body[:1200]}".lower()
    if "fiverr" in hay:
        return "Fiverr"
    if "upwork" in hay:
        return "Upwork"
    return None


def _looks_like_order_email(subject: str, body: str) -> bool:
    subj_l = (subject or "").lower()
    combined_l = f"{subj_l}\n{(body or '')[:2500].lower()}"
    if any(kw in subj_l for kw in NON_ORDER_SUBJECT_KEYWORDS):
        return False
    return any(kw in combined_l for kw in ORDER_SIGNAL_KEYWORDS)


def _extract_first_url(text: str, platform: str) -> str:
    urls = re.findall(r"https?://[^\s<>\"')]+", text or "")
    if platform == "Fiverr":
        for u in urls:
            if "fiverr.com" in u.lower() and any(k in u.lower() for k in ("order", "manage_orders", "users/")):
                return u.rstrip(".,);")
        for u in urls:
            if "fiverr.com" in u.lower():
                return u.rstrip(".,);")
    elif platform == "Upwork":
        for u in urls:
            if "upwork.com" in u.lower() and any(k in u.lower() for k in ("contract", "offer", "nx/wm", "messages")):
                return u.rstrip(".,);")
        for u in urls:
            if "upwork.com" in u.lower():
                return u.rstrip(".,);")
    return urls[0].rstrip(".,);") if urls else ""


def _regex_extract_order(platform: str, subject: str, body: str, sender: str = "") -> Dict[str, Any]:
    text = f"{subject}\n{body}"

    # Source reference (Fiverr FO number / Upwork contract ID)
    source_ref = ""
    fo_match = re.search(r"#?\b(FO[A-Z0-9]{6,16})\b", text, flags=re.IGNORECASE)
    if fo_match:
        source_ref = f"#{fo_match.group(1).upper()}"
    else:
        cid_match = re.search(r"(?:contract|order|offer)\s*(?:id|#|number|no\.?)?\s*[:#]?\s*(\d{6,14})", text, flags=re.IGNORECASE)
        if cid_match:
            source_ref = f"#{cid_match.group(1)}"

    # Amount & currency
    revenue = ""
    currency = "USD"
    curr_map = {"$": "USD", "USD": "USD", "€": "EUR", "EUR": "EUR", "£": "GBP", "GBP": "GBP", "₹": "INR", "INR": "INR"}
    amt_match = re.search(
        r"(?:price|total|amount|budget|fixed price|rate|for)\s*[:\-]?\s*(\$|€|£|₹|USD|EUR|GBP|INR)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)",
        text,
        flags=re.IGNORECASE,
    )
    if not amt_match:
        amt_match = re.search(r"(\$|€|£|₹)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)", text)
    if amt_match:
        token = amt_match.group(1).upper()
        currency = curr_map.get(token, "USD")
        revenue = amt_match.group(2).replace(",", "")

    # Client / buyer name
    client = ""
    client_patterns = [
        r"\b([A-Za-z0-9_.\-]{2,35})\s+(?:has placed an order|placed an order|sent you an offer|hired you|started a contract)",
        r"new order from\s+([A-Za-z0-9_. \-]{2,40}?)(?:\s*[,\n\r.]|\s+(?:for|on|with)\b|$)",
        r"contract with\s+([A-Za-z0-9_. \-]{2,40}?)(?:\s*[,\n\r.]|\s+(?:for|on|has)\b|$)",
        r"(?:buyer|client|ordered by|hired by)\s*[:\-]\s*([^\r\n.,|]{2,50}?)(?:\s+(?:has|placed|sent|hired|started)\b|\r|\n|$)",
    ]
    for pat in client_patterns:
        m = re.search(pat, text, flags=re.IGNORECASE)
        if m:
            cand = m.group(1).strip(" .:-|,")
            if cand and cand.lower() not in ("fiverr", "upwork", "you", "your"):
                client = cand
                break

    # Deadline
    deadline = ""
    dl_match = re.search(r"(?:due|deadline|delivery|deliver by)\s*(?:date|on|by)?\s*[:\-]?\s*(\d{4}-\d{2}-\d{2})", text, flags=re.IGNORECASE)
    if dl_match:
        deadline = dl_match.group(1)
    else:
        dl_text = re.search(
            r"(?:due|deadline|delivery|deliver by)\s*(?:date|on|by)?\s*[:\-]?\s*([A-Z][a-z]{2,8}\s+\d{1,2},?\s+\d{4})",
            text,
            flags=re.IGNORECASE,
        )
        if dl_text:
            for fmt in ("%b %d, %Y", "%b %d %Y", "%B %d, %Y", "%B %d %Y"):
                try:
                    deadline = datetime.strptime(dl_text.group(1), fmt).strftime("%Y-%m-%d")
                    break
                except ValueError:
                    continue

    # Title cleanup from subject
    title = (subject or "").strip()
    title = re.sub(r"^(re|fwd):\s*", "", title, flags=re.IGNORECASE).strip()
    title = re.sub(r"^(fiverr|upwork)\s*[:\-–|]\s*", "", title, flags=re.IGNORECASE).strip()
    if len(title) > 120:
        title = title[:117] + "..."
    if not title:
        title = f"{platform} Order {source_ref}".strip()

    order_url = _extract_first_url(body, platform)

    return {
        "platform": platform,
        "source_ref": source_ref,
        "title": title,
        "client": client,
        "revenue": revenue or "0",
        "revenueCurrency": currency,
        "deadlineDate": deadline,
        "order_url": order_url,
        "brief": (body or "")[:2000].strip(),
    }


def _gemini_enrich_order(subject: str, body: str, fallback: Dict[str, Any]) -> Dict[str, Any]:
    api_key = settings.GEMINI_API_KEY
    if not api_key:
        return fallback
    prompt = (
        "Extract marketplace freelance order fields from this email/text into strict JSON with keys: "
        "platform ('Fiverr' or 'Upwork' or 'Direct'), source_ref (order/contract ID string or ''), "
        "title (short project title), client (buyer/client name or ''), revenue (numeric string like '125' or '0'), "
        "revenueCurrency ('USD','EUR','GBP','INR',etc.), deadlineDate ('YYYY-MM-DD' or ''), "
        "brief (concise summary of requirements, max 400 chars). "
        "Respond with JSON only.\n\n"
        f"Subject: {subject}\n\nBody:\n{(body or '')[:3500]}"
    )
    try:
        resp = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={api_key}",
            json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
            },
            timeout=15,
        )
        if not resp.ok:
            return fallback
        data = resp.json()
        txt = (
            data.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "")
        )
        parsed = json.loads(txt) if txt else {}
        if not isinstance(parsed, dict):
            return fallback

        merged = dict(fallback)
        if parsed.get("platform") in ("Fiverr", "Upwork", "Direct"):
            merged["platform"] = parsed["platform"]
        for key in ("source_ref", "title", "client", "deadlineDate", "brief"):
            val = str(parsed.get(key) or "").strip()
            if val:
                merged[key] = val
        rev_val = re.sub(r"[^\d.]", "", str(parsed.get("revenue") or ""))
        if rev_val:
            try:
                if float(rev_val) > 0:
                    merged["revenue"] = rev_val
            except ValueError:
                pass
        curr_val = str(parsed.get("revenueCurrency") or "").strip().upper()
        if curr_val in ("USD", "EUR", "GBP", "INR", "AUD", "CAD", "AED", "SGD"):
            merged["revenueCurrency"] = curr_val
        return merged
    except Exception:
        return fallback


def parse_order_text(subject: str, body: str, sender: str = "", default_platform: str = "Fiverr") -> Dict[str, Any]:
    platform = _detect_platform(sender, subject, body) or default_platform
    if platform not in ("Fiverr", "Upwork", "Direct"):
        platform = "Fiverr"
    extracted = _regex_extract_order(platform, subject, body, sender)
    return _gemini_enrich_order(subject, body, extracted)


def _create_order_notification(user_id: str, order: Dict[str, Any]) -> Optional[str]:
    platform = order.get("platform") or "Marketplace"
    title = order.get("title") or "New Order"
    client = order.get("client") or "Client"
    curr = order.get("revenueCurrency") or "USD"
    curr_sym = {"USD": "$", "EUR": "€", "GBP": "£", "INR": "₹"}.get(curr, f"{curr} ")
    rev = order.get("revenue") or "0"
    ref = order.get("source_ref") or ""
    ref_part = f" • {ref}" if ref else ""
    try:
        rows = sb.insert(
            "notifications",
            {
                "user_id": user_id,
                "type": "marketplace_order",
                "title": f"New {platform} Order: {title[:70]}",
                "content": f"{platform}{ref_part} • {curr_sym}{rev} • {client} — View, modify, or accept",
                "link": f"/orders/incoming/{order['id']}",
                "is_read": False,
            },
        )
        if rows and isinstance(rows, list) and rows[0].get("id"):
            return str(rows[0]["id"])
    except Exception:
        pass
    return None


def mark_order_notification_read(user_id: str, order: Dict[str, Any]) -> None:
    notif_id = order.get("notification_id")
    if notif_id:
        try:
            sb.update(
                "notifications",
                {"is_read": True},
                filters={"id": f"eq.{notif_id}", "user_id": f"eq.{user_id}"},
            )
            return
        except Exception:
            pass
    try:
        sb.update(
            "notifications",
            {"is_read": True},
            filters={"link": f"eq./orders/incoming/{order.get('id')}", "user_id": f"eq.{user_id}"},
        )
    except Exception:
        pass


def create_incoming_order_draft(
    user_id: str,
    parsed: Dict[str, Any],
    *,
    email_id: str = "",
    email_subject: str = "",
    email_from: str = "",
    raw_snippet: str = "",
    origin: str = "manual",
) -> Tuple[Optional[Dict[str, Any]], bool]:
    """Save a new pending incoming order (with dedupe) and create its bell notification."""
    with _storage_lock:
        existing = load_incoming_orders(user_id)
        norm_ref = (parsed.get("source_ref") or "").strip().upper()
        norm_platform = (parsed.get("platform") or "Fiverr").strip()

        for item in existing:
            if email_id and item.get("email_id") == email_id:
                return item, False
            if (
                norm_ref
                and (item.get("platform") or "").strip().lower() == norm_platform.lower()
                and (item.get("source_ref") or "").strip().upper() == norm_ref
            ):
                return item, False

        incoming_id = f"ord_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
        now_iso = datetime.now(timezone.utc).isoformat()
        order: Dict[str, Any] = {
            "id": incoming_id,
            "user_id": user_id,
            "status": "pending",
            "origin": origin,
            "platform": norm_platform,
            "source_ref": parsed.get("source_ref") or "",
            "title": (parsed.get("title") or f"{norm_platform} Order").strip()[:160],
            "client": (parsed.get("client") or "").strip()[:120],
            "designer": "",
            "revenue": str(parsed.get("revenue") or "0").strip() or "0",
            "revenueCurrency": (parsed.get("revenueCurrency") or "USD").strip().upper() or "USD",
            "expense": "0",
            "expenseCurrency": "INR",
            "paymentStatus": "Unpaid",
            "paidAmount": "0",
            "orderDate": datetime.now().strftime("%Y-%m-%d"),
            "deadlineDate": (parsed.get("deadlineDate") or "").strip(),
            "brief": (parsed.get("brief") or "").strip(),
            "order_url": (parsed.get("order_url") or "").strip(),
            "images_urls": "",
            "email_id": email_id,
            "email_subject": email_subject,
            "email_from": email_from,
            "raw_snippet": (raw_snippet or "")[:4000],
            "notification_id": "",
            "created_project_id": "",
            "created_at": now_iso,
            "updated_at": now_iso,
        }
        notif_id = _create_order_notification(user_id, order)
        if notif_id:
            order["notification_id"] = notif_id
        existing.insert(0, order)
        save_incoming_orders(user_id, existing)
        return order, True


def _get_gmail_settings_and_token(user_id: str) -> Tuple[Dict[str, Any], Optional[str]]:
    rows = sb.select("settings", filters={"user_id": f"eq.{user_id}"}, limit=1)
    user_settings = rows[0] if rows else {}
    access_token = user_settings.get("gmailAccessToken")
    refresh_token = user_settings.get("gmailRefreshToken")
    expiry = user_settings.get("gmailTokenExpiry")
    client_id = user_settings.get("gmailClientId")
    client_secret = user_settings.get("gmailClientSecret")

    if not access_token:
        return user_settings, None
    now_ms = int(time.time() * 1000)
    if not expiry or now_ms <= int(expiry) - 300_000:
        return user_settings, access_token
    if not refresh_token or not client_id or not client_secret:
        return user_settings, None

    try:
        resp = requests.post(
            "https://oauth2.googleapis.com/token",
            data={
                "refresh_token": refresh_token,
                "client_id": client_id,
                "client_secret": client_secret,
                "grant_type": "refresh_token",
            },
            timeout=15,
        )
        tokens = resp.json() if resp.content else {}
        new_token = tokens.get("access_token")
        if not new_token:
            return user_settings, None
        expires_in = tokens.get("expires_in")
        sb.upsert(
            "settings",
            {
                "user_id": user_id,
                "gmailAccessToken": new_token,
                "gmailTokenExpiry": now_ms + int(expires_in) * 1000 if expires_in else None,
            },
            on_conflict="user_id",
        )
        return user_settings, new_token
    except Exception:
        return user_settings, None


def _extract_body_text(payload: Dict[str, Any]) -> str:
    text_parts: List[str] = []
    html_parts: List[str] = []

    def _decode(data: str) -> str:
        padded = data.replace("-", "+").replace("_", "/")
        padded += "=" * (-len(padded) % 4)
        try:
            return base64.b64decode(padded).decode("utf-8", errors="replace")
        except Exception:
            return ""

    def _walk(part: Dict[str, Any]) -> None:
        mime = (part.get("mimeType") or "").lower()
        body_data = (part.get("body") or {}).get("data")
        if mime == "text/plain" and body_data:
            text_parts.append(_decode(body_data))
        elif mime == "text/html" and body_data:
            html_parts.append(_decode(body_data))
        for sub in part.get("parts") or []:
            _walk(sub)

    _walk(payload)
    if text_parts:
        return "\n".join(text_parts).strip()
    if html_parts:
        return _strip_html("\n".join(html_parts))
    return ""


def sync_incoming_orders_from_gmail(user_id: str, max_results: int = 25) -> Dict[str, Any]:
    """Scan connected Gmail for new Fiverr & Upwork order emails and queue notifications."""
    _, token = _get_gmail_settings_and_token(user_id)
    if not token:
        return {
            "ok": False,
            "connected": False,
            "message": "Gmail is not connected yet. Connect Gmail in Settings → Email first.",
            "new_count": 0,
            "checked_count": 0,
        }

    headers = {"Authorization": f"Bearer {token}"}
    query = 'from:(fiverr.com OR upwork.com) newer_than:30d'
    try:
        list_resp = requests.get(
            "https://gmail.googleapis.com/gmail/v1/users/me/messages",
            headers=headers,
            params={"q": query, "maxResults": max_results},
            timeout=15,
        )
        if not list_resp.ok:
            return {
                "ok": False,
                "connected": True,
                "message": f"Gmail API error ({list_resp.status_code}). Try reconnecting Gmail.",
                "new_count": 0,
                "checked_count": 0,
            }
        messages = (list_resp.json() or {}).get("messages") or []
    except Exception as exc:
        return {
            "ok": False,
            "connected": True,
            "message": f"Failed to reach Gmail: {exc}",
            "new_count": 0,
            "checked_count": 0,
        }

    existing_orders = load_incoming_orders(user_id)
    known_email_ids = {str(o.get("email_id")) for o in existing_orders if o.get("email_id")}

    new_orders: List[Dict[str, Any]] = []
    checked = 0

    for ref in messages:
        msg_id = str(ref.get("id") or "")
        if not msg_id or msg_id in known_email_ids:
            continue
        checked += 1
        try:
            detail_resp = requests.get(
                f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{msg_id}",
                headers=headers,
                params={"format": "full"},
                timeout=15,
            )
            if not detail_resp.ok:
                continue
            detail = detail_resp.json() or {}
            payload = detail.get("payload") or {}
            hdrs = {
                str(h.get("name") or "").lower(): str(h.get("value") or "")
                for h in (payload.get("headers") or [])
            }
            subject = hdrs.get("subject", "")
            sender = hdrs.get("from", "")
            body_text = _extract_body_text(payload) or detail.get("snippet", "")

            platform = _detect_platform(sender, subject, body_text)
            if not platform:
                continue
            if not _looks_like_order_email(subject, body_text):
                continue

            parsed = parse_order_text(subject, body_text, sender=sender, default_platform=platform)
            created_order, is_new = create_incoming_order_draft(
                user_id,
                parsed,
                email_id=msg_id,
                email_subject=subject,
                email_from=sender,
                raw_snippet=body_text[:4000],
                origin="gmail",
            )
            if is_new and created_order:
                new_orders.append(created_order)
                known_email_ids.add(msg_id)
        except Exception:
            continue

    return {
        "ok": True,
        "connected": True,
        "new_count": len(new_orders),
        "checked_count": checked,
        "message": (
            f"Found {len(new_orders)} new marketplace order(s) and sent notifications."
            if new_orders
            else "All caught up — no new Fiverr or Upwork order emails found."
        ),
    }
