from typing import Optional
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from app.auth import require_user_or_redirect
from app.services.invoice import (
    extract_project_payment_prefs,
    normalize_seller_org_settings,
    render_invoice_html,
    resolve_receiving_account,
)
from app.supabase_client import sb

router = APIRouter()


@router.get("/api/projects/{project_id}/invoice", response_class=HTMLResponse)
async def single_project_invoice(
    project_id: str,
    print: Optional[str] = None,
    paymentMode: Optional[str] = None,
    bankId: Optional[str] = None,
    bankName: Optional[str] = None,
    bankHolder: Optional[str] = None,
    bankAccount: Optional[str] = None,
    bankRouting: Optional[str] = None,
    user: dict = Depends(require_user_or_redirect),
):
    proj_rows = sb.select("projects", filters={"id": f"eq.{project_id}", "user_id": f"eq.{user['id']}"}, limit=1)
    if not proj_rows:
        return HTMLResponse("Project not found", status_code=404)
    project = proj_rows[0]

    all_clients = sb.select("clients", filters={"user_id": f"eq.{user['id']}"})
    client = next(
        (c for c in all_clients if project.get("client") in {c.get("name"), c.get("companyName")}),
        None,
    )

    settings_rows = sb.select("settings", filters={"user_id": f"eq.{user['id']}"}, limit=1)
    settings_row = settings_rows[0] if settings_rows else {}
    org_settings = normalize_seller_org_settings(settings_row)

    pref_mode, pref_bank_id = extract_project_payment_prefs(project)
    resolved_mode = paymentMode or pref_mode
    requested_bank_id = bankId or pref_bank_id

    if any([bankName, bankHolder, bankAccount, bankRouting]):
        bank_obj = {
            "type": "Bank Account",
            "paymentMode": resolved_mode,
            "bankName": bankName,
            "holder": bankHolder,
            "value": bankAccount,
            "routing": bankRouting,
        }
    else:
        resolved = resolve_receiving_account(settings_row, requested_bank_id)
        if resolved:
            bank_obj = {**resolved, **({"paymentMode": resolved_mode} if resolved_mode else {})}
        elif resolved_mode:
            bank_obj = {"type": resolved_mode, "paymentMode": resolved_mode}
        else:
            bank_obj = None

    html_doc = render_invoice_html(
        projects=[project],
        client=client,
        org_settings=org_settings,
        bank_account=bank_obj,
        auto_print=(print == "true"),
    )
    return HTMLResponse(html_doc)


@router.get("/api/clients/{client_id}/invoice", response_class=HTMLResponse)
async def combined_client_invoice(
    client_id: str,
    projectIds: str = "",
    invoiceNo: Optional[str] = None,
    paymentMode: Optional[str] = None,
    bankId: Optional[str] = None,
    bankName: Optional[str] = None,
    bankHolder: Optional[str] = None,
    bankAccount: Optional[str] = None,
    bankRouting: Optional[str] = None,
    print: Optional[str] = None,
    user: dict = Depends(require_user_or_redirect),
):
    db = sb.read_db(user["id"])
    client = next((c for c in (db.get("clients") or []) if str(c.get("id")) == str(client_id)), None)
    if not client:
        return HTMLResponse("Client not found", status_code=404)

    wanted = {pid.strip() for pid in projectIds.split(",") if pid.strip()}
    selected = [p for p in (db.get("projects") or []) if str(p.get("id")) in wanted]
    if not selected:
        return HTMLResponse("No projects selected", status_code=400)

    settings_row = db.get("settings") or {}
    org_settings = normalize_seller_org_settings(settings_row)

    if any([bankName, bankHolder, bankAccount, bankRouting]):
        bank_obj = {
            "type": "Bank Account",
            "paymentMode": paymentMode,
            "bankName": bankName,
            "holder": bankHolder,
            "value": bankAccount,
            "routing": bankRouting,
        }
    else:
        resolved = resolve_receiving_account(settings_row, bankId)
        if resolved:
            bank_obj = {**resolved, **({"paymentMode": paymentMode} if paymentMode else {})}
        elif paymentMode:
            bank_obj = {"type": paymentMode, "paymentMode": paymentMode}
        else:
            bank_obj = None

    html_doc = render_invoice_html(
        projects=selected,
        client=client,
        org_settings=org_settings,
        bank_account=bank_obj,
        invoice_no=invoiceNo,
        auto_print=(print == "true"),
    )
    return HTMLResponse(html_doc)
