import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse
import requests
from app.supabase_client import sb

WEBHOOK_EVENTS: List[Dict[str, str]] = [
    {"id": "project.created", "label": "Project Created", "description": "Fired when a new CAD order is created"},
    {"id": "project.updated", "label": "Project Updated", "description": "Fired when any project field is updated"},
    {"id": "project.status_changed", "label": "Project Status Changed", "description": "Fired when a project status changes"},
    {"id": "project.deleted", "label": "Project Deleted", "description": "Fired when a project is deleted"},
    {"id": "client.created", "label": "Client Created", "description": "Fired when a new client is added"},
    {"id": "designer.created", "label": "Designer Created", "description": "Fired when a new designer is added"},
]

VALID_WEBHOOK_EVENTS = {e["id"] for e in WEBHOOK_EVENTS} | {"*"}


def generate_webhook_secret() -> str:
    return f"whsec_{secrets.token_hex(24)}"


def sign_webhook_payload(secret: str, body: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _is_production() -> bool:
    return bool(os.getenv("VERCEL") or os.getenv("ENV", "").lower() == "production")


def validate_webhook_url(raw_url: str) -> Tuple[bool, Optional[str], Optional[str]]:
    url_str = (raw_url or "").strip()
    if not url_str:
        return False, None, "Webhook URL is required."

    parsed = urlparse(url_str)
    if not parsed.scheme or not parsed.netloc:
        return False, None, "Invalid URL format."

    is_prod = _is_production()
    if is_prod and parsed.scheme != "https":
        return False, None, "Webhook URL must use HTTPS in production."
    if not is_prod and parsed.scheme not in {"http", "https"}:
        return False, None, "Webhook URL must use http:// or https://."

    hostname = (parsed.hostname or "").lower()
    if is_prod:
        if hostname in {"localhost", "0.0.0.0"} or hostname.endswith(".local") or hostname.endswith(".internal"):
            return False, None, "Private or loopback webhook destinations are not allowed."
        try:
            ip = ipaddress.ip_address(hostname)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                return False, None, "Private or loopback webhook IP destinations are not allowed."
        except ValueError:
            pass

    return True, url_str, None


def deliver_single_webhook(
    subscription: Dict[str, Any],
    event: str,
    data: Dict[str, Any],
) -> Dict[str, Any]:
    delivery_id = str(uuid.uuid4())
    timestamp = datetime.now(timezone.utc).isoformat()
    payload = {
        "id": delivery_id,
        "event": event,
        "timestamp": timestamp,
        "data": data,
    }
    body = json.dumps(payload, separators=(",", ":"), default=str)
    signature = sign_webhook_payload(str(subscription.get("secret") or ""), body)

    try:
        resp = requests.post(
            str(subscription["url"]),
            data=body.encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "User-Agent": "Cadonce-Webhooks/1.0",
                "X-Cadonce-Event": event,
                "X-Cadonce-Delivery": delivery_id,
                "X-Cadonce-Timestamp": timestamp,
                "X-Cadonce-Signature": signature,
            },
            timeout=5,
        )
        return {"ok": resp.ok, "status": resp.status_code}
    except requests.Timeout:
        return {"ok": False, "error": "Timeout after 5s"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def dispatch_webhook_event(user_id: str, event: str, data: Dict[str, Any]) -> None:
    """Fire webhook notifications in a background daemon thread."""

    def _run() -> None:
        try:
            subs = sb.select(
                "webhook_subscriptions",
                filters={"user_id": f"eq.{user_id}", "is_active": "eq.true"},
            )
            if not subs:
                return
            now_iso = datetime.now(timezone.utc).isoformat()
            for sub in subs:
                events = sub.get("events") or []
                if "*" not in events and event not in events:
                    continue
                deliver_single_webhook(sub, event, data)
                try:
                    sb.update(
                        "webhook_subscriptions",
                        {"last_triggered_at": now_iso},
                        filters={"id": f"eq.{sub['id']}"},
                    )
                except Exception:
                    pass
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()
