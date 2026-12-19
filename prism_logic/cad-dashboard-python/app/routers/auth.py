from typing import Optional
from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from app.auth import clear_session_cookie, get_current_user, set_session_cookie
from app.config import BASE_DIR
from app.services.context import get_app_origin
from app.services.homepage import load_homepage_config
from app.supabase_client import SupabaseError, sb

router = APIRouter()
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


@router.get("/home")
async def home_landing_page(request: Request, preview: str = ""):
    user = get_current_user(request)
    hp = load_homepage_config(force_refresh=(preview == "1"))
    return templates.TemplateResponse(
        request,
        "home.html",
        {"user": user, "is_authenticated": bool(user), "hp": hp},
    )


@router.get("/auth/login")
async def login_page(request: Request, redirect: str = "/", error: Optional[str] = None):
    if get_current_user(request):
        return RedirectResponse(url=redirect or "/", status_code=303)
    return templates.TemplateResponse(
        request,
        "auth/login.html",
        {"redirect_to": redirect or "/", "error": error, "email": ""},
    )


@router.post("/auth/login")
async def login_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    redirect_to: str = Form("/"),
):
    try:
        session = sb.sign_in_with_password(email, password)
        access_token = session.get("access_token")
        refresh_token = session.get("refresh_token", "")
        if not access_token:
            raise SupabaseError("Authentication succeeded without an access token.")
        target = redirect_to if redirect_to.startswith("/") else "/"
        resp = RedirectResponse(url=target, status_code=303)
        set_session_cookie(resp, access_token, refresh_token)
        return resp
    except SupabaseError as exc:
        return templates.TemplateResponse(
            request,
            "auth/login.html",
            {"redirect_to": redirect_to, "error": str(exc), "email": email},
            status_code=401,
        )


@router.get("/auth/signup")
async def signup_page(
    request: Request,
    role: str = "organization",
    email: str = "",
    redirect: str = "/",
):
    if get_current_user(request):
        return RedirectResponse(url=redirect or "/", status_code=303)
    clean_role = "designer" if role == "designer" else "organization"
    return templates.TemplateResponse(
        request,
        "auth/signup.html",
        {
            "role": clean_role,
            "email": email,
            "redirect_to": redirect or "/",
            "error": None,
            "name": "",
            "whatsapp": "",
        },
    )


@router.post("/auth/signup")
async def signup_submit(
    request: Request,
    role: str = Form("organization"),
    name: str = Form(...),
    whatsapp: str = Form(""),
    email: str = Form(...),
    password: str = Form(...),
    confirm_password: str = Form(...),
    redirect_to: str = Form("/"),
):
    clean_role = "designer" if role == "designer" else "organization"
    clean_email = email.strip().lower()
    clean_name = name.strip()
    clean_whatsapp = whatsapp.strip()

    def _err(msg: str, status_code: int = 400):
        return templates.TemplateResponse(
            request,
            "auth/signup.html",
            {
                "role": clean_role,
                "email": clean_email,
                "redirect_to": redirect_to,
                "error": msg,
                "name": clean_name,
                "whatsapp": clean_whatsapp,
            },
            status_code=status_code,
        )

    if not clean_email or "@" not in clean_email:
        return _err("A valid email address is required.")
    if not clean_name:
        return _err("Organization name is required." if clean_role == "organization" else "Designer name is required.")
    if len(password) < 6:
        return _err("Password must be at least 6 characters.")
    if password != confirm_password:
        return _err("Passwords do not match.")

    try:
        user_data = sb.admin_create_user(
            clean_email,
            password,
            user_metadata={
                "organization_name": clean_name if clean_role == "organization" else "Designer Workstation",
                "full_name": clean_name,
                "role": clean_role,
                "whatsapp": clean_whatsapp,
            },
            email_confirm=True,
        )
        user_id = (user_data.get("user") or user_data).get("id")
        if user_id:
            try:
                if clean_role == "organization":
                    sb.upsert(
                        "settings",
                        {"user_id": user_id, "organization_name": clean_name, "payment_methods": []},
                        on_conflict="user_id",
                    )
                else:
                    sb.upsert(
                        "designers",
                        {
                            "user_id": user_id,
                            "fullName": clean_name,
                            "email": clean_email,
                            "phone": clean_whatsapp,
                            "role": "CAD Specialist",
                            "status": "Active",
                        },
                        on_conflict="user_id",
                    )
            except SupabaseError:
                pass

        session = sb.sign_in_with_password(clean_email, password)
        access_token = session.get("access_token")
        refresh_token = session.get("refresh_token", "")
        target = redirect_to if redirect_to.startswith("/") else "/"
        if "/portfolio/undefined" in target:
            target = target.replace("/portfolio/undefined", "/portfolio")
        if access_token:
            resp = RedirectResponse(url=target, status_code=303)
            set_session_cookie(resp, access_token, refresh_token)
            return resp
        return RedirectResponse(url=f"/auth/login?redirect={target}", status_code=303)
    except SupabaseError as exc:
        msg = str(exc)
        if "already" in msg.lower():
            msg = "This email is already registered. Please log in instead."
        return _err(msg)


@router.get("/auth/forgot")
async def forgot_page(request: Request):
    return templates.TemplateResponse(
        request,
        "auth/forgot.html",
        {"error": None, "success": False, "email": ""},
    )


@router.post("/auth/forgot")
async def forgot_submit(request: Request, email: str = Form(...)):
    clean_email = email.strip().lower()
    try:
        origin = get_app_origin(request)
        sb.reset_password_for_email(clean_email, f"{origin}/auth/callback?next=/auth/reset")
        return templates.TemplateResponse(
            request,
            "auth/forgot.html",
            {"error": None, "success": True, "email": clean_email},
        )
    except SupabaseError as exc:
        return templates.TemplateResponse(
            request,
            "auth/forgot.html",
            {"error": str(exc), "success": False, "email": clean_email},
            status_code=400,
        )


@router.get("/auth/reset")
async def reset_page(request: Request):
    user = get_current_user(request)
    return templates.TemplateResponse(
        request,
        "auth/reset.html",
        {
            "error": None,
            "success": False,
            "session_error": None if user else "Establish a recovery session from your email link first.",
            "has_session": bool(user),
        },
    )


@router.post("/auth/reset")
async def reset_submit(
    request: Request,
    password: str = Form(...),
    confirm_password: str = Form(...),
):
    from app.auth import get_session_tokens

    tokens = get_session_tokens(request)
    if not tokens:
        return templates.TemplateResponse(
            request,
            "auth/reset.html",
            {"error": None, "success": False, "session_error": "Your reset session has expired.", "has_session": False},
            status_code=401,
        )
    if password != confirm_password:
        return templates.TemplateResponse(
            request,
            "auth/reset.html",
            {"error": "Passwords do not match.", "success": False, "session_error": None, "has_session": True},
            status_code=400,
        )
    try:
        sb.update_user_password(tokens["access_token"], password)
        resp = templates.TemplateResponse(
            request,
            "auth/reset.html",
            {"error": None, "success": True, "session_error": None, "has_session": True},
        )
        clear_session_cookie(resp)
        return resp
    except SupabaseError as exc:
        return templates.TemplateResponse(
            request,
            "auth/reset.html",
            {"error": str(exc), "success": False, "session_error": None, "has_session": True},
            status_code=400,
        )


@router.get("/auth/verify")
async def verify_page(request: Request, email: str = ""):
    return templates.TemplateResponse(request, "auth/verify.html", {"email": email})


@router.get("/auth/verified")
async def verified_page(request: Request):
    return templates.TemplateResponse(request, "auth/verified.html", {})


@router.get("/auth/setup")
async def setup_page(request: Request, email: str = "", org_name: str = ""):
    return templates.TemplateResponse(
        request,
        "auth/setup.html",
        {"email": email, "org_name": org_name, "error": None, "success": False},
    )


@router.post("/auth/setup")
async def setup_submit(
    request: Request,
    password: str = Form(...),
    confirm_password: str = Form(...),
):
    from app.auth import get_session_tokens

    tokens = get_session_tokens(request)
    if not tokens:
        return templates.TemplateResponse(
            request,
            "auth/setup.html",
            {"email": "", "org_name": "", "error": "Invalid or expired invitation session.", "success": False},
            status_code=401,
        )
    if password != confirm_password or len(password) < 6:
        return templates.TemplateResponse(
            request,
            "auth/setup.html",
            {"email": "", "org_name": "", "error": "Passwords must match and be at least 6 characters.", "success": False},
            status_code=400,
        )
    try:
        sb.update_user_password(tokens["access_token"], password)
        return RedirectResponse(url="/designer?joined=true", status_code=303)
    except SupabaseError as exc:
        return templates.TemplateResponse(
            request,
            "auth/setup.html",
            {"email": "", "org_name": "", "error": str(exc), "success": False},
            status_code=400,
        )


@router.get("/auth/setup-gate")
async def setup_gate_page(request: Request, link: str = ""):
    return templates.TemplateResponse(request, "auth/setup_gate.html", {"link": link})


@router.get("/auth/callback")
async def auth_callback(
    request: Request,
    access_token: Optional[str] = None,
    refresh_token: Optional[str] = None,
    next: str = "/",
):
    if access_token:
        target = next if next.startswith("/") else "/"
        resp = RedirectResponse(url=target, status_code=303)
        set_session_cookie(resp, access_token, refresh_token or "")
        return resp
    return RedirectResponse(url=f"/auth/login?redirect={next}", status_code=303)


@router.post("/auth/logout")
@router.get("/auth/logout")
async def logout():
    resp = RedirectResponse(url="/auth/login", status_code=303)
    clear_session_cookie(resp)
    return resp
