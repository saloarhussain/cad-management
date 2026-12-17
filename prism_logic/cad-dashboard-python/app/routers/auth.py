from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from app.auth import clear_session_cookie, get_current_user, set_session_cookie
from app.config import BASE_DIR
from app.supabase_client import SupabaseError, sb

router = APIRouter()
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


@router.get("/auth/login")
async def login_page(request: Request, redirect: str = "/"):
    if get_current_user(request):
        return RedirectResponse(url=redirect or "/", status_code=303)
    return templates.TemplateResponse(
        request,
        "auth/login.html",
        {"redirect_to": redirect or "/", "error": None, "email": ""},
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


@router.post("/auth/logout")
@router.get("/auth/logout")
async def logout():
    resp = RedirectResponse(url="/auth/login", status_code=303)
    clear_session_cookie(resp)
    return resp
