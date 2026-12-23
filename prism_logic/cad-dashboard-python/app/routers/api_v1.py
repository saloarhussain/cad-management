import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from app.services.api_auth import (
    api_error,
    api_success,
    authenticate_api_request,
    cors_preflight_response,
    has_scope,
    is_missing_table_error,
    log_api_request,
    parse_pagination,
    with_cors,
)
from app.services.context import get_app_origin
from app.services.currency import parse_numeric_amount
from app.services.dashboard import (
    get_effective_expense,
    is_project_cancelled,
    is_project_completed,
    is_project_paid_out,
    parse_project_date,
)
from app.services.invoice import (
    extract_project_payment_prefs,
    normalize_seller_org_settings,
    render_invoice_html,
    resolve_receiving_account,
)
from app.services.invoice_series import (
    get_next_gst_invoice_number,
    normalize_project_source,
    sync_payment_tags,
    sync_source_tags,
)
from app.services.webhooks import (
    VALID_WEBHOOK_EVENTS,
    dispatch_webhook_event,
    generate_webhook_secret,
    validate_webhook_url,
)
from app.supabase_client import SupabaseError, sb

router = APIRouter(prefix="/api/v1", tags=["Automation API v1"])

_SYMBOL_TO_ISO = {
    "$": "USD",
    "US$": "USD",
    "₹": "INR",
    "RS": "INR",
    "RS.": "INR",
    "€": "EUR",
    "£": "GBP",
    "¥": "JPY",
    "A$": "AUD",
    "C$": "CAD",
    "S$": "SGD",
    "NZ$": "NZD",
    "R$": "BRL",
}

PROJECT_UPDATE_FIELDS = {
    "title",
    "client",
    "designer",
    "revenue",
    "revenueCurrency",
    "expense",
    "expenseCurrency",
    "orderDate",
    "deadlineDate",
    "description",
    "cadFile",
    "images",
    "paymentStatus",
    "paidAmount",
    "payoutStatus",
    "status",
    "source",
    "source_ref",
    "tags",
    "cancellation_reason",
}

CLIENT_UPDATE_FIELDS = {
    "name",
    "companyName",
    "email",
    "mobile",
    "country",
    "website",
    "platform",
    "priority",
    "taxId",
    "address",
    "city",
    "state",
    "pincode",
}

DESIGNER_UPDATE_FIELDS = {
    "fullName",
    "specialty",
    "experience",
    "employmentType",
    "skills",
    "email",
    "mobile",
    "country",
    "performance",
}

MCP_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "get_workspace_summary",
        "description": "Get Cadonce KPIs: active/completed/overdue orders, revenue by currency, unpaid balances, and pending payouts.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "list_projects",
        "description": "List CAD projects/orders with optional filtering by status, client, designer, source, or search text.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "client": {"type": "string"},
                "designer": {"type": "string"},
                "source": {"type": "string"},
                "search": {"type": "string"},
                "limit": {"type": "number", "default": 25},
            },
        },
    },
    {
        "name": "get_project",
        "description": "Get full details for a single Cadonce project by ID.",
        "inputSchema": {
            "type": "object",
            "required": ["id"],
            "properties": {"id": {"type": "string"}},
        },
    },
    {
        "name": "create_project",
        "description": "Create a new CAD order/project in Cadonce with automatic sequential GST MC/YY-YY/XXXX invoice number.",
        "inputSchema": {
            "type": "object",
            "required": ["title"],
            "properties": {
                "title": {"type": "string"},
                "client": {"type": "string"},
                "designer": {"type": "string"},
                "source": {"type": "string", "enum": ["Direct", "Fiverr", "Upwork", "Other"]},
                "source_ref": {"type": "string"},
                "revenue": {"type": "string"},
                "revenueCurrency": {"type": "string", "default": "USD"},
                "expense": {"type": "string"},
                "expenseCurrency": {"type": "string", "default": "INR"},
                "orderDate": {"type": "string"},
                "deadlineDate": {"type": "string"},
                "description": {"type": "string"},
                "status": {"type": "string", "default": "High Priority"},
            },
        },
    },
    {
        "name": "update_project",
        "description": "Update an existing Cadonce project status, pricing, designer, deadline, payment status, or notes.",
        "inputSchema": {
            "type": "object",
            "required": ["id"],
            "properties": {
                "id": {"type": "string"},
                "status": {"type": "string"},
                "designer": {"type": "string"},
                "client": {"type": "string"},
                "revenue": {"type": "string"},
                "expense": {"type": "string"},
                "deadlineDate": {"type": "string"},
                "paymentStatus": {"type": "string"},
                "paidAmount": {"type": "string"},
                "payoutStatus": {"type": "string"},
                "description": {"type": "string"},
            },
        },
    },
    {
        "name": "list_clients",
        "description": "List or search clients in Cadonce.",
        "inputSchema": {
            "type": "object",
            "properties": {"search": {"type": "string"}, "limit": {"type": "number", "default": 25}},
        },
    },
    {
        "name": "create_client",
        "description": "Create a new client in Cadonce.",
        "inputSchema": {
            "type": "object",
            "required": ["name"],
            "properties": {
                "name": {"type": "string"},
                "companyName": {"type": "string"},
                "email": {"type": "string"},
                "mobile": {"type": "string"},
                "country": {"type": "string"},
                "platform": {"type": "string"},
            },
        },
    },
    {
        "name": "list_designers",
        "description": "List or search CAD designers in the workspace.",
        "inputSchema": {
            "type": "object",
            "properties": {"search": {"type": "string"}, "limit": {"type": "number", "default": 25}},
        },
    },
]


def _resolve_currency(raw: Any, fallback: str = "USD") -> str:
    s = str(raw or "").strip().upper()
    if not s:
        return fallback
    if s in _SYMBOL_TO_ISO:
        return _SYMBOL_TO_ISO[s]
    if len(s) == 3 and s.isalpha():
        return s
    return fallback


def _safe_search(raw: str) -> str:
    return re.sub(r"[%_,()]", "", raw.strip())


def _extract_tag(tags: Any, prefix: str) -> str:
    if isinstance(tags, list):
        for t in tags:
            if isinstance(t, str) and t.startswith(prefix):
                return t[len(prefix):].strip()
    return ""


async def _read_json(request: Request) -> Optional[Dict[str, Any]]:
    try:
        body = await request.json()
        return body if isinstance(body, dict) else None
    except Exception:
        return None


def _compute_summary(user_id: str) -> Dict[str, Any]:
    projects = sb.select("projects", filters={"user_id": f"eq.{user_id}"}, order="createdAt.desc")
    clients = sb.select("clients", filters={"user_id": f"eq.{user_id}"})
    designers = sb.select("designers", filters={"user_id": f"eq.{user_id}"})

    status_counts: Dict[str, int] = {}
    revenue_by_currency: Dict[str, float] = {}
    unpaid_by_currency: Dict[str, float] = {}
    expense_by_currency: Dict[str, float] = {}

    active_count = 0
    completed_count = 0
    cancelled_count = 0
    overdue_count = 0
    pending_payouts = 0
    now = datetime.now()

    for p in projects:
        status = str(p.get("status") or "Unknown")
        status_counts[status] = status_counts.get(status, 0) + 1

        if is_project_cancelled(p):
            cancelled_count += 1
            continue

        if is_project_completed(p):
            completed_count += 1
        else:
            active_count += 1
            dl = parse_project_date(p.get("deadlineDate"))
            if dl and dl < now:
                overdue_count += 1

        rev_curr = _resolve_currency(p.get("revenueCurrency"), "USD")
        rev = parse_numeric_amount(p.get("revenue"))
        paid = parse_numeric_amount(p.get("paidAmount"))
        revenue_by_currency[rev_curr] = round(revenue_by_currency.get(rev_curr, 0.0) + rev, 2)

        if str(p.get("paymentStatus") or "").lower() != "paid" and rev > 0:
            balance = max(0.0, rev - paid)
            if balance > 0:
                unpaid_by_currency[rev_curr] = round(unpaid_by_currency.get(rev_curr, 0.0) + balance, 2)

        exp_curr = _resolve_currency(p.get("expenseCurrency"), "INR")
        exp = get_effective_expense(p)
        expense_by_currency[exp_curr] = round(expense_by_currency.get(exp_curr, 0.0) + exp, 2)
        if not is_project_paid_out(p) and exp > 0:
            pending_payouts += 1

    recent = [
        {
            "id": p.get("id"),
            "orderId": p.get("orderId"),
            "title": p.get("title"),
            "status": p.get("status"),
            "client": p.get("client"),
            "designer": p.get("designer"),
            "revenue": parse_numeric_amount(p.get("revenue")),
            "revenueCurrency": _resolve_currency(p.get("revenueCurrency"), "USD"),
            "deadlineDate": p.get("deadlineDate"),
            "createdAt": p.get("createdAt"),
        }
        for p in projects[:5]
    ]

    return {
        "projects": {
            "total": len(projects),
            "active": active_count,
            "completed": completed_count,
            "cancelled": cancelled_count,
            "overdue": overdue_count,
            "pending_payouts": pending_payouts,
            "by_status": status_counts,
        },
        "financials": {
            "revenue_by_currency": revenue_by_currency,
            "unpaid_client_balance_by_currency": unpaid_by_currency,
            "expense_by_currency": expense_by_currency,
        },
        "counts": {
            "clients": len(clients),
            "designers": len(designers),
        },
        "recent_projects": recent,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def _create_project_record(user_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    title = str(body.get("title") or "").strip()
    if not title:
        raise ValueError("`title` is required.")

    source = normalize_project_source(body.get("source"))
    source_ref = str(body.get("source_ref") or "").strip()
    order_date = str(body.get("orderDate") or "").strip() or datetime.now().strftime("%Y-%m-%d")
    order_id = get_next_gst_invoice_number(user_id, order_date)

    raw_tags = body.get("tags") if isinstance(body.get("tags"), list) else []
    tags = sync_payment_tags(
        sync_source_tags(raw_tags, source, source_ref),
        str(body.get("paymentMode") or ""),
        str(body.get("receivingBankId") or ""),
    )

    payload: Dict[str, Any] = {
        "id": str(int(time.time() * 1000)),
        "user_id": user_id,
        "title": title,
        "orderId": order_id,
        "source": source,
        "source_ref": source_ref or None,
        "client": str(body["client"]).strip() if body.get("client") else None,
        "designer": str(body["designer"]).strip() if body.get("designer") else None,
        "revenue": str(body["revenue"]) if body.get("revenue") is not None else "0",
        "revenueCurrency": _resolve_currency(body.get("revenueCurrency"), "USD"),
        "expense": str(body["expense"]) if body.get("expense") is not None else "0",
        "expenseCurrency": _resolve_currency(body.get("expenseCurrency"), "INR"),
        "orderDate": order_date,
        "deadlineDate": str(body["deadlineDate"]).strip() if body.get("deadlineDate") else None,
        "description": body.get("description") if body.get("description") is not None else (body.get("brief") or ""),
        "cadFile": str(body["cadFile"]).strip() if body.get("cadFile") else None,
        "images": body.get("images") if isinstance(body.get("images"), list) else [],
        "paymentStatus": str(body.get("paymentStatus") or "Unpaid").strip(),
        "paidAmount": str(body["paidAmount"]) if body.get("paidAmount") is not None else "0",
        "payoutStatus": str(body.get("payoutStatus") or "PENDING").strip(),
        "status": str(body.get("status") or "High Priority").strip(),
        "tags": tags,
        "createdAt": datetime.now(timezone.utc).isoformat(),
    }

    try:
        created = sb.insert("projects", payload)
    except SupabaseError as err:
        if "PGRST204" in str(err):
            sanitized = {k: v for k, v in payload.items() if k not in {"source", "source_ref"}}
            created = sb.insert("projects", sanitized)
        else:
            raise

    dispatch_webhook_event(user_id, "project.created", {"project": created})
    return created


def _update_project_record(user_id: str, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    rows = sb.select("projects", filters={"id": f"eq.{project_id}", "user_id": f"eq.{user_id}"}, limit=1)
    if not rows:
        raise LookupError(f"Project `{project_id}` was not found.")
    existing = rows[0]

    updates: Dict[str, Any] = {k: v for k, v in body.items() if k in PROJECT_UPDATE_FIELDS}
    if "brief" in body and "description" not in updates:
        updates["description"] = body["brief"]
    if not updates:
        raise ValueError("No valid updatable fields were provided.")

    if "source" in updates or "source_ref" in updates:
        resolved_source = normalize_project_source(
            updates.get("source") if "source" in updates else _extract_tag(existing.get("tags"), "SOURCE:")
        )
        resolved_ref = (
            str(updates.get("source_ref") or "").strip()
            if "source_ref" in updates
            else _extract_tag(existing.get("tags"), "REF:")
        )
        updates["source"] = resolved_source
        updates["source_ref"] = resolved_ref or None
        updates["tags"] = sync_source_tags(updates.get("tags", existing.get("tags")), resolved_source, resolved_ref)

    if isinstance(updates.get("status"), str) and updates["status"].strip().lower() == "cancelled" and not existing.get("cancelled_at"):
        updates["cancelled_at"] = datetime.now(timezone.utc).isoformat()
    if isinstance(updates.get("payoutStatus"), str) and updates["payoutStatus"].strip().lower() == "paid":
        updates["payoutStatus"] = "PAID"

    updates["updatedAt"] = datetime.now(timezone.utc).isoformat()

    try:
        updated_rows = sb.update("projects", updates, filters={"id": f"eq.{project_id}", "user_id": f"eq.{user_id}"})
    except SupabaseError as err:
        if "PGRST204" in str(err):
            sanitized = {
                k: v for k, v in updates.items() if k not in {"source", "source_ref", "cancelled_at", "cancellation_reason"}
            }
            updated_rows = sb.update("projects", sanitized, filters={"id": f"eq.{project_id}", "user_id": f"eq.{user_id}"})
        else:
            raise

    updated = updated_rows[0] if updated_rows else {**existing, **updates}
    dispatch_webhook_event(user_id, "project.updated", {"project": updated, "changed_fields": list(updates.keys())})
    if "status" in updates and updates["status"] != existing.get("status"):
        dispatch_webhook_event(
            user_id,
            "project.status_changed",
            {
                "project_id": project_id,
                "orderId": updated.get("orderId"),
                "previous_status": existing.get("status"),
                "new_status": updates["status"],
                "project": updated,
            },
        )
    return updated


# --- CORS Preflight ---


@router.options("/{rest_of_path:path}")
async def api_v1_options(rest_of_path: str) -> Response:
    return cors_preflight_response()


# --- Public OpenAPI 3.1 Spec ---


@router.get("/openapi.json")
async def openapi_spec(request: Request) -> JSONResponse:
    origin = get_app_origin(request)
    spec = {
        "openapi": "3.1.0",
        "info": {
            "title": "Cadonce Automation API",
            "version": "1.0.0",
            "description": (
                "Official REST API for automating CAD orders, clients, designers, invoices, and webhooks on Cadonce.com. "
                "Compatible with Muse, ChatGPT Custom GPT Actions, Claude, MCP clients, n8n, Zapier, Make, and custom AI agents."
            ),
            "contact": {"name": "Cadonce Developer Platform", "url": f"{origin}/developers"},
        },
        "servers": [{"url": f"{origin}/api/v1", "description": "Cadonce API v1"}],
        "security": [{"BearerAuth": []}, {"ApiKeyAuth": []}],
        "components": {
            "securitySchemes": {
                "BearerAuth": {"type": "http", "scheme": "bearer", "description": "Cadonce API key starting with cad_live_"},
                "ApiKeyAuth": {"type": "apiKey", "in": "header", "name": "X-API-Key", "description": "Cadonce API key starting with cad_live_"},
            },
            "schemas": {
                "ProjectInput": {
                    "type": "object",
                    "required": ["title"],
                    "properties": {
                        "title": {"type": "string", "example": "Solitaire Halo Ring CAD"},
                        "client": {"type": "string", "example": "Aura Fine Jewelry"},
                        "designer": {"type": "string", "example": "Aarav Sharma"},
                        "source": {"type": "string", "enum": ["Direct", "Fiverr", "Upwork", "Other"]},
                        "source_ref": {"type": "string", "example": "FO8234038CF82"},
                        "revenue": {"type": "string", "example": "250"},
                        "revenueCurrency": {"type": "string", "example": "USD"},
                        "expense": {"type": "string", "example": "3500"},
                        "expenseCurrency": {"type": "string", "example": "INR"},
                        "orderDate": {"type": "string", "format": "date"},
                        "deadlineDate": {"type": "string", "format": "date"},
                        "description": {"type": "string"},
                        "paymentStatus": {"type": "string", "example": "Unpaid"},
                        "status": {"type": "string", "example": "High Priority"},
                    },
                },
                "ClientInput": {
                    "type": "object",
                    "required": ["name"],
                    "properties": {
                        "name": {"type": "string", "example": "Sophia Miller"},
                        "companyName": {"type": "string", "example": "Aura Fine Jewelry"},
                        "email": {"type": "string", "format": "email"},
                        "mobile": {"type": "string"},
                        "country": {"type": "string", "example": "United States"},
                        "platform": {"type": "string", "example": "Direct"},
                    },
                },
            },
        },
        "paths": {
            "/me": {"get": {"operationId": "getApiKeyInfo", "summary": "Verify API key and workspace details", "responses": {"200": {"description": "OK"}}}},
            "/summary": {"get": {"operationId": "getWorkspaceSummary", "summary": "Get KPIs, revenue by currency, overdue orders, and pending payouts", "responses": {"200": {"description": "OK"}}}},
            "/projects": {
                "get": {
                    "operationId": "listProjects",
                    "summary": "List and filter CAD projects/orders",
                    "parameters": [
                        {"name": "status", "in": "query", "schema": {"type": "string"}},
                        {"name": "client", "in": "query", "schema": {"type": "string"}},
                        {"name": "designer", "in": "query", "schema": {"type": "string"}},
                        {"name": "source", "in": "query", "schema": {"type": "string"}},
                        {"name": "search", "in": "query", "schema": {"type": "string"}},
                        {"name": "limit", "in": "query", "schema": {"type": "integer", "default": 50}},
                        {"name": "offset", "in": "query", "schema": {"type": "integer", "default": 0}},
                    ],
                    "responses": {"200": {"description": "OK"}},
                },
                "post": {
                    "operationId": "createProject",
                    "summary": "Create a new CAD project with automatic GST MC/YY-YY/XXXX invoice number",
                    "requestBody": {"required": True, "content": {"application/json": {"schema": {"$ref": "#/components/schemas/ProjectInput"}}}},
                    "responses": {"201": {"description": "Created"}},
                },
            },
            "/projects/{id}": {
                "get": {"operationId": "getProject", "summary": "Get a single project by ID", "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}], "responses": {"200": {"description": "OK"}, "404": {"description": "Not found"}}},
                "patch": {"operationId": "updateProject", "summary": "Update project fields/status", "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}], "requestBody": {"required": True, "content": {"application/json": {"schema": {"$ref": "#/components/schemas/ProjectInput"}}}}, "responses": {"200": {"description": "OK"}}},
                "delete": {"operationId": "deleteProject", "summary": "Delete a project by ID", "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}], "responses": {"200": {"description": "Deleted"}}},
            },
            "/clients": {
                "get": {"operationId": "listClients", "summary": "List and search clients", "responses": {"200": {"description": "OK"}}},
                "post": {"operationId": "createClient", "summary": "Create a new client", "requestBody": {"required": True, "content": {"application/json": {"schema": {"$ref": "#/components/schemas/ClientInput"}}}}, "responses": {"201": {"description": "Created"}}},
            },
            "/clients/{id}": {
                "get": {"operationId": "getClient", "summary": "Get client by ID", "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}], "responses": {"200": {"description": "OK"}}},
                "patch": {"operationId": "updateClient", "summary": "Update client", "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}], "responses": {"200": {"description": "OK"}}},
                "delete": {"operationId": "deleteClient", "summary": "Delete client", "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}], "responses": {"200": {"description": "Deleted"}}},
            },
            "/designers": {
                "get": {"operationId": "listDesigners", "summary": "List and search designers", "responses": {"200": {"description": "OK"}}},
                "post": {"operationId": "createDesigner", "summary": "Add a designer record", "responses": {"201": {"description": "Created"}}},
            },
            "/invoices/{id}": {
                "get": {
                    "operationId": "getInvoice",
                    "summary": "Get GST invoice JSON or printable HTML (?format=html)",
                    "parameters": [
                        {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}},
                        {"name": "format", "in": "query", "schema": {"type": "string", "enum": ["json", "html"], "default": "json"}},
                    ],
                    "responses": {"200": {"description": "OK"}},
                }
            },
            "/webhooks": {
                "get": {"operationId": "listWebhooks", "summary": "List webhooks", "responses": {"200": {"description": "OK"}}},
                "post": {"operationId": "createWebhook", "summary": "Create webhook subscription", "responses": {"201": {"description": "Created"}}},
            },
        },
    }
    return with_cors(JSONResponse(content=spec))  # type: ignore[return-value]


# --- Workspace & Summary ---


@router.get("/me")
async def api_me(request: Request) -> JSONResponse:
    auth, err = authenticate_api_request(request)
    if err or not auth:
        return err  # type: ignore[return-value]

    settings_rows = sb.select("settings", filters={"user_id": f"eq.{auth.user_id}"}, limit=1)
    s = settings_rows[0] if settings_rows else {}
    log_api_request(auth, request, 200)
    return api_success(
        {
            "workspace": {
                "user_id": auth.user_id,
                "organization_name": s.get("organizationName") or s.get("organization_name") or "CADONCE Workspace",
                "owner_name": s.get("ownerName"),
                "country": s.get("country"),
            },
            "api_key": {
                "id": auth.key_id,
                "name": auth.key_name,
                "prefix": auth.key_prefix,
                "scopes": auth.scopes,
            },
            "rate_limit": {
                "limit_per_minute": auth.rate_limit,
                "remaining": auth.rate_remaining,
                "reset_at": datetime.fromtimestamp(auth.rate_reset_at, tz=timezone.utc).isoformat(),
            },
        },
        auth=auth,
    )


@router.get("/summary")
async def api_summary(request: Request) -> JSONResponse:
    auth, err = authenticate_api_request(request, "summary:read")
    if err or not auth:
        return err  # type: ignore[return-value]

    try:
        summary = _compute_summary(auth.user_id)
        log_api_request(auth, request, 200)
        return api_success(summary, auth=auth)
    except Exception as exc:
        log_api_request(auth, request, 500)
        return api_error("INTERNAL_ERROR", str(exc), 500)


# --- Projects ---


@router.get("/projects")
async def list_projects(request: Request) -> JSONResponse:
    auth, err = authenticate_api_request(request, "projects:read")
    if err or not auth:
        return err  # type: ignore[return-value]

    try:
        limit, offset = parse_pagination(request)
        qp = request.query_params
        rows = sb.select("projects", filters={"user_id": f"eq.{auth.user_id}"}, order="createdAt.desc")

        status_f = (qp.get("status") or "").strip().lower()
        client_f = (qp.get("client") or "").strip().lower()
        designer_f = (qp.get("designer") or "").strip().lower()
        source_f = (qp.get("source") or "").strip().lower()
        payment_f = (qp.get("paymentStatus") or "").strip().lower()
        search_f = _safe_search(qp.get("search") or "").lower()

        filtered: List[Dict[str, Any]] = []
        for p in rows:
            if status_f and str(p.get("status") or "").strip().lower() != status_f:
                continue
            if client_f and client_f not in str(p.get("client") or "").lower():
                continue
            if designer_f and designer_f not in str(p.get("designer") or "").lower():
                continue
            if source_f and str(p.get("source") or _extract_tag(p.get("tags"), "SOURCE:")).strip().lower() != source_f:
                continue
            if payment_f and str(p.get("paymentStatus") or "").strip().lower() != payment_f:
                continue
            if search_f:
                haystack = " ".join(
                    [str(p.get("title") or ""), str(p.get("orderId") or ""), str(p.get("client") or ""), str(p.get("designer") or "")]
                ).lower()
                if search_f not in haystack:
                    continue
            filtered.append(p)

        total = len(filtered)
        page = filtered[offset : offset + limit]
        log_api_request(auth, request, 200)
        return api_success(
            page,
            auth=auth,
            meta={"total": total, "limit": limit, "offset": offset, "has_more": offset + len(page) < total},
        )
    except Exception as exc:
        log_api_request(auth, request, 500)
        return api_error("INTERNAL_ERROR", str(exc), 500)


@router.post("/projects")
async def create_project(request: Request) -> JSONResponse:
    auth, err = authenticate_api_request(request, "projects:write")
    if err or not auth:
        return err  # type: ignore[return-value]

    body = await _read_json(request)
    if body is None:
        log_api_request(auth, request, 400)
        return api_error("INVALID_JSON", "Request body must be a valid JSON object.", 400)

    try:
        created = _create_project_record(auth.user_id, body)
        log_api_request(auth, request, 201)
        return api_success(created, status_code=201, auth=auth)
    except ValueError as exc:
        log_api_request(auth, request, 400)
        return api_error("VALIDATION_ERROR", str(exc), 400)
    except Exception as exc:
        log_api_request(auth, request, 500)
        return api_error("INTERNAL_ERROR", str(exc), 500)


@router.get("/projects/{project_id}")
async def get_project(project_id: str, request: Request) -> JSONResponse:
    auth, err = authenticate_api_request(request, "projects:read")
    if err or not auth:
        return err  # type: ignore[return-value]

    rows = sb.select("projects", filters={"id": f"eq.{project_id}", "user_id": f"eq.{auth.user_id}"}, limit=1)
    if not rows:
        log_api_request(auth, request, 404)
        return api_error("NOT_FOUND", f"Project `{project_id}` was not found.", 404)
    log_api_request(auth, request, 200)
    return api_success(rows[0], auth=auth)


@router.patch("/projects/{project_id}")
async def update_project(project_id: str, request: Request) -> JSONResponse:
    auth, err = authenticate_api_request(request, "projects:write")
    if err or not auth:
        return err  # type: ignore[return-value]

    body = await _read_json(request)
    if body is None:
        log_api_request(auth, request, 400)
        return api_error("INVALID_JSON", "Request body must be a valid JSON object.", 400)

    try:
        updated = _update_project_record(auth.user_id, project_id, body)
        log_api_request(auth, request, 200)
        return api_success(updated, auth=auth)
    except LookupError as exc:
        log_api_request(auth, request, 404)
        return api_error("NOT_FOUND", str(exc), 404)
    except ValueError as exc:
        log_api_request(auth, request, 400)
        return api_error("VALIDATION_ERROR", str(exc), 400)
    except Exception as exc:
        log_api_request(auth, request, 500)
        return api_error("INTERNAL_ERROR", str(exc), 500)


@router.delete("/projects/{project_id}")
async def delete_project(project_id: str, request: Request) -> JSONResponse:
    auth, err = authenticate_api_request(request, "projects:write")
    if err or not auth:
        return err  # type: ignore[return-value]

    rows = sb.select("projects", filters={"id": f"eq.{project_id}", "user_id": f"eq.{auth.user_id}"}, limit=1)
    if not rows:
        log_api_request(auth, request, 404)
        return api_error("NOT_FOUND", f"Project `{project_id}` was not found.", 404)

    sb.delete("projects", filters={"id": f"eq.{project_id}", "user_id": f"eq.{auth.user_id}"})
    dispatch_webhook_event(auth.user_id, "project.deleted", {"project": {"id": project_id, "orderId": rows[0].get("orderId")}})
    log_api_request(auth, request, 200)
    return api_success({"deleted": True, "id": project_id, "orderId": rows[0].get("orderId")}, auth=auth)


# --- Clients ---


@router.get("/clients")
async def list_clients(request: Request) -> JSONResponse:
    auth, err = authenticate_api_request(request, "clients:read")
    if err or not auth:
        return err  # type: ignore[return-value]

    limit, offset = parse_pagination(request)
    search_f = _safe_search(request.query_params.get("search") or "").lower()
    rows = sb.select("clients", filters={"user_id": f"eq.{auth.user_id}"}, order="createdAt.desc")
    if search_f:
        rows = [
            c for c in rows
            if search_f in " ".join(
                [str(c.get("name") or ""), str(c.get("companyName") or ""), str(c.get("email") or ""), str(c.get("country") or "")]
            ).lower()
        ]
    total = len(rows)
    page = rows[offset : offset + limit]
    log_api_request(auth, request, 200)
    return api_success(page, auth=auth, meta={"total": total, "limit": limit, "offset": offset, "has_more": offset + len(page) < total})


@router.post("/clients")
async def create_client(request: Request) -> JSONResponse:
    auth, err = authenticate_api_request(request, "clients:write")
    if err or not auth:
        return err  # type: ignore[return-value]

    body = await _read_json(request)
    if body is None:
        log_api_request(auth, request, 400)
        return api_error("INVALID_JSON", "Request body must be a valid JSON object.", 400)

    name = str(body.get("name") or "").strip()
    if not name:
        log_api_request(auth, request, 400)
        return api_error("VALIDATION_ERROR", "`name` is required.", 400)

    payload = {
        "id": str(int(time.time() * 1000)),
        "user_id": auth.user_id,
        "name": name,
        "companyName": str(body["companyName"]).strip() if body.get("companyName") else None,
        "email": str(body["email"]).strip().lower() if body.get("email") else None,
        "mobile": str(body["mobile"]).strip() if body.get("mobile") else None,
        "country": str(body["country"]).strip() if body.get("country") else None,
        "website": str(body["website"]).strip() if body.get("website") else None,
        "platform": str(body.get("platform") or "Direct").strip(),
        "priority": str(body.get("priority") or "Normal").strip(),
        "taxId": str(body["taxId"]).strip() if body.get("taxId") else None,
        "address": str(body["address"]).strip() if body.get("address") else None,
        "city": str(body["city"]).strip() if body.get("city") else None,
        "state": str(body["state"]).strip() if body.get("state") else None,
        "pincode": str(body["pincode"]).strip() if body.get("pincode") else None,
        "createdAt": datetime.now(timezone.utc).isoformat(),
    }
    created = sb.insert("clients", payload)
    dispatch_webhook_event(auth.user_id, "client.created", {"client": created})
    log_api_request(auth, request, 201)
    return api_success(created, status_code=201, auth=auth)


@router.get("/clients/{client_id}")
async def get_client(client_id: str, request: Request) -> JSONResponse:
    auth, err = authenticate_api_request(request, "clients:read")
    if err or not auth:
        return err  # type: ignore[return-value]

    rows = sb.select("clients", filters={"id": f"eq.{client_id}", "user_id": f"eq.{auth.user_id}"}, limit=1)
    if not rows:
        log_api_request(auth, request, 404)
        return api_error("NOT_FOUND", f"Client `{client_id}` was not found.", 404)
    log_api_request(auth, request, 200)
    return api_success(rows[0], auth=auth)


@router.patch("/clients/{client_id}")
async def update_client(client_id: str, request: Request) -> JSONResponse:
    auth, err = authenticate_api_request(request, "clients:write")
    if err or not auth:
        return err  # type: ignore[return-value]

    body = await _read_json(request)
    if body is None:
        return api_error("INVALID_JSON", "Request body must be a valid JSON object.", 400)
    updates = {k: (str(v).strip().lower() if k == "email" and isinstance(v, str) else v) for k, v in body.items() if k in CLIENT_UPDATE_FIELDS}
    if not updates:
        return api_error("VALIDATION_ERROR", "No valid updatable fields were provided.", 400)

    updated = sb.update("clients", updates, filters={"id": f"eq.{client_id}", "user_id": f"eq.{auth.user_id}"})
    if not updated:
        log_api_request(auth, request, 404)
        return api_error("NOT_FOUND", f"Client `{client_id}` was not found.", 404)
    log_api_request(auth, request, 200)
    return api_success(updated[0], auth=auth)


@router.delete("/clients/{client_id}")
async def delete_client(client_id: str, request: Request) -> JSONResponse:
    auth, err = authenticate_api_request(request, "clients:write")
    if err or not auth:
        return err  # type: ignore[return-value]

    rows = sb.select("clients", filters={"id": f"eq.{client_id}", "user_id": f"eq.{auth.user_id}"}, limit=1)
    if not rows:
        log_api_request(auth, request, 404)
        return api_error("NOT_FOUND", f"Client `{client_id}` was not found.", 404)
    sb.delete("clients", filters={"id": f"eq.{client_id}", "user_id": f"eq.{auth.user_id}"})
    log_api_request(auth, request, 200)
    return api_success({"deleted": True, "id": client_id}, auth=auth)


# --- Designers ---


@router.get("/designers")
async def list_designers(request: Request) -> JSONResponse:
    auth, err = authenticate_api_request(request, "designers:read")
    if err or not auth:
        return err  # type: ignore[return-value]

    limit, offset = parse_pagination(request)
    search_f = _safe_search(request.query_params.get("search") or "").lower()
    rows = sb.select("designers", filters={"user_id": f"eq.{auth.user_id}"}, order="createdAt.desc")
    if search_f:
        rows = [
            d for d in rows
            if search_f in " ".join(
                [str(d.get("fullName") or ""), str(d.get("specialty") or ""), str(d.get("email") or ""), str(d.get("country") or "")]
            ).lower()
        ]
    total = len(rows)
    page = rows[offset : offset + limit]
    log_api_request(auth, request, 200)
    return api_success(page, auth=auth, meta={"total": total, "limit": limit, "offset": offset, "has_more": offset + len(page) < total})


@router.post("/designers")
async def create_designer(request: Request) -> JSONResponse:
    auth, err = authenticate_api_request(request, "designers:write")
    if err or not auth:
        return err  # type: ignore[return-value]

    body = await _read_json(request)
    if body is None:
        return api_error("INVALID_JSON", "Request body must be a valid JSON object.", 400)
    full_name = str(body.get("fullName") or "").strip()
    if not full_name:
        return api_error("VALIDATION_ERROR", "`fullName` is required.", 400)

    payload = {
        "id": str(int(time.time() * 1000)),
        "user_id": auth.user_id,
        "fullName": full_name,
        "specialty": str(body.get("specialty") or "CAD Designer").strip(),
        "experience": str(body["experience"]).strip() if body.get("experience") else None,
        "employmentType": str(body.get("employmentType") or "Freelancer").strip(),
        "skills": body.get("skills") if isinstance(body.get("skills"), list) else [],
        "email": str(body["email"]).strip().lower() if body.get("email") else None,
        "mobile": str(body["mobile"]).strip() if body.get("mobile") else None,
        "country": str(body["country"]).strip() if body.get("country") else None,
        "performance": int(body["performance"]) if str(body.get("performance") or "").isdigit() else 90,
        "createdAt": datetime.now(timezone.utc).isoformat(),
    }
    created = sb.insert("designers", payload)
    dispatch_webhook_event(auth.user_id, "designer.created", {"designer": created})
    log_api_request(auth, request, 201)
    return api_success(created, status_code=201, auth=auth)


@router.get("/designers/{designer_id}")
async def get_designer(designer_id: str, request: Request) -> JSONResponse:
    auth, err = authenticate_api_request(request, "designers:read")
    if err or not auth:
        return err  # type: ignore[return-value]

    rows = sb.select("designers", filters={"id": f"eq.{designer_id}", "user_id": f"eq.{auth.user_id}"}, limit=1)
    if not rows:
        log_api_request(auth, request, 404)
        return api_error("NOT_FOUND", f"Designer `{designer_id}` was not found.", 404)
    log_api_request(auth, request, 200)
    return api_success(rows[0], auth=auth)


@router.patch("/designers/{designer_id}")
async def update_designer(designer_id: str, request: Request) -> JSONResponse:
    auth, err = authenticate_api_request(request, "designers:write")
    if err or not auth:
        return err  # type: ignore[return-value]

    body = await _read_json(request)
    if body is None:
        return api_error("INVALID_JSON", "Request body must be a valid JSON object.", 400)
    updates = {k: (str(v).strip().lower() if k == "email" and isinstance(v, str) else v) for k, v in body.items() if k in DESIGNER_UPDATE_FIELDS}
    if not updates:
        return api_error("VALIDATION_ERROR", "No valid updatable fields were provided.", 400)

    updated = sb.update("designers", updates, filters={"id": f"eq.{designer_id}", "user_id": f"eq.{auth.user_id}"})
    if not updated:
        log_api_request(auth, request, 404)
        return api_error("NOT_FOUND", f"Designer `{designer_id}` was not found.", 404)
    log_api_request(auth, request, 200)
    return api_success(updated[0], auth=auth)


# --- Invoices ---


@router.get("/invoices/{project_id}")
async def get_invoice(project_id: str, request: Request, format: str = "json") -> Response:
    auth, err = authenticate_api_request(request, "invoices:read")
    if err or not auth:
        return err  # type: ignore[return-value]

    proj_rows = sb.select("projects", filters={"id": f"eq.{project_id}", "user_id": f"eq.{auth.user_id}"}, limit=1)
    if not proj_rows:
        log_api_request(auth, request, 404)
        return api_error("NOT_FOUND", f"Invoice / project `{project_id}` was not found.", 404)
    project = proj_rows[0]

    all_clients = sb.select("clients", filters={"user_id": f"eq.{auth.user_id}"})
    client = next((c for c in all_clients if project.get("client") in {c.get("name"), c.get("companyName")}), None)
    settings_rows = sb.select("settings", filters={"user_id": f"eq.{auth.user_id}"}, limit=1)
    settings_row = settings_rows[0] if settings_rows else {}
    org_settings = normalize_seller_org_settings(settings_row)

    pref_mode, pref_bank_id = extract_project_payment_prefs(project)
    resolved = resolve_receiving_account(settings_row, pref_bank_id)
    bank_obj = (
        {**resolved, **({"paymentMode": pref_mode} if pref_mode else {})}
        if resolved
        else ({"type": pref_mode, "paymentMode": pref_mode} if pref_mode else None)
    )

    if format.lower() == "html":
        html_doc = render_invoice_html(
            projects=[project],
            client=client,
            org_settings=org_settings,
            bank_account=bank_obj,
            auto_print=False,
        )
        log_api_request(auth, request, 200)
        return with_cors(HTMLResponse(html_doc))

    total = parse_numeric_amount(project.get("revenue"))
    paid = parse_numeric_amount(project.get("paidAmount"))
    origin = get_app_origin(request)
    log_api_request(auth, request, 200)
    return api_success(
        {
            "invoice_number": project.get("orderId"),
            "project_id": project.get("id"),
            "title": project.get("title"),
            "order_date": project.get("orderDate") or project.get("createdAt"),
            "status": project.get("status"),
            "payment_status": project.get("paymentStatus") or "Unpaid",
            "currency": _resolve_currency(project.get("revenueCurrency"), "USD"),
            "total_amount": total,
            "paid_amount": paid,
            "balance_due": max(0.0, total - paid),
            "seller": {
                "organization_name": org_settings.get("organizationName"),
                "tax_id": org_settings.get("orgTaxId"),
                "country": org_settings.get("orgCountry"),
                "email": org_settings.get("registeredEmail"),
            },
            "buyer": (
                {
                    "name": client.get("name"),
                    "company_name": client.get("companyName"),
                    "email": client.get("email"),
                    "country": client.get("country"),
                    "tax_id": client.get("taxId"),
                }
                if client
                else {"name": project.get("client")}
            ),
            "html_url": f"{origin}/api/v1/invoices/{project_id}?format=html",
        },
        auth=auth,
    )


# --- Webhooks ---


@router.get("/webhooks")
async def list_webhooks(request: Request) -> JSONResponse:
    auth, err = authenticate_api_request(request, "webhooks:manage")
    if err or not auth:
        return err  # type: ignore[return-value]
    try:
        rows = sb.select("webhook_subscriptions", filters={"user_id": f"eq.{auth.user_id}"}, order="created_at.desc")
        sanitized = [
            {k: v for k, v in r.items() if k != "secret"}
            for r in rows
        ]
        log_api_request(auth, request, 200)
        return api_success(sanitized, auth=auth)
    except SupabaseError as exc:
        if is_missing_table_error(exc):
            return api_error("API_NOT_INITIALIZED", "Run add_api_automation_system.sql in Supabase first.", 503)
        return api_error("DB_ERROR", str(exc), 500)


@router.post("/webhooks")
async def create_webhook(request: Request) -> JSONResponse:
    auth, err = authenticate_api_request(request, "webhooks:manage")
    if err or not auth:
        return err  # type: ignore[return-value]

    body = await _read_json(request)
    if body is None:
        return api_error("INVALID_JSON", "Request body must be a valid JSON object.", 400)
    name = str(body.get("name") or "").strip()
    if not name:
        return api_error("VALIDATION_ERROR", "`name` is required.", 400)

    ok, normalized_url, url_err = validate_webhook_url(str(body.get("url") or ""))
    if not ok or not normalized_url:
        return api_error("INVALID_URL", url_err or "Invalid webhook URL.", 400)

    raw_events = body.get("events")
    events = (
        [e for e in raw_events if isinstance(e, str) and e in VALID_WEBHOOK_EVENTS]
        if isinstance(raw_events, list) and raw_events
        else ["project.created", "project.updated", "project.status_changed", "client.created"]
    )
    if not events:
        return api_error("VALIDATION_ERROR", "Provide at least one valid event.", 400)

    secret = generate_webhook_secret()
    created = sb.insert(
        "webhook_subscriptions",
        {
            "user_id": auth.user_id,
            "name": name,
            "url": normalized_url,
            "secret": secret,
            "events": events,
            "is_active": True,
        },
    )
    log_api_request(auth, request, 201)
    return api_success(
        {**{k: v for k, v in created.items() if k != "secret"}, "secret": secret},
        status_code=201,
        auth=auth,
        meta={"note": "Store `secret` securely; it will not be shown again."},
    )


@router.delete("/webhooks/{webhook_id}")
async def delete_webhook(webhook_id: str, request: Request) -> JSONResponse:
    auth, err = authenticate_api_request(request, "webhooks:manage")
    if err or not auth:
        return err  # type: ignore[return-value]
    rows = sb.select("webhook_subscriptions", filters={"id": f"eq.{webhook_id}", "user_id": f"eq.{auth.user_id}"}, limit=1)
    if not rows:
        log_api_request(auth, request, 404)
        return api_error("NOT_FOUND", f"Webhook `{webhook_id}` was not found.", 404)
    sb.delete("webhook_subscriptions", filters={"id": f"eq.{webhook_id}", "user_id": f"eq.{auth.user_id}"})
    log_api_request(auth, request, 200)
    return api_success({"deleted": True, "id": webhook_id}, auth=auth)


# --- MCP Server (Model Context Protocol JSON-RPC 2.0 over HTTP) ---


def _rpc_result(req_id: Any, result: Any) -> JSONResponse:
    return with_cors(JSONResponse(content={"jsonrpc": "2.0", "id": req_id, "result": result}))  # type: ignore[return-value]


def _rpc_error(req_id: Any, code: int, message: str, status_code: int = 200) -> JSONResponse:
    return with_cors(
        JSONResponse(content={"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}, status_code=status_code)
    )  # type: ignore[return-value]


@router.get("/mcp")
async def mcp_info(request: Request) -> JSONResponse:
    origin = get_app_origin(request)
    return with_cors(
        JSONResponse(
            content={
                "name": "cadonce-mcp-server",
                "version": "1.0.0",
                "protocol": "MCP (JSON-RPC 2.0 over HTTP)",
                "endpoint": f"{origin}/api/v1/mcp",
                "authentication": "Authorization: Bearer cad_live_... or X-API-Key: cad_live_...",
                "openapi_spec": f"{origin}/api/v1/openapi.json",
                "tools": [{"name": t["name"], "description": t["description"]} for t in MCP_TOOLS],
            }
        )
    )  # type: ignore[return-value]


@router.post("/mcp")
async def mcp_rpc(request: Request) -> JSONResponse:
    auth, err = authenticate_api_request(request)
    if err or not auth:
        return err  # type: ignore[return-value]

    body = await _read_json(request)
    if not body or body.get("jsonrpc") != "2.0" or not body.get("method"):
        return _rpc_error(body.get("id") if body else None, -32600, "Invalid JSON-RPC 2.0 request.", 400)

    req_id = body.get("id")
    method = str(body.get("method"))
    params = body.get("params") if isinstance(body.get("params"), dict) else {}

    if method == "initialize":
        log_api_request(auth, request, 200)
        return _rpc_result(
            req_id,
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "cadonce-mcp-server", "version": "1.0.0"},
            },
        )

    if method == "ping":
        return _rpc_result(req_id, {})

    if method == "tools/list":
        log_api_request(auth, request, 200)
        return _rpc_result(req_id, {"tools": MCP_TOOLS})

    if method == "tools/call":
        import json

        tool_name = str(params.get("name") or "")
        args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}

        try:
            if tool_name == "get_workspace_summary":
                if not has_scope(auth.scopes, "summary:read"):
                    return _rpc_error(req_id, -32003, "Missing scope: summary:read")
                result_data: Any = _compute_summary(auth.user_id)
            elif tool_name == "list_projects":
                if not has_scope(auth.scopes, "projects:read"):
                    return _rpc_error(req_id, -32003, "Missing scope: projects:read")
                limit = max(1, min(int(args.get("limit") or 25), 100))
                rows = sb.select("projects", filters={"user_id": f"eq.{auth.user_id}"}, order="createdAt.desc")
                search_f = _safe_search(str(args.get("search") or "")).lower()
                if args.get("status"):
                    rows = [p for p in rows if str(p.get("status") or "").lower() == str(args["status"]).lower()]
                if args.get("client"):
                    rows = [p for p in rows if str(args["client"]).lower() in str(p.get("client") or "").lower()]
                if args.get("designer"):
                    rows = [p for p in rows if str(args["designer"]).lower() in str(p.get("designer") or "").lower()]
                if search_f:
                    rows = [p for p in rows if search_f in f"{p.get('title', '')} {p.get('orderId', '')} {p.get('client', '')}".lower()]
                result_data = rows[:limit]
            elif tool_name == "get_project":
                if not has_scope(auth.scopes, "projects:read"):
                    return _rpc_error(req_id, -32003, "Missing scope: projects:read")
                found = sb.select("projects", filters={"id": f"eq.{args.get('id')}", "user_id": f"eq.{auth.user_id}"}, limit=1)
                if not found:
                    raise LookupError(f"Project {args.get('id')} not found.")
                result_data = found[0]
            elif tool_name == "create_project":
                if not has_scope(auth.scopes, "projects:write"):
                    return _rpc_error(req_id, -32003, "Missing scope: projects:write")
                result_data = _create_project_record(auth.user_id, args)
            elif tool_name == "update_project":
                if not has_scope(auth.scopes, "projects:write"):
                    return _rpc_error(req_id, -32003, "Missing scope: projects:write")
                result_data = _update_project_record(auth.user_id, str(args.get("id") or ""), args)
            elif tool_name == "list_clients":
                if not has_scope(auth.scopes, "clients:read"):
                    return _rpc_error(req_id, -32003, "Missing scope: clients:read")
                limit = max(1, min(int(args.get("limit") or 25), 100))
                rows = sb.select("clients", filters={"user_id": f"eq.{auth.user_id}"}, order="createdAt.desc")
                if args.get("search"):
                    s = _safe_search(str(args["search"])).lower()
                    rows = [c for c in rows if s in f"{c.get('name', '')} {c.get('companyName', '')} {c.get('email', '')}".lower()]
                result_data = rows[:limit]
            elif tool_name == "create_client":
                if not has_scope(auth.scopes, "clients:write"):
                    return _rpc_error(req_id, -32003, "Missing scope: clients:write")
                if not args.get("name"):
                    raise ValueError("`name` is required.")
                result_data = sb.insert(
                    "clients",
                    {
                        "id": str(int(time.time() * 1000)),
                        "user_id": auth.user_id,
                        "name": str(args["name"]).strip(),
                        "companyName": str(args["companyName"]).strip() if args.get("companyName") else None,
                        "email": str(args["email"]).strip().lower() if args.get("email") else None,
                        "mobile": str(args["mobile"]).strip() if args.get("mobile") else None,
                        "country": str(args["country"]).strip() if args.get("country") else None,
                        "platform": str(args.get("platform") or "Direct").strip(),
                        "createdAt": datetime.now(timezone.utc).isoformat(),
                    },
                )
                dispatch_webhook_event(auth.user_id, "client.created", {"client": result_data})
            elif tool_name == "list_designers":
                if not has_scope(auth.scopes, "designers:read"):
                    return _rpc_error(req_id, -32003, "Missing scope: designers:read")
                limit = max(1, min(int(args.get("limit") or 25), 100))
                rows = sb.select("designers", filters={"user_id": f"eq.{auth.user_id}"}, order="createdAt.desc")
                if args.get("search"):
                    s = _safe_search(str(args["search"])).lower()
                    rows = [d for d in rows if s in f"{d.get('fullName', '')} {d.get('specialty', '')} {d.get('email', '')}".lower()]
                result_data = rows[:limit]
            else:
                return _rpc_error(req_id, -32601, f"Unknown tool: {tool_name}")

            log_api_request(auth, request, 200)
            return _rpc_result(req_id, {"content": [{"type": "text", "text": json.dumps(result_data, indent=2, default=str)}]})
        except Exception as exc:
            log_api_request(auth, request, 400)
            return _rpc_result(req_id, {"isError": True, "content": [{"type": "text", "text": str(exc)}]})

    return _rpc_error(req_id, -32601, f"Method not found: {method}")
