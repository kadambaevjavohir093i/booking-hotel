"""Entry point: ``python -m bot``."""

from __future__ import annotations

import logging

from telegram import BotCommand
from telegram.ext import Application, ApplicationBuilder

from . import handlers
from .booking import BookingEngine
from .config import Settings, load_settings
from .providers import build_provider
from .providers.ratehawk import RateHawkProvider
from .storage import Storage

log = logging.getLogger(__name__)

SEARCH_COMMANDS = [
    BotCommand("start", "What this bot does"),
    BotCommand("book", "Search step by step"),
    BotCommand("history", "Your recent searches"),
    BotCommand("help", "How to phrase a request"),
    BotCommand("cancel", "Abandon the current step"),
]

BOOKING_COMMANDS = [
    BotCommand("start", "What this bot does"),
    BotCommand("setup", "Who the reservation is for"),
    BotCommand("book", "Book step by step"),
    BotCommand("orders", "Your bookings"),
    BotCommand("cancel_order", "Cancel a booking"),
    BotCommand("history", "Your recent searches"),
    BotCommand("help", "How to phrase a request"),
    BotCommand("cancel", "Abandon the current step"),
]


async def _post_init(application: Application) -> None:
    settings: Settings = application.bot_data["settings"]
    await application.bot.set_my_commands(
        BOOKING_COMMANDS if settings.can_book else SEARCH_COMMANDS
    )
    me = await application.bot.get_me()
    log.info("started as @%s", me.username)


async def _post_shutdown(application: Application) -> None:
    provider = application.bot_data.get("provider")
    if provider is not None and hasattr(provider, "aclose"):
        await provider.aclose()


def build_application(settings: Settings) -> Application:
    application = (
        ApplicationBuilder()
        .token(settings.telegram_token)
        .post_init(_post_init)
        .post_shutdown(_post_shutdown)
        .build()
    )
    provider = build_provider(settings)
    application.bot_data["settings"] = settings
    application.bot_data["provider"] = provider
    application.bot_data["storage"] = Storage(settings.database_path)
    if isinstance(provider, RateHawkProvider):
        application.bot_data["engine"] = BookingEngine(provider, settings)
    handlers.register(application)
    return application


def main() -> None:
    logging.basicConfig(
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
        level=logging.INFO,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)

    settings = load_settings()

    if settings.ratehawk_enabled:
        mode = "RateHawk (can book and pay)"
        if settings.ratehawk_dry_run:
            log.warning("RATEHAWK_DRY_RUN is on — bookings stop before payment")
        if settings.auto_confirm and not settings.ratehawk_dry_run:
            log.warning(
                "AUTO_CONFIRM is on — messages will be booked and paid with no confirmation"
            )
    elif settings.demand_api_enabled:
        mode = "Booking.com Demand API (search only)"
    else:
        mode = "deep links + OpenStreetMap (search only)"
    log.info("backend: %s", mode)

    application = build_application(settings)
    application.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
