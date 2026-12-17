from typing import Any, Dict, Optional
from fastapi import Request
from app.services.invoice import normalize_seller_org_settings
from app.supabase_client import SupabaseError, sb


def build_shell_context(
    user: Optional[Dict[str, Any]],
    active_nav: str = "",
    db: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build shared chrome context (org, notifications, plan, points) for templates."""
    if not user:
        return {
            "user": None,
            "org": {},
            "active_nav": active_nav,
            "plan_name": "Free",
            "points": 0,
            "notifications": [],
            "unread_count": 0,
            "is_designer": False,
        }

    data = db if db is not None else sb.read_db(user["id"])
    org = normalize_seller_org_settings(data.get("settings"))
    notifications = data.get("notifications") or []
    unread_count = sum(1 for n in notifications if not n.get("is_read"))
    sub = (data.get("settings") or {}).get("subscription") or {}
    meta = user.get("user_metadata") or {}
    role = str(meta.get("role") or "").lower()
    return {
        "user": user,
        "org": org,
        "active_nav": active_nav,
        "plan_name": sub.get("plan") or "Free",
        "points": org.get("pointsBalance") or 0,
        "notifications": notifications,
        "unread_count": unread_count,
        "is_designer": role == "designer",
        "db": data,
    }


def is_designer_user(user: Optional[Dict[str, Any]]) -> bool:
    if not user:
        return False
    meta = user.get("user_metadata") or {}
    return str(meta.get("role") or "").lower() == "designer"


def get_app_origin(request: Request) -> str:
    """Resolve external origin cleanly for OAuth/redirect links."""
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme or "http"
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}".rstrip("/")


def is_founder_user(user: Optional[Dict[str, Any]]) -> bool:
    if not user:
        return False
    email = str(user.get("email") or "").lower()
    role = str((user.get("user_metadata") or {}).get("role") or "").lower()
    return email == "saloarhussain@gmail.com" or role == "admin"


def resolve_designer_projects(user: Dict[str, Any]) -> Dict[str, Any]:
    """Load projects assigned to a designer across organizations."""
    email = str(user.get("email") or "").strip().lower()
    designers = []
    if email:
        try:
            designers = sb.select("designers", filters={"email": f"ilike.{email}"})
        except SupabaseError:
            designers = []

    projects = []
    try:
        projects.extend(sb.select("projects", filters={"user_id": f"eq.{user['id']}"}, order="createdAt.desc"))
    except SupabaseError:
        pass

    seen_ids = {str(p.get("id")) for p in projects}
    for d in designers:
        full_name = d.get("fullName")
        if full_name:
            try:
                assigned = sb.select("projects", filters={"designer": f"eq.{full_name}"}, order="createdAt.desc")
                for p in assigned:
                    if str(p.get("id")) not in seen_ids:
                        projects.append(p)
                        seen_ids.add(str(p.get("id")))
            except SupabaseError:
                pass

    return {"designers": designers, "designer": designers[0] if designers else None, "projects": projects}
