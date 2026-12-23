from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from app.auth import require_user_or_redirect
from app.config import BASE_DIR
from app.services.api_auth import (
    API_SCOPES,
    DEFAULT_API_SCOPES,
    VALID_SCOPE_IDS,
    generate_api_key,
    is_missing_table_error,
)
from app.services.context import build_shell_context, get_app_origin
from app.services.webhooks import (
    VALID_WEBHOOK_EVENTS,
    WEBHOOK_EVENTS,
    deliver_single_webhook,
    generate_webhook_secret,
    validate_webhook_url,
)
from app.supabase_client import SupabaseError, sb

router = APIRouter()
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

ENDPOINT_DOCS = [
    {"method": "GET", "path": "/me", "scope": "Any valid key", "desc": "Verify API key, workspace name, scopes & rate limit."},
    {"method": "GET", "path": "/summary", "scope": "summary:read", "desc": "KPI snapshot: active/completed/overdue orders, revenue by currency, unpaid balances."},
    {"method": "GET", "path": "/projects", "scope": "projects:read", "desc": "List orders (?status, ?client, ?designer, ?source, ?search, ?limit, ?offset)."},
    {"method": "POST", "path": "/projects", "scope": "projects:write", "desc": "Create order with automatic GST MC/YY-YY/XXXX invoice number."},
    {"method": "GET", "path": "/projects/{id}", "scope": "projects:read", "desc": "Retrieve a single project by ID."},
    {"method": "PATCH", "path": "/projects/{id}", "scope": "projects:write", "desc": "Update status, pricing, designer, deadline, payment status, or notes."},
    {"method": "DELETE", "path": "/projects/{id}", "scope": "projects:write", "desc": "Delete a project owned by this workspace."},
    {"method": "GET", "path": "/clients", "scope": "clients:read", "desc": "List or search client records."},
    {"method": "POST", "path": "/clients", "scope": "clients:write", "desc": "Create a new client."},
    {"method": "GET", "path": "/clients/{id}", "scope": "clients:read", "desc": "Retrieve a client by ID."},
    {"method": "PATCH", "path": "/clients/{id}", "scope": "clients:write", "desc": "Update client details."},
    {"method": "DELETE", "path": "/clients/{id}", "scope": "clients:write", "desc": "Delete a client."},
    {"method": "GET", "path": "/designers", "scope": "designers:read", "desc": "List or search team designers."},
    {"method": "POST", "path": "/designers", "scope": "designers:write", "desc": "Add a designer record."},
    {"method": "PATCH", "path": "/designers/{id}", "scope": "designers:write", "desc": "Update a designer record."},
    {"method": "GET", "path": "/invoices/{id}", "scope": "invoices:read", "desc": "Invoice JSON, or ?format=html for printable GST invoice HTML."},
    {"method": "GET", "path": "/webhooks", "scope": "webhooks:manage", "desc": "List webhook subscriptions."},
    {"method": "POST", "path": "/webhooks", "scope": "webhooks:manage", "desc": "Create webhook endpoint (returns signing secret once)."},
    {"method": "DELETE", "path": "/webhooks/{id}", "scope": "webhooks:manage", "desc": "Delete webhook subscription."},
    {"method": "POST", "path": "/mcp", "scope": "Scoped per tool", "desc": "MCP Server (JSON-RPC 2.0) for native AI agent tool calling."},
    {"method": "GET", "path": "/openapi.json", "scope": "Public", "desc": "OpenAPI 3.1 schema for Muse, ChatGPT Actions, LangChain & Postman."},
]


@router.get("/developers", response_class=HTMLResponse)
async def developers_page(
    request: Request,
    user: dict = Depends(require_user_or_redirect),
):
    ctx = build_shell_context(user, active_nav="developers")
    origin = get_app_origin(request)
    ctx.update(
        {
            "request": request,
            "origin": origin,
            "base_url": f"{origin}/api/v1",
            "mcp_url": f"{origin}/api/v1/mcp",
            "openapi_url": f"{origin}/api/v1/openapi.json",
            "api_scopes": API_SCOPES,
            "default_scopes": DEFAULT_API_SCOPES,
            "webhook_events": WEBHOOK_EVENTS,
            "endpoint_docs": ENDPOINT_DOCS,
        }
    )
    return templates.TemplateResponse(request, "developers.html", ctx)


# --- API Keys Management (Session Authenticated) ---


@router.get("/api/developer/keys")
async def dev_list_keys(user: dict = Depends(require_user_or_redirect)) -> JSONResponse:
    try:
        rows = sb.select("api_keys", filters={"user_id": f"eq.{user['id']}"}, order="created_at.desc")
        keys = [{k: v for k, v in r.items() if k != "key_hash"} for r in rows]
        return JSONResponse({"success": True, "keys": keys})
    except SupabaseError as err:
        if is_missing_table_error(err):
            return JSONResponse(
                {
                    "success": False,
                    "needsMigration": True,
                    "error": "Run add_api_automation_system.sql in Supabase SQL Editor first.",
                },
                status_code=503,
            )
        return JSONResponse({"success": False, "error": str(err)}, status_code=500)


@router.post("/api/developer/keys")
async def dev_create_key(
    request: Request,
    user: dict = Depends(require_user_or_redirect),
) -> JSONResponse:
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"success": False, "error": "Invalid JSON body."}, status_code=400)

    name = str(body.get("name") or "").strip()
    if not name:
        return JSONResponse({"success": False, "error": "Please provide a name for the API key."}, status_code=400)
    if len(name) > 80:
        return JSONResponse({"success": False, "error": "Key name must be 80 characters or fewer."}, status_code=400)

    raw_scopes = body.get("scopes")
    scopes: List[str] = (
        [s for s in raw_scopes if isinstance(s, str) and s in VALID_SCOPE_IDS]
        if isinstance(raw_scopes, list) and raw_scopes
        else list(DEFAULT_API_SCOPES)
    )
    if not scopes:
        return JSONResponse({"success": False, "error": "Select at least one permission scope."}, status_code=400)

    expires_at: Optional[str] = None
    try:
        days = int(body.get("expiresInDays") or 0)
        if days > 0:
            expires_at = (datetime.now(timezone.utc) + timedelta(days=min(days, 3650))).isoformat()
    except (ValueError, TypeError):
        pass

    raw_key, key_prefix, key_hash = generate_api_key()
    try:
        created = sb.insert(
            "api_keys",
            {
                "user_id": user["id"],
                "name": name,
                "key_prefix": key_prefix,
                "key_hash": key_hash,
                "scopes": scopes,
                "is_active": True,
                "expires_at": expires_at,
            },
        )
        safe_key = {k: v for k, v in created.items() if k != "key_hash"}
        return JSONResponse({"success": True, "key": safe_key, "rawKey": raw_key}, status_code=201)
    except SupabaseError as err:
        if is_missing_table_error(err):
            return JSONResponse(
                {
                    "success": False,
                    "needsMigration": True,
                    "error": "Run add_api_automation_system.sql in Supabase SQL Editor first.",
                },
                status_code=503,
            )
        return JSONResponse({"success": False, "error": str(err)}, status_code=500)


@router.patch("/api/developer/keys/{key_id}")
async def dev_update_key(
    key_id: str,
    request: Request,
    user: dict = Depends(require_user_or_redirect),
) -> JSONResponse:
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"success": False, "error": "Invalid JSON body."}, status_code=400)

    updates: Dict[str, Any] = {}
    if isinstance(body.get("is_active"), bool):
        updates["is_active"] = body["is_active"]
    if isinstance(body.get("name"), str) and body["name"].strip():
        updates["name"] = body["name"].strip()[:80]
    if not updates:
        return JSONResponse({"success": False, "error": "No valid updates provided."}, status_code=400)

    rows = sb.update("api_keys", updates, filters={"id": f"eq.{key_id}", "user_id": f"eq.{user['id']}"})
    if not rows:
        return JSONResponse({"success": False, "error": "API key not found."}, status_code=404)
    return JSONResponse({"success": True, "key": {k: v for k, v in rows[0].items() if k != "key_hash"}})


@router.delete("/api/developer/keys/{key_id}")
async def dev_delete_key(
    key_id: str,
    user: dict = Depends(require_user_or_redirect),
) -> JSONResponse:
    sb.delete("api_keys", filters={"id": f"eq.{key_id}", "user_id": f"eq.{user['id']}"})
    return JSONResponse({"success": True, "deleted": True})


# --- Webhooks Management (Session Authenticated) ---


@router.get("/api/developer/webhooks")
async def dev_list_webhooks(user: dict = Depends(require_user_or_redirect)) -> JSONResponse:
    try:
        rows = sb.select("webhook_subscriptions", filters={"user_id": f"eq.{user['id']}"}, order="created_at.desc")
        return JSONResponse({"success": True, "webhooks": [{k: v for k, v in r.items() if k != "secret"} for r in rows]})
    except SupabaseError as err:
        if is_missing_table_error(err):
            return JSONResponse({"success": False, "needsMigration": True, "error": "Run add_api_automation_system.sql first."}, status_code=503)
        return JSONResponse({"success": False, "error": str(err)}, status_code=500)


@router.post("/api/developer/webhooks")
async def dev_create_webhook(
    request: Request,
    user: dict = Depends(require_user_or_redirect),
) -> JSONResponse:
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"success": False, "error": "Invalid JSON body."}, status_code=400)

    name = str(body.get("name") or "").strip()
    if not name:
        return JSONResponse({"success": False, "error": "Webhook name is required."}, status_code=400)

    ok, normalized_url, url_err = validate_webhook_url(str(body.get("url") or ""))
    if not ok or not normalized_url:
        return JSONResponse({"success": False, "error": url_err or "Invalid URL."}, status_code=400)

    raw_events = body.get("events")
    events = (
        [e for e in raw_events if isinstance(e, str) and e in VALID_WEBHOOK_EVENTS]
        if isinstance(raw_events, list) and raw_events
        else ["project.created", "project.updated", "project.status_changed", "client.created"]
    )
    if not events:
        return JSONResponse({"success": False, "error": "Select at least one webhook event."}, status_code=400)

    secret = generate_webhook_secret()
    try:
        created = sb.insert(
            "webhook_subscriptions",
            {
                "user_id": user["id"],
                "name": name,
                "url": normalized_url,
                "secret": secret,
                "events": events,
                "is_active": True,
            },
        )
        return JSONResponse(
            {"success": True, "webhook": {k: v for k, v in created.items() if k != "secret"}, "secret": secret},
            status_code=201,
        )
    except SupabaseError as err:
        if is_missing_table_error(err):
            return JSONResponse({"success": False, "needsMigration": True, "error": "Run add_api_automation_system.sql first."}, status_code=503)
        return JSONResponse({"success": False, "error": str(err)}, status_code=500)


@router.post("/api/developer/webhooks/{webhook_id}")
async def dev_test_webhook(
    webhook_id: str,
    user: dict = Depends(require_user_or_redirect),
) -> JSONResponse:
    rows = sb.select("webhook_subscriptions", filters={"id": f"eq.{webhook_id}", "user_id": f"eq.{user['id']}"}, limit=1)
    if not rows:
        return JSONResponse({"success": False, "error": "Webhook not found."}, status_code=404)
    sub = rows[0]
    delivery = deliver_single_webhook(
        sub,
        "webhook.test",
        {"message": "Test event from Cadonce Automation API", "webhook_name": sub.get("name")},
    )
    try:
        sb.update(
            "webhook_subscriptions",
            {"last_triggered_at": datetime.now(timezone.utc).isoformat()},
            filters={"id": f"eq.{webhook_id}", "user_id": f"eq.{user['id']}"},
        )
    except Exception:
        pass
    return JSONResponse({"success": bool(delivery.get("ok")), "delivery": delivery})


@router.delete("/api/developer/webhooks/{webhook_id}")
async def dev_delete_webhook(
    webhook_id: str,
    user: dict = Depends(require_user_or_redirect),
) -> JSONResponse:
    sb.delete("webhook_subscriptions", filters={"id": f"eq.{webhook_id}", "user_id": f"eq.{user['id']}"})
    return JSONResponse({"success": True, "deleted": True})


# --- Request Logs ---


@router.get("/api/developer/logs")
async def dev_list_logs(user: dict = Depends(require_user_or_redirect)) -> JSONResponse:
    try:
        rows = sb.select(
            "api_request_logs",
            filters={"user_id": f"eq.{user['id']}"},
            order="created_at.desc",
            limit=100,
        )
        return JSONResponse({"success": True, "logs": rows})
    except SupabaseError as err:
        if is_missing_table_error(err):
            return JSONResponse({"success": False, "needsMigration": True, "error": "Run add_api_automation_system.sql first."}, status_code=503)
        return JSONResponse({"success": False, "error": str(err)}, status_code=500)
