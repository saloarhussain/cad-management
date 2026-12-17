import os
from pathlib import Path


def _load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
REPO_ROOT = PROJECT_ROOT.parent.parent

# Load environment variables from workspace .env files if not already set
for candidate in [
    PROJECT_ROOT / ".env.local",
    PROJECT_ROOT / ".env",
    REPO_ROOT / ".env.local",
    REPO_ROOT / ".env",
]:
    _load_env_file(candidate)


class Settings:
    SUPABASE_URL: str = os.getenv("NEXT_PUBLIC_SUPABASE_URL", "").rstrip("/")
    SUPABASE_ANON_KEY: str = os.getenv("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY", "")
    SUPABASE_SERVICE_KEY: str = (
        os.getenv("SUPABASE_SECRET_KEY")
        or os.getenv("SUPABASE_SERVICE_ROLE_KEY")
        or ""
    )
    SESSION_SECRET: str = (
        os.getenv("SESSION_SECRET")
        or os.getenv("SUPABASE_SECRET_KEY")
        or "cadonce-dev-session-secret-change-in-prod"
    )
    BASE_URL: str = os.getenv("NEXT_PUBLIC_BASE_URL", "https://cadonce.com")
    PLATFORM_NAME: str = "CADONCE"


settings = Settings()
