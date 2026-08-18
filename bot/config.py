"""Runtime configuration, read once from the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()


def _flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    """Everything the bot needs to run.

    Only ``telegram_token`` is required. Without Demand API credentials the bot
    falls back to the deep-link provider, which needs no keys at all.
    """

    telegram_token: str
    database_path: str = "data/bookings.db"
    default_currency: str = "USD"
    default_language: str = "en-gb"

    # Booking.com affiliate id (``aid``). Optional: it only tags the outgoing
    # links so a partner gets credited for the referral.
    affiliate_id: str | None = None

    # Booking.com Demand API v3 (partner accreditation required).
    demand_api_key: str | None = None
    demand_api_affiliate_id: str | None = None
    demand_api_base_url: str = "https://demandapi.booking.com/3.1"

    # Nominatim (OpenStreetMap) asks every client to identify itself.
    geocoder_url: str = "https://nominatim.openstreetmap.org/search"
    user_agent: str = "hotel-booking-telegram-bot/0.1 (+https://github.com/kadambaevjavohir093i/booking-hotel)"

    http_timeout: float = 20.0
    max_results: int = 5

    # Chat ids allowed to use the bot. Empty means "anyone".
    allowed_user_ids: frozenset[int] = field(default_factory=frozenset)

    @property
    def demand_api_enabled(self) -> bool:
        return bool(self.demand_api_key and self.demand_api_affiliate_id)


def load_settings() -> Settings:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError(
            "TELEGRAM_BOT_TOKEN is not set. Copy .env.example to .env and put "
            "the token you got from @BotFather in it."
        )

    raw_allowed = os.getenv("ALLOWED_USER_IDS", "")
    allowed: set[int] = set()
    for chunk in raw_allowed.replace(";", ",").split(","):
        chunk = chunk.strip()
        if chunk:
            try:
                allowed.add(int(chunk))
            except ValueError:
                continue

    return Settings(
        telegram_token=token,
        database_path=os.getenv("DATABASE_PATH", "data/bookings.db"),
        default_currency=os.getenv("DEFAULT_CURRENCY", "USD").upper(),
        default_language=os.getenv("DEFAULT_LANGUAGE", "en-gb"),
        affiliate_id=os.getenv("BOOKING_AFFILIATE_ID") or None,
        demand_api_key=os.getenv("BOOKING_DEMAND_API_KEY") or None,
        demand_api_affiliate_id=os.getenv("BOOKING_DEMAND_AFFILIATE_ID") or None,
        demand_api_base_url=os.getenv(
            "BOOKING_DEMAND_API_URL", "https://demandapi.booking.com/3.1"
        ).rstrip("/"),
        http_timeout=float(os.getenv("HTTP_TIMEOUT", "20")),
        max_results=_int("MAX_RESULTS", 5),
        allowed_user_ids=frozenset(allowed),
    )
