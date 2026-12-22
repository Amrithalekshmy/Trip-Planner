"""
All settings come from environment variables (or a .env file in the project root).
Nothing secret is ever hard-coded. Copy .env.example to .env and fill in what you have.
Every key is optional: the app still works without them, using its offline fallbacks.
"""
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


def ai_credentials_present() -> bool:
    """API key in env, or an `ant auth login` profile on disk."""
    if ANTHROPIC_API_KEY or _get("ANTHROPIC_AUTH_TOKEN"):
        return True
    cfg = Path(os.getenv("ANTHROPIC_CONFIG_DIR", Path.home() / ".config" / "anthropic"))
    return (cfg / "credentials").exists() or (cfg / "config.json").exists()


def ai_available() -> bool:
    return AI_ENABLED_FLAG and ai_credentials_present()
