import hashlib
import hmac
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from fastapi import Request
from fastapi.responses import JSONResponse, Response
from app.supabase_client import SupabaseError, sb

API_KEY_PREFIX = "cad_live_"

API_SCOPES: List[Dict[str, str]] = [
    {"id": "summary:read", "label": "Read Summary & KPIs", "description": "View order counts, revenue totals, and pending payouts"},
    {"id": "projects:read", "label": "Read Projects", "description": "List and inspect CAD projects & orders"},
    {"id": "projects:write", "label": "Write Projects", "description": "Create, update status/fields, and delete projects"},
    {"id": "clients:read", "label": "Read Clients", "description": "List and inspect client records"},
    {"id": "clients:write", "label": "Write Clients", "description": "Create, update, and delete clients"},
    {"id": "designers:read", "label": "Read Designers", "description": "List and inspect team designers"},
    {"id": "designers:write", "label": "Write Designers", "description": "Add and update designer records"},
    {"id": "invoices:read", "label": "Read Invoices", "description": "Fetch structured GST invoice data and HTML"},
    {"id": "webhooks:manage", "label": "Manage Webhooks", "description": "Create, list, and delete webhook subscriptions"},
]

DEFAULT_API_SCOPES: List[str] = [
    "summary:read",
    "projects:read",
    "projects:write",
    "clients:read",
    "clients:write",
    "designers:read",
    "invoices:read",
]

VALID_SCOPE_IDS = {s["id"] for s in API_SCOPES} | {"*"}

CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, PUT, PATCH, DELETE, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Authorization, X-API-Key, X-Cadonce-Signature",
    "Access-Control-Max-Age": "86400",
}

RATE_LIMIT_WINDOW_SEC = 60.0
RATE_LIMIT_MAX_REQUESTS = 120
_rate_lock = threading.Lock()
_rate_buckets: Dict[str, Tuple[int, float]] = {}


@dataclass
class ApiAuthContext:
    user_id: str
    key_id: str
    key_name: str
    key_prefix: str
    scopes: List[str]
    started_at: float
    rate_limit: int
    rate_remaining: int
    rate_reset_at: float


def with_cors(response: Response) -> Response:
    for k, v in CORS_HEADERS.items():
        response.headers[k] = v
    return response


def cors_preflight_response() -> Response:
    return with_cors(Response(status_code=204))


def api_success(
    data: Any,
    *,
    status_code: int = 200,
    meta: Optional[Dict[str, Any]] = None,
    auth: Optional[ApiAuthContext] = None,
) -> JSONResponse:
    payload: Dict[str, Any] = {"success": True, "data": data}
    if meta is not None:
        payload["meta"] = meta
    resp = JSONResponse(content=payload, status_code=status_code)
    if auth is not None:
        resp.headers["X-RateLimit-Limit"] = str(auth.rate_limit)
        resp.headers["X-RateLimit-Remaining"] = str(auth.rate_remaining)
        resp.headers["X-RateLimit-Reset"] = str(int(auth.rate_reset_at))
    return with_cors(resp)  # type: ignore[return-value]


def api_error(
    code: str,
    message: str,
    status_code: int = 400,
    details: Any = None,
) -> JSONResponse:
    err: Dict[str, Any] = {"code": code, "message": message}
    if details is not None:
        err["details"] = details
    return with_cors(JSONResponse(content={"success": False, "error": err}, status_code=status_code))  # type: ignore[return-value]


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.strip().encode("utf-8")).hexdigest()


def generate_api_key() -> Tuple[str, str, str]:
    entropy = secrets.token_urlsafe(24)
    raw_key = f"{API_KEY_PREFIX}{entropy}"
    key_prefix = raw_key[: len(API_KEY_PREFIX) + 8]
    key_hash = hash_api_key(raw_key)
    return raw_key, key_prefix, key_hash


def extract_api_key(request: Request) -> Optional[str]:
    auth_header = request.headers.get("authorization") or ""
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        if token:
            return token
    x_key = (request.headers.get("x-api-key") or "").strip()
    return x_key or None


def has_scope(scopes: List[str], required: str) -> bool:
    if "*" in scopes or required in scopes:
        return True
    if required.endswith(":read"):
        write_scope = required[:-5] + ":write"
        if write_scope in scopes:
            return True
    return False


def is_missing_table_error(err: Any) -> bool:
    msg = str(err or "").lower()
    return any(
        needle in msg
        for needle in ("pgrst205", "42p01", "does not exist", "could not find the table", "schema cache")
    )


def _check_rate_limit(key_id: str) -> Tuple[bool, int, int, float]:
    now = time.time()
    with _rate_lock:
        if len(_rate_buckets) > 5000:
            expired = [k for k, (_, reset) in _rate_buckets.items() if now >= reset]
            for k in expired:
                _rate_buckets.pop(k, None)

        entry = _rate_buckets.get(key_id)
        if not entry or now >= entry[1]:
            reset_at = now + RATE_LIMIT_WINDOW_SEC
            _rate_buckets[key_id] = (1, reset_at)
            return True, RATE_LIMIT_MAX_REQUESTS, RATE_LIMIT_MAX_REQUESTS - 1, reset_at

        count, reset_at = entry
        if count >= RATE_LIMIT_MAX_REQUESTS:
            return False, RATE_LIMIT_MAX_REQUESTS, 0, reset_at

        count += 1
        _rate_buckets[key_id] = (count, reset_at)
        return True, RATE_LIMIT_MAX_REQUESTS, max(0, RATE_LIMIT_MAX_REQUESTS - count), reset_at


def _parse_iso_ts(raw: Optional[str]) -> Optional[float]:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def _bump_key_usage_async(key_id: str, new_count: int) -> None:
    def _run() -> None:
        try:
            sb.update(
                "api_keys",
                {"last_used_at": datetime.now(timezone.utc).isoformat(), "request_count": new_count},
                filters={"id": f"eq.{key_id}"},
            )
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()


def log_api_request(auth: ApiAuthContext, request: Request, status_code: int) -> None:
    duration_ms = max(0, int((time.time() - auth.started_at) * 1000))
    ip_addr = (
        (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
        or request.headers.get("x-real-ip")
        or (request.client.host if request.client else None)
    )
    user_agent = (request.headers.get("user-agent") or "")[:255] or None
    path = request.url.path
    method = request.method

    def _run() -> None:
        try:
            sb.insert(
                "api_request_logs",
                {
                    "user_id": auth.user_id,
                    "api_key_id": auth.key_id,
                    "method": method,
                    "path": path,
                    "status_code": status_code,
                    "ip_address": ip_addr,
                    "user_agent": user_agent,
                    "duration_ms": duration_ms,
                },
            )
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()


def authenticate_api_request(
    request: Request,
    required_scope: Optional[str] = None,
) -> Tuple[Optional[ApiAuthContext], Optional[JSONResponse]]:
    started_at = time.time()
    raw_key = extract_api_key(request)
    if not raw_key:
        return None, api_error(
            "MISSING_API_KEY",
            f"Missing API key. Pass it via `Authorization: Bearer {API_KEY_PREFIX}...` or `X-API-Key`.",
            401,
        )

    if not raw_key.startswith(API_KEY_PREFIX):
        return None, api_error(
            "INVALID_API_KEY_FORMAT",
            f"Invalid API key format. Keys must start with `{API_KEY_PREFIX}`.",
            401,
        )

    key_hash = hash_api_key(raw_key)
    try:
        rows = sb.select("api_keys", filters={"key_hash": f"eq.{key_hash}"}, limit=1)
    except SupabaseError as err:
        if is_missing_table_error(err):
            return None, api_error(
                "API_NOT_INITIALIZED",
                "Run add_api_automation_system.sql in Supabase SQL Editor to enable the API system.",
                503,
            )
        return None, api_error("AUTH_LOOKUP_FAILED", "Unable to validate API key.", 500)

    if not rows:
        return None, api_error("INVALID_API_KEY", "The provided API key is invalid.", 401)

    record = rows[0]
    stored_hash = str(record.get("key_hash") or "")
    if not hmac.compare_digest(stored_hash, key_hash):
        return None, api_error("INVALID_API_KEY", "The provided API key is invalid.", 401)

    if not record.get("is_active") or record.get("revoked_at"):
        return None, api_error("API_KEY_REVOKED", "This API key has been paused or revoked.", 401)

    exp_ts = _parse_iso_ts(record.get("expires_at"))
    if exp_ts is not None and exp_ts <= time.time():
        return None, api_error("API_KEY_EXPIRED", "This API key has expired. Create a new key in /developers.", 401)

    key_id = str(record["id"])
    allowed, limit, remaining, reset_at = _check_rate_limit(key_id)
    if not allowed:
        resp = api_error(
            "RATE_LIMITED",
            f"Rate limit exceeded ({limit} requests/minute). Please retry after reset.",
            429,
        )
        resp.headers["X-RateLimit-Limit"] = str(limit)
        resp.headers["X-RateLimit-Remaining"] = "0"
        resp.headers["X-RateLimit-Reset"] = str(int(reset_at))
        return None, resp

    scopes = [str(s) for s in (record.get("scopes") or [])]
    if required_scope and not has_scope(scopes, required_scope):
        return None, api_error(
            "INSUFFICIENT_SCOPE",
            f"This API key is missing required scope: `{required_scope}`.",
            403,
        )

    new_count = int(record.get("request_count") or 0) + 1
    _bump_key_usage_async(key_id, new_count)

    ctx = ApiAuthContext(
        user_id=str(record["user_id"]),
        key_id=key_id,
        key_name=str(record.get("name") or ""),
        key_prefix=str(record.get("key_prefix") or ""),
        scopes=scopes,
        started_at=started_at,
        rate_limit=limit,
        rate_remaining=remaining,
        rate_reset_at=reset_at,
    )
    return ctx, None


def parse_pagination(request: Request, default_limit: int = 50, max_limit: int = 200) -> Tuple[int, int]:
    try:
        limit = int(request.query_params.get("limit") or default_limit)
    except ValueError:
        limit = default_limit
    try:
        offset = int(request.query_params.get("offset") or 0)
    except ValueError:
        offset = 0
    limit = max(1, min(limit, max_limit))
    offset = max(0, offset)
    return limit, offset
