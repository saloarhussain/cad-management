import base64
import re
import time
from datetime import datetime
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode
import requests
from fastapi import APIRouter, Body, Depends, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from app.auth import require_user_or_redirect
from app.config import BASE_DIR, settings
from app.services.context import (
    build_shell_context,
    get_app_origin,
    is_designer_user,
    resolve_designer_projects,
)
from app.supabase_client import SupabaseError, sb

router = APIRouter()
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def _get_gmail_settings(user_id: str) -> Dict[str, Any]:
    rows = sb.select("settings", filters={"user_id": f"eq.{user_id}"}, limit=1)
    return rows[0] if rows else {}


def _get_valid_gmail_token(user_settings: Dict[str, Any], user_id: str) -> Optional[str]:
    access_token = user_settings.get("gmailAccessToken")
    refresh_token = user_settings.get("gmailRefreshToken")
    expiry = user_settings.get("gmailTokenExpiry")
    client_id = user_settings.get("gmailClientId")
    client_secret = user_settings.get("gmailClientSecret")

    if not access_token:
        return None
    now_ms = int(time.time() * 1000)
    if not expiry or now_ms <= int(expiry) - 300_000:
        return access_token
    if not refresh_token or not client_id or not client_secret:
        return None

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
        return None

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
    return new_token


def _parse_email_header(raw: str) -> Dict[str, str]:
    match = re.match(r"^(.*?)\s*<(.+)>$", (raw or "").strip())
    if match:
        return {
            "name": match.group(1).strip().strip('"'),
            "email": match.group(2).strip().lower(),
        }
    val = (raw or "").strip()
    return {"name": val, "email": val.lower()}


def _extract_mime_body(payload: Dict[str, Any]) -> Dict[str, Optional[str]]:
    result: Dict[str, Optional[str]] = {"html": None, "text": None}

    def _decode(data: str) -> str:
        padded = data.replace("-", "+").replace("_", "/")
        padded += "=" * (-len(padded) % 4)
        try:
            return base64.b64decode(padded).decode("utf-8", errors="replace")
        except Exception:
            return ""

    def _walk(part: Dict[str, Any]) -> None:
        mime_type = part.get("mimeType") or ""
        body_data = (part.get("body") or {}).get("data")
        if mime_type == "text/html" and body_data:
            result["html"] = _decode(body_data)
        elif mime_type == "text/plain" and body_data and not result["html"]:
            result["text"] = _decode(body_data)
        for sub in part.get("parts") or []:
            _walk(sub)

    _walk(payload)
    return result


def _get_unread_chat_counts(user: Dict[str, Any]) -> Dict[str, int]:
    try:
        rows = sb.select(
            "chat_messages",
            filters={"is_read": "eq.false", "sender_id": f"neq.{user['id']}"},
        )
    except SupabaseError:
        return {}
    counts: Dict[str, int] = {}
    for row in rows:
        pid = str(row.get("project_id") or "")
        if pid:
            counts[pid] = counts.get(pid, 0) + 1
    return counts


@router.get("/inbox")
async def inbox_page(
    request: Request,
    project: Optional[str] = None,
    mode: str = "internal",
    user: dict = Depends(require_user_or_redirect),
):
    ctx = build_shell_context(user, active_nav="inbox")
    db = ctx["db"]

    if ctx["is_designer"]:
        res = resolve_designer_projects(user)
        projects = res["projects"]
    else:
        projects = list(db.get("projects") or [])

    unread_counts = _get_unread_chat_counts(user)
    projects.sort(
        key=lambda p: str(p.get("createdAt") or p.get("orderDate") or ""),
        reverse=True,
    )

    selected_id = project or (str(projects[0]["id"]) if projects else "")
    selected_proj = next((p for p in projects if str(p.get("id")) == str(selected_id)), None)
    user_settings = db.get("settings") or {}
    gmail_connected = bool(user_settings.get("gmailAccessToken"))

    return templates.TemplateResponse(
        request,
        "inbox/index.html",
        {
            **ctx,
            "projects": projects,
            "unread_counts": unread_counts,
            "total_internal_unread": sum(unread_counts.get(str(p.get("id")), 0) for p in projects),
            "selected_project": selected_proj,
            "selected_project_id": str(selected_proj.get("id")) if selected_proj else "",
            "mode": mode if mode in {"internal", "gmail", "whatsapp"} else "internal",
            "gmail_connected": gmail_connected,
            "gmail_user": user_settings.get("gmailUser") or "",
        },
    )


@router.get("/inbox/compose")
async def inbox_compose_page(
    request: Request,
    to: str = "",
    subject: str = "",
    user: dict = Depends(require_user_or_redirect),
):
    ctx = build_shell_context(user, active_nav="inbox")
    projects = (ctx["db"] or {}).get("projects") or []
    return templates.TemplateResponse(
        request,
        "inbox/compose.html",
        {
            **ctx,
            "projects": projects,
            "to": to,
            "subject": subject,
            "content": "",
            "project_ref": str(projects[0].get("title") or "") if projects else "",
            "status_msg": None,
            "error": None,
        },
    )


@router.post("/inbox/compose")
async def inbox_compose_submit(
    request: Request,
    recipient: str = Form(...),
    subject: str = Form(""),
    project_ref: str = Form(""),
    content: str = Form(...),
    user: dict = Depends(require_user_or_redirect),
):
    ctx = build_shell_context(user, active_nav="inbox")
    projects = (ctx["db"] or {}).get("projects") or []
    user_settings = (ctx["db"] or {}).get("settings") or {}
    token = _get_valid_gmail_token(user_settings, user["id"])

    if not token:
        return templates.TemplateResponse(
            request,
            "inbox/compose.html",
            {
                **ctx,
                "projects": projects,
                "to": recipient,
                "subject": subject,
                "content": content,
                "project_ref": project_ref,
                "status_msg": None,
                "error": "Gmail is not connected yet. Connect Gmail in Inbox first.",
            },
            status_code=400,
        )

    html_body = (
        f"<div style='font-family:Inter,sans-serif;background:#0c0a04;color:#fff;padding:28px;border-radius:16px;'>"
        f"<p style='color:#F59E0B;font-weight:900;letter-spacing:2px;font-size:12px;'>CADONCE STUDIO</p>"
        f"{f'<p style=\"color:#a3a3a3;font-size:12px;\">Project: {project_ref}</p>' if project_ref else ''}"
        f"<div style='margin-top:16px;font-size:14px;line-height:1.6;white-space:pre-wrap;'>{content}</div>"
        f"</div>"
    )
    raw_msg = "\r\n".join(
        [
            f"To: {recipient.strip()}",
            f"Subject: {subject.strip() or 'Message from CADONCE Studio'}",
            "Content-Type: text/html; charset=utf-8",
            "MIME-Version: 1.0",
            "",
            html_body,
        ]
    )
    encoded = base64.urlsafe_b64encode(raw_msg.encode("utf-8")).decode("ascii").rstrip("=")
    resp = requests.post(
        "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={"raw": encoded},
        timeout=15,
    )
    if not resp.ok:
        return templates.TemplateResponse(
            request,
            "inbox/compose.html",
            {
                **ctx,
                "projects": projects,
                "to": recipient,
                "subject": subject,
                "content": content,
                "project_ref": project_ref,
                "status_msg": None,
                "error": f"Gmail API send failed: {resp.text}",
            },
            status_code=400,
        )

    return templates.TemplateResponse(
        request,
        "inbox/compose.html",
        {
            **ctx,
            "projects": projects,
            "to": "",
            "subject": "",
            "content": "",
            "project_ref": project_ref,
            "status_msg": f"Message dispatched to {recipient.strip()}.",
            "error": None,
        },
    )


@router.get("/inbox/{msg_id}")
async def inbox_email_detail_page(
    request: Request,
    msg_id: str,
    user: dict = Depends(require_user_or_redirect),
):
    ctx = build_shell_context(user, active_nav="inbox")
    user_settings = (ctx["db"] or {}).get("settings") or {}
    token = _get_valid_gmail_token(user_settings, user["id"])
    email_detail: Optional[Dict[str, Any]] = None
    error: Optional[str] = None

    if not token:
        error = "Gmail is not connected."
    else:
        resp = requests.get(
            f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{msg_id}?format=full",
            headers={"Authorization": f"Bearer {token}"},
            timeout=15,
        )
        if not resp.ok:
            error = "Could not load this email."
        else:
            msg = resp.json()
            headers = (msg.get("payload") or {}).get("headers") or []
            hmap = {str(h.get("name", "")).lower(): h.get("value", "") for h in headers}
            body = _extract_mime_body(msg.get("payload") or {})
            email_detail = {
                "id": msg.get("id"),
                "threadId": msg.get("threadId"),
                "from": hmap.get("from", ""),
                "to": hmap.get("to", ""),
                "subject": hmap.get("subject") or "(No Subject)",
                "date": hmap.get("date", ""),
                "snippet": msg.get("snippet", ""),
                "html": body["html"],
                "text": body["text"],
                "is_sent": "SENT" in (msg.get("labelIds") or []),
            }

    return templates.TemplateResponse(
        request,
        "inbox/detail.html",
        {**ctx, "email": email_detail, "error": error},
    )


# --- Project Chat API ---

@router.get("/api/chat/{project_id}")
async def api_get_chat_messages(project_id: str, user: dict = Depends(require_user_or_redirect)):
    try:
        rows = sb.select(
            "chat_messages",
            filters={"project_id": f"eq.{project_id}"},
            order="created_at.asc",
        )
        try:
            sb.update(
                "chat_messages",
                {"is_read": True},
                filters={"project_id": f"eq.{project_id}", "sender_id": f"neq.{user['id']}", "is_read": "eq.false"},
            )
        except SupabaseError:
            pass
        return JSONResponse({"success": True, "messages": rows})
    except SupabaseError as exc:
        return JSONResponse({"success": False, "error": str(exc), "messages": []}, status_code=500)


@router.post("/api/chat/{project_id}")
async def api_send_chat_message(
    project_id: str,
    payload: dict = Body(...),
    user: dict = Depends(require_user_or_redirect),
):
    content = str(payload.get("content") or "").strip()
    if not content:
        return JSONResponse({"success": False, "error": "Message cannot be empty."}, status_code=400)
    meta = user.get("user_metadata") or {}
    designer = is_designer_user(user)
    sender_name = meta.get("full_name") or meta.get("organization_name") or user.get("email") or "User"
    sender_role = "designer" if designer else "organization"
    try:
        created = sb.insert(
            "chat_messages",
            {
                "project_id": project_id,
                "sender_id": user["id"],
                "sender_name": sender_name,
                "sender_role": sender_role,
                "content": content,
                "is_read": False,
                "created_at": datetime.utcnow().isoformat() + "Z",
            },
        )
        return JSONResponse({"success": True, "message": created})
    except SupabaseError as exc:
        return JSONResponse({"success": False, "error": str(exc)}, status_code=500)


@router.delete("/api/chat/message/{message_id}")
async def api_delete_chat_message(message_id: str, user: dict = Depends(require_user_or_redirect)):
    try:
        sb.delete("chat_messages", filters={"id": f"eq.{message_id}", "sender_id": f"eq.{user['id']}"})
        return JSONResponse({"success": True})
    except SupabaseError as exc:
        return JSONResponse({"success": False, "error": str(exc)}, status_code=500)


# --- Gmail API routes ---

@router.get("/api/gmail/auth")
async def gmail_auth(request: Request, user: dict = Depends(require_user_or_redirect)):
    user_settings = _get_gmail_settings(user["id"])
    client_id = user_settings.get("gmailClientId")
    origin = settings.APP_URL or get_app_origin(request)
    if not client_id:
        return RedirectResponse(url="/inbox?mode=gmail&error=no_client_id", status_code=303)
    params = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": f"{origin}/api/gmail/callback",
            "response_type": "code",
            "scope": " ".join(
                [
                    "https://www.googleapis.com/auth/gmail.readonly",
                    "https://www.googleapis.com/auth/gmail.send",
                    "https://www.googleapis.com/auth/userinfo.email",
                ]
            ),
            "access_type": "offline",
            "prompt": "consent",
        }
    )
    return RedirectResponse(url=f"https://accounts.google.com/o/oauth2/v2/auth?{params}", status_code=303)


@router.get("/api/gmail/callback")
async def gmail_callback(
    request: Request,
    code: Optional[str] = None,
    error: Optional[str] = None,
    user: dict = Depends(require_user_or_redirect),
):
    if error or not code:
        return RedirectResponse(url="/inbox?mode=gmail&error=gmail_auth_failed", status_code=303)

    user_settings = _get_gmail_settings(user["id"])
    client_id = user_settings.get("gmailClientId")
    client_secret = user_settings.get("gmailClientSecret")
    if not client_id or not client_secret:
        return RedirectResponse(url="/inbox?mode=gmail&error=missing_credentials", status_code=303)

    origin = settings.APP_URL or get_app_origin(request)
    token_resp = requests.post(
        "https://oauth2.googleapis.com/token",
        data={
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": f"{origin}/api/gmail/callback",
            "grant_type": "authorization_code",
        },
        timeout=15,
    )
    tokens = token_resp.json() if token_resp.content else {}
    if not tokens.get("access_token"):
        return RedirectResponse(url="/inbox?mode=gmail&error=token_exchange_failed", status_code=303)

    info_resp = requests.get(
        "https://www.googleapis.com/oauth2/v2/userinfo",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
        timeout=10,
    )
    info = info_resp.json() if info_resp.ok else {}
    now_ms = int(time.time() * 1000)
    sb.upsert(
        "settings",
        {
            "user_id": user["id"],
            "gmailAccessToken": tokens["access_token"],
            "gmailRefreshToken": tokens.get("refresh_token"),
            "gmailTokenExpiry": now_ms + int(tokens["expires_in"]) * 1000 if tokens.get("expires_in") else None,
            "gmailUser": info.get("email"),
        },
        on_conflict="user_id",
    )
    return RedirectResponse(url="/inbox?mode=gmail&connected=true", status_code=303)


@router.get("/api/gmail/messages")
async def gmail_list_messages(user: dict = Depends(require_user_or_redirect)):
    user_settings = _get_gmail_settings(user["id"])
    token = _get_valid_gmail_token(user_settings, user["id"])
    if not token:
        return JSONResponse({"connected": False, "messages": []})

    clients = sb.select("clients", filters={"user_id": f"eq.{user['id']}"})
    client_emails = [str(c.get("email") or "").strip().lower() for c in clients if c.get("email")]
    client_map = {
        str(c.get("email")).strip().lower(): (c.get("companyName") or c.get("name") or c.get("email"))
        for c in clients
        if c.get("email")
    }
    if not client_emails:
        return JSONResponse(
            {"connected": True, "messages": [], "gmailUser": user_settings.get("gmailUser"), "noClients": True}
        )

    client_query = "(" + " OR ".join(f"from:{e} OR to:{e}" for e in client_emails) + ")"
    ids: List[str] = []
    for box, limit in [(f"in:inbox {client_query}", 20), (f"in:sent {client_query}", 10)]:
        r = requests.get(
            "https://gmail.googleapis.com/gmail/v1/users/me/messages",
            headers={"Authorization": f"Bearer {token}"},
            params={"maxResults": str(limit), "q": box},
            timeout=15,
        )
        if r.ok:
            for item in (r.json() or {}).get("messages") or []:
                if item.get("id") and item["id"] not in ids:
                    ids.append(item["id"])

    messages: List[Dict[str, Any]] = []
    for mid in ids[:25]:
        r = requests.get(
            f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{mid}",
            headers={"Authorization": f"Bearer {token}"},
            params={
                "format": "metadata",
                "metadataHeaders": ["From", "To", "Subject", "Date"],
            },
            timeout=10,
        )
        if not r.ok:
            continue
        msg = r.json()
        headers = (msg.get("payload") or {}).get("headers") or []
        hmap = {str(h.get("name", "")).lower(): h.get("value", "") for h in headers}
        from_p = _parse_email_header(hmap.get("from", ""))
        to_p = _parse_email_header(hmap.get("to", ""))
        labels = msg.get("labelIds") or []
        is_sent = "SENT" in labels
        other = to_p["email"] if is_sent else from_p["email"]
        cname = client_map.get(other) or from_p["name"]
        messages.append(
            {
                "id": msg.get("id"),
                "threadId": msg.get("threadId"),
                "sender": f"You → {cname}" if is_sent else cname,
                "senderEmail": other,
                "subject": hmap.get("subject") or "(No Subject)",
                "date": hmap.get("date") or "",
                "snippet": msg.get("snippet") or "",
                "unread": "UNREAD" in labels,
                "isSent": is_sent,
            }
        )

    return JSONResponse(
        {
            "connected": True,
            "messages": messages,
            "gmailUser": user_settings.get("gmailUser"),
            "clientCount": len(client_emails),
        }
    )


@router.delete("/api/gmail/messages")
async def gmail_disconnect(user: dict = Depends(require_user_or_redirect)):
    sb.update(
        "settings",
        {"gmailAccessToken": None, "gmailRefreshToken": None, "gmailTokenExpiry": None},
        filters={"user_id": f"eq.{user['id']}"},
    )
    return JSONResponse({"success": True})


@router.get("/api/gmail/message/{msg_id}")
async def gmail_message_detail(msg_id: str, user: dict = Depends(require_user_or_redirect)):
    user_settings = _get_gmail_settings(user["id"])
    token = _get_valid_gmail_token(user_settings, user["id"])
    if not token:
        return JSONResponse({"error": "Not authenticated"}, status_code=401)
    r = requests.get(
        f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{msg_id}?format=full",
        headers={"Authorization": f"Bearer {token}"},
        timeout=15,
    )
    if not r.ok:
        return JSONResponse({"error": "Failed to fetch message"}, status_code=r.status_code)
    msg = r.json()
    headers = (msg.get("payload") or {}).get("headers") or []
    hmap = {str(h.get("name", "")).lower(): h.get("value", "") for h in headers}
    body = _extract_mime_body(msg.get("payload") or {})
    return JSONResponse(
        {
            "id": msg.get("id"),
            "threadId": msg.get("threadId"),
            "from": hmap.get("from", ""),
            "to": hmap.get("to", ""),
            "subject": hmap.get("subject") or "(No Subject)",
            "date": hmap.get("date", ""),
            "snippet": msg.get("snippet", ""),
            "html": body["html"],
            "text": body["text"],
            "labelIds": msg.get("labelIds") or [],
        }
    )


@router.post("/api/gmail/send")
async def gmail_send_transfer_email(payload: dict = Body(...), user: dict = Depends(require_user_or_redirect)):
    to_email = str(payload.get("toEmail") or "").strip()
    share_link = str(payload.get("shareLink") or "").strip()
    if not to_email or not share_link:
        return JSONResponse({"error": "Missing required fields"}, status_code=400)

    user_settings = _get_gmail_settings(user["id"])
    token = _get_valid_gmail_token(user_settings, user["id"])
    if not token:
        return JSONResponse({"success": False, "error": "Gmail not connected", "code": "NO_GMAIL"})

    file_name = str(payload.get("fileName") or "Shared Media")
    to_name = str(payload.get("toName") or "")
    require_payment = bool(payload.get("requirePayment"))
    price = payload.get("price")

    price_block = (
        f'<div style="background:rgba(255,227,17,0.1);border:1px solid rgba(255,227,17,0.2);border-radius:8px;padding:15px;margin:20px 0;">'
        f'<p style="margin:0;color:#ffe311;font-weight:bold;">Requires payment of ${price} to unlock.</p></div>'
        if require_payment and price
        else ""
    )
    html_body = (
        f'<div style="font-family:Helvetica,Arial,sans-serif;background:#0c0a04;color:#fff;padding:40px 20px;text-align:center;">'
        f'<div style="max-width:600px;margin:0 auto;background:#1a1c1c;border-radius:16px;padding:40px 30px;">'
        f'<h1 style="color:#ffe311;letter-spacing:2px;margin-top:0;">CADONCE</h1>'
        f'{f"<p>Hello {to_name},</p>" if to_name else ""}'
        f'<p>You received a secure transfer: <strong>{file_name}</strong></p>'
        f'{price_block}'
        f'<a href="{share_link}" style="display:inline-block;background:#ffe311;color:#000;font-weight:800;padding:16px 32px;border-radius:8px;text-decoration:none;">Access File Now</a>'
        f'</div></div>'
    )
    raw = "\r\n".join(
        [
            f"To: {to_email}",
            f"Subject: Secure Transfer: {file_name}",
            "Content-Type: text/html; charset=utf-8",
            "MIME-Version: 1.0",
            "",
            html_body,
        ]
    )
    encoded = base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii").rstrip("=")
    r = requests.post(
        "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={"raw": encoded},
        timeout=15,
    )
    if not r.ok:
        return JSONResponse({"success": False, "error": "Failed to send email"}, status_code=r.status_code)
    return JSONResponse({"success": True, "messageId": (r.json() or {}).get("id")})


@router.get("/api/gmail/debug")
async def gmail_debug(user: dict = Depends(require_user_or_redirect)):
    user_settings = _get_gmail_settings(user["id"])
    return JSONResponse(
        {
            "connected": bool(user_settings.get("gmailAccessToken")),
            "gmailUser": user_settings.get("gmailUser"),
            "hasClientId": bool(user_settings.get("gmailClientId")),
        }
    )
