"""Entry point: ``python -m bot``."""

from __future__ import annotations

import logging

from telegram import BotCommand
from telegram.ext import Application, ApplicationBuilder

from . import handlers
from .config import Settings, load_settings
from .providers import build_provider
from .storage import Storage

log = logging.getLogger(__name__)

COMMANDS = [
    BotCommand("start", "What this bot does"),
    BotCommand("book", "Book step by step"),
    BotCommand("history", "Your recent searches"),
    BotCommand("help", "How to phrase a request"),
    BotCommand("cancel", "Abandon the current booking"),
]


async def _post_init(application: Application) -> None:
    await application.bot.set_my_commands(COMMANDS)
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
    application.bot_data["settings"] = settings
    application.bot_data["provider"] = build_provider(settings)
    application.bot_data["storage"] = Storage(settings.database_path)
    handlers.register(application)
    return application


def main() -> None:
    logging.basicConfig(
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
        level=logging.INFO,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)

    settings = load_settings()
    log.info(
        "search backend: %s",
        "Booking.com Demand API" if settings.demand_api_enabled else "deep links + OpenStreetMap",
    )

    application = build_application(settings)
    application.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
