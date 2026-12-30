"""Settings loaded from environment variables / .env. All API keys are optional."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _get(name: str) -> str:
    return os.getenv(name, "").strip()


# AI vibe search + itineraries (Anthropic API). Either ANTHROPIC_API_KEY or `ant auth login`.
ANTHROPIC_API_KEY = _get("ANTHROPIC_API_KEY")
AI_MODEL = _get("AI_MODEL") or "claude-opus-5-5"
# set AI_ENABLED=false to force the offline engine (handy for demos without credits)
AI_ENABLED_FLAG = _get("AI_ENABLED").lower() not in ("0", "false", "no", "off")

# Google Maps Platform: Maps JavaScript API (browser) + Places API (New) (server)
GOOGLE_MAPS_API_KEY = _get("GOOGLE_MAPS_API_KEY")

# Travelpayouts / Aviasales Data API: cached cheapest flight prices
TRAVELPAYOUTS_TOKEN = _get("TRAVELPAYOUTS_TOKEN")
TRAVELPAYOUTS_MARKER = _get("TRAVELPAYOUTS_MARKER")  # optional affiliate id for booking links


# Database: a local SQLite file by default (data/ is git-ignored)
DATABASE_URL = _get("DATABASE_URL") or "sqlite:///data/tripplanner.db"
# hosted Postgres providers hand out postgres:// URLs; SQLAlchemy needs the driver named
for prefix in ("postgres://", "postgresql://"):
    if DATABASE_URL.startswith(prefix):
        DATABASE_URL = "postgresql+psycopg://" + DATABASE_URL.removeprefix(prefix)

# Set COOKIE_SECURE=true when the site runs on https (cookies then only travel over https)
COOKIE_SECURE = _get("COOKIE_SECURE").lower() in ("1", "true", "yes")


def _load_secret_key() -> str:
    """Signs login cookies. From .env if set, otherwise generated once and kept in data/."""
    key = _get("SECRET_KEY")
    if key:
        return key
    path = ROOT / "data" / "secret.key"
    if path.exists():
        return path.read_text().strip()
    import secrets
    path.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_urlsafe(48)
    path.write_text(key)
    return key


SECRET_KEY = _load_secret_key()


def ai_credentials_present() -> bool:
    """API key in env, or an `ant auth login` profile on disk."""
    if ANTHROPIC_API_KEY or _get("ANTHROPIC_AUTH_TOKEN"):
        return True
    cfg = Path(os.getenv("ANTHROPIC_CONFIG_DIR", Path.home() / ".config" / "anthropic"))
    return (cfg / "credentials").exists() or (cfg / "config.json").exists()


def ai_available() -> bool:
    return AI_ENABLED_FLAG and ai_credentials_present()
