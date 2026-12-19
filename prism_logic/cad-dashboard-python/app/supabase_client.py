import base64
from concurrent.futures import ThreadPoolExecutor
import json
import threading
import time
from typing import Any, Dict, List, Optional
from urllib.parse import quote
import requests
from requests.adapters import HTTPAdapter
from app.config import settings


class SupabaseError(Exception):
    pass


def _jwt_is_expired(token: str) -> bool:
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return False
        payload = parts[1] + "=" * (-len(parts[1]) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload).decode("utf-8"))
        exp = claims.get("exp")
        return bool(exp and time.time() >= float(exp) - 10)
    except Exception:
        return False


class SupabaseClient:
    """Lightweight REST client for Supabase Auth and PostgREST."""

    def __init__(self) -> None:
        self.url = settings.SUPABASE_URL
        self.anon_key = settings.SUPABASE_ANON_KEY
        self.service_key = settings.SUPABASE_SERVICE_KEY
        self._http = requests.Session()
        adapter = HTTPAdapter(pool_connections=16, pool_maxsize=32)
        self._http.mount("https://", adapter)
        self._http.mount("http://", adapter)
        self._user_cache: Dict[str, tuple[float, Dict[str, Any]]] = {}
        self._cache_lock = threading.Lock()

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
        resp = self._http.post(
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
        resp = self._http.post(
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
        if not access_token or _jwt_is_expired(access_token):
            return None
        now = time.time()
        with self._cache_lock:
            cached = self._user_cache.get(access_token)
            if cached and cached[0] > now:
                return cached[1]
        resp = self._http.get(
            f"{self.url}/auth/v1/user",
            headers=self._auth_headers(access_token=access_token),
            timeout=10,
        )
        if not resp.ok:
            return None
        user_data = resp.json()
        with self._cache_lock:
            if len(self._user_cache) > 256:
                self._user_cache.clear()
            self._user_cache[access_token] = (now + 30.0, user_data)
        return user_data

    def reset_password_for_email(self, email: str, redirect_to: str) -> None:
        resp = requests.post(
            f"{self.url}/auth/v1/recover",
            headers=self._auth_headers(),
            json={"email": email.strip().lower(), "redirect_to": redirect_to},
            timeout=15,
        )
        if not resp.ok:
            data = resp.json() if resp.content else {}
            raise SupabaseError(data.get("msg") or data.get("message") or "Failed to send password reset email.")

    def update_user_password(self, access_token: str, password: str) -> Dict[str, Any]:
        resp = requests.put(
            f"{self.url}/auth/v1/user",
            headers=self._auth_headers(access_token=access_token),
            json={"password": password},
            timeout=15,
        )
        data = resp.json() if resp.content else {}
        if not resp.ok:
            raise SupabaseError(data.get("msg") or data.get("message") or "Failed to update password.")
        return data

    def admin_create_user(
        self,
        email: str,
        password: str,
        user_metadata: Optional[Dict[str, Any]] = None,
        email_confirm: bool = True,
    ) -> Dict[str, Any]:
        resp = requests.post(
            f"{self.url}/auth/v1/admin/users",
            headers=self._auth_headers(use_admin=True),
            json={
                "email": email.strip().lower(),
                "password": password,
                "email_confirm": email_confirm,
                "user_metadata": user_metadata or {},
            },
            timeout=15,
        )
        data = resp.json() if resp.content else {}
        if not resp.ok:
            msg = data.get("msg") or data.get("message") or data.get("error_description") or "User creation failed"
            raise SupabaseError(msg)
        return data

    def admin_get_user_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        if not user_id:
            return None
        resp = requests.get(
            f"{self.url}/auth/v1/admin/users/{user_id}",
            headers=self._auth_headers(use_admin=True),
            timeout=10,
        )
        if not resp.ok:
            return None
        return resp.json()

    def admin_list_users(self, page: int = 1, per_page: int = 200) -> List[Dict[str, Any]]:
        resp = requests.get(
            f"{self.url}/auth/v1/admin/users",
            headers=self._auth_headers(use_admin=True),
            params={"page": str(page), "per_page": str(per_page)},
            timeout=15,
        )
        if not resp.ok:
            return []
        data = resp.json() if resp.content else {}
        return data.get("users") or []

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

        resp = self._http.get(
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
        resp = self._http.post(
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
        resp = self._http.patch(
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
        resp = self._http.delete(
            f"{self.url}/rest/v1/{table}",
            headers=self._auth_headers(access_token=access_token, use_admin=use_admin),
            params=filters,
            timeout=15,
        )
        if not resp.ok:
            raise SupabaseError(f"Delete {table} failed: {resp.text}")

    def upsert(
        self,
        table: str,
        payload: Dict[str, Any],
        *,
        on_conflict: str = "user_id",
        use_admin: bool = True,
        access_token: Optional[str] = None,
    ) -> Dict[str, Any]:
        headers = self._auth_headers(access_token=access_token, use_admin=use_admin)
        headers["Prefer"] = "resolution=merge-duplicates,return=representation"
        resp = self._http.post(
            f"{self.url}/rest/v1/{table}",
            headers=headers,
            params={"on_conflict": on_conflict},
            json=payload,
            timeout=15,
        )
        if not resp.ok:
            raise SupabaseError(f"Upsert {table} failed: {resp.text}")
        rows = resp.json()
        return rows[0] if isinstance(rows, list) and rows else payload

    # --- Storage helpers ---

    def upload_storage_file(
        self,
        bucket: str,
        path: str,
        content: bytes,
        content_type: str = "application/octet-stream",
    ) -> str:
        clean_path = path.lstrip("/")
        headers = {
            "apikey": self.service_key or self.anon_key,
            "Authorization": f"Bearer {self.service_key or self.anon_key}",
            "Content-Type": content_type,
            "x-upsert": "true",
        }
        resp = requests.post(
            f"{self.url}/storage/v1/object/{bucket}/{clean_path}",
            headers=headers,
            data=content,
            timeout=60,
        )
        if not resp.ok:
            raise SupabaseError(f"Storage upload {bucket}/{clean_path} failed: {resp.text}")
        return clean_path

    def _encode_storage_path(self, path: str) -> str:
        clean_path = path.lstrip("/")
        return "/".join(quote(seg, safe="") for seg in clean_path.split("/"))

    def create_signed_upload_url(self, bucket: str, path: str) -> Dict[str, str]:
        clean_path = path.lstrip("/")
        encoded = self._encode_storage_path(clean_path)
        headers = self._auth_headers(use_admin=True)
        headers["x-upsert"] = "true"
        resp = requests.post(
            f"{self.url}/storage/v1/object/upload/sign/{bucket}/{encoded}",
            headers=headers,
            json={},
            timeout=15,
        )
        if not resp.ok:
            raise SupabaseError(f"Create signed upload URL for {bucket}/{clean_path} failed: {resp.text}")
        data = resp.json() if resp.content else {}
        rel_url = data.get("url") or ""
        if rel_url.startswith("/"):
            upload_url = f"{self.url}/storage/v1{rel_url}"
        elif rel_url.startswith("http"):
            upload_url = rel_url
        else:
            raise SupabaseError(f"Unexpected signed upload URL response: {data}")
        return {
            "upload_url": upload_url,
            "token": str(data.get("token") or ""),
            "path": clean_path,
        }

    def download_storage_file(self, bucket: str, path: str) -> bytes:
        clean_path = path.lstrip("/")
        encoded = self._encode_storage_path(clean_path)
        resp = requests.get(
            f"{self.url}/storage/v1/object/{bucket}/{encoded}",
            headers=self._auth_headers(use_admin=True),
            timeout=30,
        )
        if not resp.ok:
            raise SupabaseError(f"Storage download {bucket}/{clean_path} failed: {resp.text}")
        return resp.content

    def delete_storage_file(self, bucket: str, path: str) -> None:
        if not path:
            return
        clean_path = path.lstrip("/")
        resp = requests.delete(
            f"{self.url}/storage/v1/object/{bucket}",
            headers=self._auth_headers(use_admin=True),
            json={"prefixes": [clean_path]},
            timeout=15,
        )
        if not resp.ok:
            raise SupabaseError(f"Storage delete {bucket}/{clean_path} failed: {resp.text}")

    def create_signed_url(self, bucket: str, path: str, expires_in: int = 3600) -> str:
        if not path:
            return ""
        clean_path = path.lstrip("/")
        encoded = self._encode_storage_path(clean_path)
        resp = requests.post(
            f"{self.url}/storage/v1/object/sign/{bucket}/{encoded}",
            headers=self._auth_headers(use_admin=True),
            json={"expiresIn": expires_in},
            timeout=15,
        )
        if not resp.ok:
            return ""
        data = resp.json() if resp.content else {}
        signed = data.get("signedURL") or data.get("signedUrl") or ""
        if signed.startswith("/"):
            return f"{self.url}/storage/v1{signed}"
        if signed.startswith("http"):
            return signed
        return ""

    def get_public_url(self, bucket: str, path: str) -> str:
        clean_path = path.lstrip("/")
        return f"{self.url}/storage/v1/object/public/{bucket}/{clean_path}"

    # --- Domain helpers ---

    def read_db(self, user_id: str) -> Dict[str, Any]:
        if not user_id:
            return {"projects": [], "clients": [], "designers": [], "settings": {}, "products": [], "notifications": []}

        def _safe_products() -> List[Dict[str, Any]]:
            try:
                return self.select("products", filters={"user_id": f"eq.{user_id}"}, order="created_at.desc")
            except SupabaseError:
                return []

        def _safe_notifications() -> List[Dict[str, Any]]:
            try:
                return self.select(
                    "notifications",
                    filters={"user_id": f"eq.{user_id}"},
                    order="created_at.desc",
                    limit=30,
                )
            except SupabaseError:
                return []

        with ThreadPoolExecutor(max_workers=6) as pool:
            f_projects = pool.submit(self.select, "projects", filters={"user_id": f"eq.{user_id}"}, order="createdAt.desc")
            f_designers = pool.submit(self.select, "designers", filters={"user_id": f"eq.{user_id}"}, order="createdAt.desc")
            f_clients = pool.submit(self.select, "clients", filters={"user_id": f"eq.{user_id}"}, order="createdAt.desc")
            f_settings = pool.submit(self.select, "settings", filters={"user_id": f"eq.{user_id}"}, limit=1)
            f_products = pool.submit(_safe_products)
            f_notifs = pool.submit(_safe_notifications)

            projects = f_projects.result()
            designers = f_designers.result()
            clients = f_clients.result()
            settings_rows = f_settings.result()
            products = f_products.result()
            notifications = f_notifs.result()

        return {
            "projects": projects,
            "designers": designers,
            "clients": clients,
            "settings": settings_rows[0] if settings_rows else {},
            "products": products,
            "notifications": notifications,
        }


sb = SupabaseClient()
