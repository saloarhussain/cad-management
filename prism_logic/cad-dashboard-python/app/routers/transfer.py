import hashlib
import hmac
import io
import json
import re
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
import requests
from fastapi import APIRouter, Body, Depends, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from app.auth import get_current_user, require_user_or_redirect
from app.config import BASE_DIR, settings
from app.services.context import build_shell_context, get_app_origin
from app.supabase_client import SupabaseError, sb

router = APIRouter()
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def _parse_iso(dt_str: Any) -> Optional[datetime]:
    if not dt_str:
        return None
    try:
        return datetime.fromisoformat(str(dt_str).replace("Z", "+00:00"))
    except ValueError:
        return None


def _get_razorpay_creds(user_settings: Dict[str, Any]) -> tuple[str, str]:
    methods = user_settings.get("payment_methods") or []
    if isinstance(methods, str):
        try:
            methods = json.loads(methods)
        except Exception:
            methods = []
    rzp = next((m for m in methods if isinstance(m, dict) and m.get("type") == "Razorpay"), None) or {}
    key_id = rzp.get("key_id") or settings.RAZORPAY_KEY_ID
    key_secret = rzp.get("key_secret") or settings.RAZORPAY_KEY_SECRET
    return str(key_id or ""), str(key_secret or "")


def _get_stripe_secret(user_settings: Dict[str, Any]) -> str:
    methods = user_settings.get("payment_methods") or []
    if isinstance(methods, str):
        try:
            methods = json.loads(methods)
        except Exception:
            methods = []
    stripe_m = next((m for m in methods if isinstance(m, dict) and m.get("type") == "Stripe"), None) or {}
    return str(stripe_m.get("secret_key") or settings.STRIPE_SECRET_KEY or "")


def _sanitize_storage_filename(name: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", (name or "upload").strip()).strip("_.")
    return clean or "upload"


def _insert_transfer_record(
    *,
    transfer_id: str,
    uploader_id: Optional[str],
    stored_name: str,
    storage_path: str,
    file_size: int,
    content_type: str,
    price: float,
    require_payment: bool,
    recipient: str,
) -> Dict[str, Any]:
    expires_at = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
    clean_recipient = recipient.strip() if recipient and recipient.strip() != "General Link" else None
    payload: Dict[str, Any] = {
        "id": transfer_id,
        "uploader_id": uploader_id,
        "file_name": stored_name,
        "file_path": storage_path,
        "file_size": int(file_size),
        "mime_type": content_type or "application/octet-stream",
        "price": float(price) if require_payment and price > 0 else 0,
        "recipient": clean_recipient,
        "downloads": 0,
        "expires_at": expires_at,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        return sb.insert("file_transfers", payload)
    except SupabaseError as err:
        msg = str(err)
        if "PGRST204" in msg:
            for opt_col in ("recipient", "downloads", "mime_type"):
                if opt_col in msg:
                    payload.pop(opt_col, None)
            return sb.insert("file_transfers", payload)
        raise


@router.get("/transfer")
async def transfer_page(request: Request):
    user = get_current_user(request)
    ctx = build_shell_context(user, active_nav="transfer")
    clients: List[Dict[str, Any]] = []
    designers: List[Dict[str, Any]] = []
    transfers: List[Dict[str, Any]] = []

    if user:
        db = ctx["db"] or {}
        clients = db.get("clients") or []
        designers = db.get("designers") or []
        try:
            transfers = sb.select(
                "file_transfers",
                filters={"uploader_id": f"eq.{user['id']}"},
                order="created_at.desc",
            )
        except SupabaseError:
            transfers = []

    now = datetime.now(timezone.utc)
    total_bytes = sum(int(t.get("file_size") or 0) for t in transfers)
    active_links = 0
    enriched_transfers: List[Dict[str, Any]] = []
    for t in transfers:
        exp = _parse_iso(t.get("expires_at"))
        is_expired = bool(exp and exp <= now)
        if exp and exp > now:
            active_links += 1
        days_left = max(0, (exp - now).days + (1 if (exp - now).seconds > 0 else 0)) if exp and not is_expired else 0
        try:
            price_val = float(t.get("price") or 0)
        except (TypeError, ValueError):
            price_val = 0.0
        enriched_transfers.append({
            **t,
            "is_expired": is_expired,
            "days_left": days_left,
            "price_val": price_val,
            "recipient_label": t.get("recipient") or t.get("recipient_name") or "General Link",
        })
    total_clicks = sum(int(t.get("downloads") or 0) for t in transfers)

    return templates.TemplateResponse(
        request,
        "transfer/index.html",
        {
            **ctx,
            "show_chrome": bool(user),
            "clients": clients,
            "designers": designers,
            "transfers": enriched_transfers,
            "total_storage_gb": f"{total_bytes / (1024 ** 3):.2f} GB",
            "active_links_count": active_links,
            "total_clicks": total_clicks,
            "origin": get_app_origin(request),
        },
    )


@router.post("/api/transfer/create-upload-url")
async def create_transfer_upload_url(request: Request, payload: dict = Body(...)):
    user = get_current_user(request)
    raw_name = str(payload.get("fileName") or "upload").strip()
    require_payment = bool(payload.get("requirePayment"))
    price = float(payload.get("price") or 0)
    apply_watermark = bool(payload.get("applyWatermark", True))

    if require_payment and price > 0 and not user:
        return JSONResponse({"success": False, "error": "Login required for paid transfers."}, status_code=401)

    safe_name = _sanitize_storage_filename(raw_name)
    stored_name = f"{raw_name} [WATERMARKED]" if apply_watermark and not raw_name.endswith("[WATERMARKED]") else raw_name
    transfer_id = str(uuid.uuid4())
    folder = user["id"] if user else "public"
    storage_path = f"{folder}/{transfer_id}_{safe_name}"

    try:
        signed = sb.create_signed_upload_url("file-transfers", storage_path)
        return JSONResponse({
            "success": True,
            "transferId": transfer_id,
            "uploadUrl": signed["upload_url"],
            "token": signed["token"],
            "path": signed["path"],
            "storedName": stored_name,
        })
    except Exception as exc:
        return JSONResponse({"success": False, "error": str(exc)}, status_code=500)


@router.post("/api/transfer/create-chunked-upload-urls")
async def create_chunked_transfer_upload_urls(request: Request, payload: dict = Body(...)):
    user = get_current_user(request)
    raw_name = str(payload.get("fileName") or "upload").strip()
    chunk_count = int(payload.get("chunkCount") or 0)
    require_payment = bool(payload.get("requirePayment"))
    try:
        price = float(payload.get("price") or 0)
    except (TypeError, ValueError):
        price = 0.0
    apply_watermark = bool(payload.get("applyWatermark", True))

    if require_payment and price > 0 and not user:
        return JSONResponse({"success": False, "error": "Login required for paid transfers."}, status_code=401)
    if chunk_count < 1 or chunk_count > 40:
        return JSONResponse({"success": False, "error": "Invalid chunk count (must be 1–40, up to 1 GB)."}, status_code=400)

    safe_name = _sanitize_storage_filename(raw_name)
    stored_name = f"{raw_name} [WATERMARKED]" if apply_watermark and not raw_name.endswith("[WATERMARKED]") else raw_name
    transfer_id = str(uuid.uuid4())
    folder = user["id"] if user else "public"
    base_path = f"{folder}/{transfer_id}_{safe_name}"

    try:
        chunks: List[Dict[str, str]] = []
        for idx in range(chunk_count):
            part_path = f"{base_path}.part{idx:03d}"
            signed_part = sb.create_signed_upload_url("file-transfers", part_path)
            chunks.append({
                "index": str(idx),
                "path": signed_part["path"],
                "uploadUrl": signed_part["upload_url"],
            })
        manifest_path = f"{base_path}.manifest.json"
        signed_manifest = sb.create_signed_upload_url("file-transfers", manifest_path)
        return JSONResponse({
            "success": True,
            "transferId": transfer_id,
            "storedName": stored_name,
            "chunks": chunks,
            "manifestPath": signed_manifest["path"],
            "manifestUploadUrl": signed_manifest["upload_url"],
        })
    except Exception as exc:
        return JSONResponse({"success": False, "error": str(exc)}, status_code=500)


@router.post("/api/transfer/complete")
async def complete_transfer(request: Request, payload: dict = Body(...)):
    user = get_current_user(request)
    transfer_id = str(payload.get("transferId") or "").strip()
    storage_path = str(payload.get("path") or "").strip()
    stored_name = str(payload.get("storedName") or payload.get("fileName") or "upload").strip()
    file_size = int(payload.get("fileSize") or 0)
    content_type = str(payload.get("contentType") or "application/octet-stream").strip()
    recipient = str(payload.get("recipient") or "General Link").strip()
    try:
        price = float(payload.get("price") or 0)
    except (TypeError, ValueError):
        price = 0.0
    require_payment = bool(payload.get("requirePayment"))

    if not transfer_id or not storage_path:
        return JSONResponse({"success": False, "error": "Missing upload metadata."}, status_code=400)
    if require_payment and price > 0 and not user:
        return JSONResponse({"success": False, "error": "Login required for paid transfers."}, status_code=401)

    try:
        record = _insert_transfer_record(
            transfer_id=transfer_id,
            uploader_id=user["id"] if user else None,
            stored_name=stored_name,
            storage_path=storage_path,
            file_size=file_size,
            content_type=content_type,
            price=price,
            require_payment=require_payment,
            recipient=recipient,
        )
        share_url = f"{get_app_origin(request)}/transfer/{transfer_id}"
        return JSONResponse({"success": True, "transfer": record, "shareUrl": share_url})
    except Exception as exc:
        return JSONResponse({"success": False, "error": str(exc)}, status_code=500)


@router.post("/api/transfer/upload")
async def upload_transfer(
    request: Request,
    files: List[UploadFile] = File(...),
    recipient: str = Form("General Link"),
    price: float = Form(0.0),
    require_payment: bool = Form(False),
    apply_watermark: bool = Form(True),
):
    user = get_current_user(request)
    if not files:
        return JSONResponse({"success": False, "error": "Please select at least one file."}, status_code=400)
    if require_payment and price > 0 and not user:
        return JSONResponse({"success": False, "error": "Login required for paid transfers."}, status_code=401)

    try:
        if len(files) > 1:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                for f in files:
                    data = await f.read()
                    zf.writestr(f.filename or "file", data)
            raw_bytes = buf.getvalue()
            final_name = f"cadonce_bundle_{int(datetime.now().timestamp())}.zip"
            content_type = "application/zip"
        else:
            f = files[0]
            raw_bytes = await f.read()
            final_name = f.filename or f"upload_{int(datetime.now().timestamp())}"
            content_type = f.content_type or "application/octet-stream"

        if apply_watermark and not final_name.endswith("[WATERMARKED]"):
            stored_name = f"{final_name} [WATERMARKED]"
        else:
            stored_name = final_name

        transfer_id = str(uuid.uuid4())
        folder = user["id"] if user else "public"
        safe_name = _sanitize_storage_filename(final_name)
        storage_path = f"{folder}/{transfer_id}_{safe_name}"
        sb.upload_storage_file("file-transfers", storage_path, raw_bytes, content_type=content_type)

        record = _insert_transfer_record(
            transfer_id=transfer_id,
            uploader_id=user["id"] if user else None,
            stored_name=stored_name,
            storage_path=storage_path,
            file_size=len(raw_bytes),
            content_type=content_type,
            price=price,
            require_payment=require_payment,
            recipient=recipient,
        )
        share_url = f"{get_app_origin(request)}/transfer/{transfer_id}"
        return JSONResponse({"success": True, "transfer": record, "shareUrl": share_url})
    except Exception as exc:
        return JSONResponse({"success": False, "error": str(exc)}, status_code=500)


@router.delete("/api/transfer/{transfer_id}")
async def delete_transfer(transfer_id: str, user: dict = Depends(require_user_or_redirect)):
    try:
        rows = sb.select(
            "file_transfers",
            filters={"id": f"eq.{transfer_id}", "uploader_id": f"eq.{user['id']}"},
            limit=1,
        )
        sb.delete("file_transfers", filters={"id": f"eq.{transfer_id}", "uploader_id": f"eq.{user['id']}"})
        if rows and rows[0].get("file_path"):
            fp = str(rows[0]["file_path"])
            if fp.endswith(".manifest.json"):
                try:
                    raw_manifest = sb.download_storage_file("file-transfers", fp)
                    manifest = json.loads(raw_manifest.decode("utf-8"))
                    for ch in manifest.get("chunks") or []:
                        if isinstance(ch, dict) and ch.get("path"):
                            try:
                                sb.delete_storage_file("file-transfers", str(ch["path"]))
                            except Exception:
                                pass
                except Exception:
                    pass
            try:
                sb.delete_storage_file("file-transfers", fp)
            except Exception:
                pass
        return JSONResponse({"success": True})
    except SupabaseError as exc:
        return JSONResponse({"success": False, "error": str(exc)}, status_code=500)


@router.get("/transfer/{transfer_id}")
async def transfer_download_page(
    request: Request,
    transfer_id: str,
    success: Optional[str] = None,
):
    user = get_current_user(request)
    ctx = build_shell_context(user, active_nav="transfer")
    rows = sb.select("file_transfers", filters={"id": f"eq.{transfer_id}"}, limit=1)
    if not rows:
        return templates.TemplateResponse(
            request,
            "transfer/detail.html",
            {**ctx, "show_chrome": bool(user), "transfer": None, "error_title": "Transfer Not Found"},
            status_code=404,
        )

    transfer = rows[0]
    exp = _parse_iso(transfer.get("expires_at"))
    is_expired = bool(exp and exp < datetime.now(timezone.utc))
    price = float(transfer.get("price") or 0)
    is_paid = success == "true"
    requires_payment = price > 0 and not is_paid
    display_name = str(transfer.get("file_name") or "file").replace(" [WATERMARKED]", "").replace("[WATERMARKED]", "").strip()
    file_path = str(transfer.get("file_path") or "")
    is_chunked = False
    chunk_urls: List[Dict[str, Any]] = []
    chunk_mime_type = str(transfer.get("mime_type") or "application/octet-stream")
    signed_url = ""

    if file_path.endswith(".manifest.json"):
        try:
            raw_manifest = sb.download_storage_file("file-transfers", file_path)
            manifest = json.loads(raw_manifest.decode("utf-8"))
            chunk_mime_type = str(manifest.get("mimeType") or chunk_mime_type)
            for ch in manifest.get("chunks") or []:
                if isinstance(ch, dict) and ch.get("path"):
                    c_url = sb.create_signed_url("file-transfers", str(ch["path"]), expires_in=3600)
                    if c_url:
                        chunk_urls.append({
                            "url": c_url,
                            "size": int(ch.get("size") or 0),
                        })
            is_chunked = bool(chunk_urls)
        except Exception:
            is_chunked = False
            chunk_urls = []
    else:
        signed_url = sb.create_signed_url("file-transfers", file_path, expires_in=3600)

    uploader_methods: List[Dict[str, Any]] = []
    if transfer.get("uploader_id"):
        u_settings = sb.select("settings", filters={"user_id": f"eq.{transfer['uploader_id']}"}, limit=1)
        if u_settings:
            raw_pm = u_settings[0].get("payment_methods") or []
            if isinstance(raw_pm, str):
                try:
                    raw_pm = json.loads(raw_pm)
                except Exception:
                    raw_pm = []
            if isinstance(raw_pm, list):
                uploader_methods = raw_pm

    return templates.TemplateResponse(
        request,
        "transfer/detail.html",
        {
            **ctx,
            "show_chrome": bool(user),
            "transfer": transfer,
            "display_name": display_name,
            "file_size_mb": f"{int(transfer.get('file_size') or 0) / (1024 * 1024):.2f}",
            "is_expired": is_expired,
            "requires_payment": requires_payment,
            "price": price,
            "download_url": signed_url,
            "is_chunked": is_chunked,
            "chunk_urls": chunk_urls,
            "chunk_mime_type": chunk_mime_type,
            "uploader_methods": uploader_methods,
            "error_title": "Link Expired" if is_expired else None,
        },
    )


@router.post("/api/transfer/{transfer_id}/track-download")
async def track_transfer_download(transfer_id: str):
    rows = sb.select("file_transfers", filters={"id": f"eq.{transfer_id}"}, limit=1)
    if rows:
        count = int(rows[0].get("downloads") or 0) + 1
        sb.update("file_transfers", {"downloads": count}, filters={"id": f"eq.{transfer_id}"})
    return JSONResponse({"success": True})


@router.post("/api/checkout-transfer")
async def checkout_transfer(request: Request, payload: dict = Body(...)):
    transfer_id = str(payload.get("transferId") or "")
    method = str(payload.get("method") or "razorpay").lower()

    rows = sb.select("file_transfers", filters={"id": f"eq.{transfer_id}"}, limit=1)
    if not rows:
        return JSONResponse({"success": False, "error": "Transfer not found"}, status_code=404)
    transfer = rows[0]
    price = float(transfer.get("price") or 0)
    if price <= 0:
        return JSONResponse({"success": False, "error": "Transfer is free"}, status_code=400)

    u_settings_rows = (
        sb.select("settings", filters={"user_id": f"eq.{transfer['uploader_id']}"}, limit=1)
        if transfer.get("uploader_id")
        else []
    )
    u_settings = u_settings_rows[0] if u_settings_rows else {}
    amount_cents = round(price * 100)

    if method == "razorpay":
        key_id, key_secret = _get_razorpay_creds(u_settings)
        if not key_id or not key_secret:
            return JSONResponse({"success": False, "error": "Razorpay credentials not configured."}, status_code=400)
        resp = requests.post(
            "https://api.razorpay.com/v1/orders",
            auth=(key_id, key_secret),
            json={
                "amount": amount_cents,
                "currency": "USD",
                "receipt": f"receipt_transfer_{transfer_id}",
                "notes": {"transferId": transfer_id, "uploaderId": transfer.get("uploader_id")},
            },
            timeout=15,
        )
        order = resp.json() if resp.content else {}
        if not resp.ok:
            return JSONResponse({"success": False, "error": order.get("error", {}).get("description", "Razorpay error")}, status_code=400)
        return JSONResponse({"success": True, "order": order, "key_id": key_id})

    if method == "stripe":
        secret = _get_stripe_secret(u_settings)
        if not secret:
            return JSONResponse({"success": False, "error": "Stripe credentials not configured."}, status_code=400)
        origin = get_app_origin(request)
        resp = requests.post(
            "https://api.stripe.com/v1/checkout/sessions",
            headers={"Authorization": f"Bearer {secret}"},
            data={
                "mode": "payment",
                "payment_method_types[0]": "card",
                "line_items[0][price_data][currency]": "usd",
                "line_items[0][price_data][product_data][name]": f"CAD Download: {transfer.get('file_name')}",
                "line_items[0][price_data][unit_amount]": str(amount_cents),
                "line_items[0][quantity]": "1",
                "success_url": f"{origin}/transfer/{transfer_id}?success=true&session_id={{CHECKOUT_SESSION_ID}}",
                "cancel_url": f"{origin}/transfer/{transfer_id}?canceled=true",
            },
            timeout=15,
        )
        session = resp.json() if resp.content else {}
        if not resp.ok:
            return JSONResponse({"success": False, "error": session.get("error", {}).get("message", "Stripe error")}, status_code=400)
        return JSONResponse({"success": True, "url": session.get("url")})

    return JSONResponse({"success": False, "error": "Unsupported payment method"}, status_code=400)


# --- Pricing & Subscription ---

@router.get("/pricing")
async def pricing_page(request: Request):
    user = get_current_user(request)
    ctx = build_shell_context(user, active_nav="pricing")
    sub = ((ctx.get("db") or {}).get("settings") or {}).get("subscription") or {}
    return templates.TemplateResponse(
        request,
        "pricing.html",
        {
            **ctx,
            "show_chrome": False,
            "is_authenticated": bool(user),
            "current_plan": sub.get("plan") or "",
        },
    )


@router.post("/api/subscription/create-order")
async def create_subscription_order(payload: dict = Body(...), user: dict = Depends(require_user_or_redirect)):
    plan_name = str(payload.get("planName") or "Monthly")
    amount_inr = int(payload.get("amount") or 100)
    if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
        return JSONResponse({"success": False, "error": "Razorpay keys are not configured on server."}, status_code=400)
    resp = requests.post(
        "https://api.razorpay.com/v1/orders",
        auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET),
        json={
            "amount": amount_inr * 100,
            "currency": "INR",
            "receipt": f"sub_{user['id'][:8]}_{int(datetime.now().timestamp())}",
            "notes": {"userId": user["id"], "planName": plan_name},
        },
        timeout=15,
    )
    order = resp.json() if resp.content else {}
    if not resp.ok:
        return JSONResponse({"success": False, "error": "Failed to create Razorpay order."}, status_code=400)
    return JSONResponse({"success": True, "order": order, "key_id": settings.RAZORPAY_KEY_ID})


@router.post("/api/subscription/verify")
async def verify_subscription(payload: dict = Body(...), user: dict = Depends(require_user_or_redirect)):
    order_id = str(payload.get("razorpay_order_id") or "")
    payment_id = str(payload.get("razorpay_payment_id") or "")
    signature = str(payload.get("razorpay_signature") or "")
    plan_name = str(payload.get("planName") or "Monthly")

    if not settings.RAZORPAY_KEY_SECRET:
        return JSONResponse({"success": False, "error": "Missing server secret"}, status_code=400)

    expected = hmac.new(
        settings.RAZORPAY_KEY_SECRET.encode("utf-8"),
        f"{order_id}|{payment_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected, signature):
        return JSONResponse({"success": False, "error": "Invalid signature"}, status_code=400)

    sb.upsert(
        "settings",
        {
            "user_id": user["id"],
            "subscription": {
                "plan": plan_name,
                "status": "active",
                "paymentId": payment_id,
                "orderId": order_id,
                "activatedAt": datetime.now(timezone.utc).isoformat(),
            },
        },
        on_conflict="user_id",
    )
    return JSONResponse({"success": True})


@router.post("/api/webhooks/razorpay")
async def razorpay_webhook(request: Request):
    raw_body = await request.body()
    sig = request.headers.get("x-razorpay-signature") or ""
    secret = settings.RAZORPAY_WEBHOOK_SECRET or settings.RAZORPAY_KEY_SECRET
    if secret and sig:
        expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, sig):
            return JSONResponse({"error": "Invalid signature"}, status_code=400)

    try:
        event = json.loads(raw_body.decode("utf-8"))
        if event.get("event") == "payment.captured":
            entity = ((event.get("payload") or {}).get("payment") or {}).get("entity") or {}
            notes = entity.get("notes") or {}
            if notes.get("userId") and notes.get("planName"):
                sb.upsert(
                    "settings",
                    {
                        "user_id": notes["userId"],
                        "subscription": {
                            "plan": notes["planName"],
                            "status": "active",
                            "paymentId": entity.get("id"),
                            "activatedAt": datetime.now(timezone.utc).isoformat(),
                        },
                    },
                    on_conflict="user_id",
                )
    except Exception:
        pass
    return JSONResponse({"received": True})
