from typing import Any, Dict, List, Optional
import requests
from app.config import settings


class SupabaseError(Exception):
    pass


class SupabaseClient:
    """Lightweight REST client for Supabase Auth and PostgREST."""

    def __init__(self) -> None:
        self.url = settings.SUPABASE_URL
        self.anon_key = settings.SUPABASE_ANON_KEY
        self.service_key = settings.SUPABASE_SERVICE_KEY

    def _auth_headers(self, access_token: Optional[str] = None, use_admin: bool = False) -> Dict[str, str]:
        if use_admin:
            if not self.service_key:
                raise SupabaseError("Missing SUPABASE_SECRET_KEY for admin operation.")
            key = self.service_key
            bearer = self.service_key
        else:
            key = self.anon_key or self.service_key
            bearer = access_token or key
        return {
            "apikey": key,
            "Authorization": f"Bearer {bearer}",
            "Content-Type": "application/json",
        }

    # --- Auth ---

    def sign_in_with_password(self, email: str, password: str) -> Dict[str, Any]:
        resp = requests.post(
            f"{self.url}/auth/v1/token?grant_type=password",
            headers=self._auth_headers(),
            json={"email": email.strip().lower(), "password": password},
            timeout=15,
        )
        data = resp.json() if resp.content else {}
        if not resp.ok:
            msg = data.get("error_description") or data.get("msg") or data.get("message") or "Invalid login credentials"
            raise SupabaseError(msg)
        return data

    def refresh_session(self, refresh_token: str) -> Dict[str, Any]:
        resp = requests.post(
            f"{self.url}/auth/v1/token?grant_type=refresh_token",
            headers=self._auth_headers(),
            json={"refresh_token": refresh_token},
            timeout=15,
        )
        data = resp.json() if resp.content else {}
        if not resp.ok:
            raise SupabaseError(data.get("error_description") or "Session refresh failed")
        return data

    def get_user(self, access_token: str) -> Optional[Dict[str, Any]]:
        if not access_token:
            return None
        resp = requests.get(
            f"{self.url}/auth/v1/user",
            headers=self._auth_headers(access_token=access_token),
            timeout=10,
        )
        if not resp.ok:
            return None
        return resp.json()

    # --- PostgREST CRUD ---

    def select(
        self,
        table: str,
        *,
        filters: Optional[Dict[str, str]] = None,
        order: Optional[str] = None,
        limit: Optional[int] = None,
        use_admin: bool = True,
        access_token: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        params: Dict[str, str] = {"select": "*"}
        if filters:
            params.update(filters)
        if order:
            params["order"] = order
        if limit is not None:
            params["limit"] = str(limit)

        resp = requests.get(
            f"{self.url}/rest/v1/{table}",
            headers=self._auth_headers(access_token=access_token, use_admin=use_admin),
            params=params,
            timeout=15,
        )
        if not resp.ok:
            raise SupabaseError(f"Select {table} failed: {resp.text}")
        return resp.json()

    def insert(
        self,
        table: str,
        payload: Dict[str, Any],
        *,
        use_admin: bool = True,
        access_token: Optional[str] = None,
    ) -> Dict[str, Any]:
        headers = self._auth_headers(access_token=access_token, use_admin=use_admin)
        headers["Prefer"] = "return=representation"
        resp = requests.post(
            f"{self.url}/rest/v1/{table}",
            headers=headers,
            json=payload,
            timeout=15,
        )
        if not resp.ok:
            raise SupabaseError(f"Insert {table} failed: {resp.text}")
        rows = resp.json()
        return rows[0] if isinstance(rows, list) and rows else payload

    def update(
        self,
        table: str,
        payload: Dict[str, Any],
        *,
        filters: Dict[str, str],
        use_admin: bool = True,
        access_token: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        headers = self._auth_headers(access_token=access_token, use_admin=use_admin)
        headers["Prefer"] = "return=representation"
        resp = requests.patch(
            f"{self.url}/rest/v1/{table}",
            headers=headers,
            params=filters,
            json=payload,
            timeout=15,
        )
        if not resp.ok:
            raise SupabaseError(f"Update {table} failed: {resp.text}")
        return resp.json()

    def delete(
        self,
        table: str,
        *,
        filters: Dict[str, str],
        use_admin: bool = True,
        access_token: Optional[str] = None,
    ) -> None:
        resp = requests.delete(
            f"{self.url}/rest/v1/{table}",
            headers=self._auth_headers(access_token=access_token, use_admin=use_admin),
            params=filters,
            timeout=15,
        )
        if not resp.ok:
            raise SupabaseError(f"Delete {table} failed: {resp.text}")

    # --- Domain helpers ---

    def read_db(self, user_id: str) -> Dict[str, Any]:
        if not user_id:
            return {"projects": [], "clients": [], "designers": [], "settings": {}, "products": [], "notifications": []}
        projects = self.select("projects", filters={"user_id": f"eq.{user_id}"}, order="createdAt.desc")
        designers = self.select("designers", filters={"user_id": f"eq.{user_id}"}, order="createdAt.desc")
        clients = self.select("clients", filters={"user_id": f"eq.{user_id}"}, order="createdAt.desc")
        settings_rows = self.select("settings", filters={"user_id": f"eq.{user_id}"}, limit=1)
        try:
            products = self.select("products", filters={"user_id": f"eq.{user_id}"}, order="created_at.desc")
        except SupabaseError:
            products = []
        try:
            notifications = self.select(
                "notifications",
                filters={"user_id": f"eq.{user_id}"},
                order="created_at.desc",
                limit=30,
            )
        except SupabaseError:
            notifications = []
        return {
            "projects": projects,
            "designers": designers,
            "clients": clients,
            "settings": settings_rows[0] if settings_rows else {},
            "products": products,
            "notifications": notifications,
        }


sb = SupabaseClient()
