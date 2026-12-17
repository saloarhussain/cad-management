from typing import Any, Dict, Optional
from fastapi import Request, Response
from fastapi.responses import RedirectResponse
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from app.config import settings
from app.supabase_client import SupabaseError, sb

COOKIE_NAME = "cadonce_session"
SESSION_MAX_AGE = 60 * 60 * 24 * 14  # 14 days

_serializer = URLSafeTimedSerializer(settings.SESSION_SECRET)


def set_session_cookie(response: Response, access_token: str, refresh_token: str) -> None:
    token = _serializer.dumps({"access_token": access_token, "refresh_token": refresh_token})
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=COOKIE_NAME, path="/")


def get_session_tokens(request: Request) -> Optional[Dict[str, str]]:
    raw = request.cookies.get(COOKIE_NAME)
    if not raw:
        return None
    try:
        data = _serializer.loads(raw, max_age=SESSION_MAX_AGE)
        if isinstance(data, dict) and data.get("access_token"):
            return data
    except (BadSignature, SignatureExpired):
        return None
    return None


def get_current_user(request: Request) -> Optional[Dict[str, Any]]:
    tokens = get_session_tokens(request)
    if not tokens:
        return None

    user = sb.get_user(tokens["access_token"])
    if user:
        return user

    refresh_token = tokens.get("refresh_token")
    if refresh_token:
        try:
            refreshed = sb.refresh_session(refresh_token)
            new_access = refreshed.get("access_token")
            new_refresh = refreshed.get("refresh_token") or refresh_token
            if new_access:
                request.state.refreshed_tokens = (new_access, new_refresh)
                return refreshed.get("user") or sb.get_user(new_access)
        except SupabaseError:
            return None
    return None


def require_user_or_redirect(request: Request) -> Dict[str, Any]:
    user = get_current_user(request)
    if not user:
        raise _AuthRedirectException(f"/auth/login?redirect={request.url.path}")
    return user


class _AuthRedirectException(Exception):
    def __init__(self, location: str) -> None:
        self.location = location


def auth_redirect_handler(request: Request, exc: _AuthRedirectException) -> RedirectResponse:
    return RedirectResponse(url=exc.location, status_code=303)
