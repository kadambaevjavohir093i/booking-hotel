"""Telegram command, conversation and message handlers."""

from __future__ import annotations

import logging
from dataclasses import replace

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    ReplyKeyboardRemove,
    Update,
)
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from .config import Settings
from .formatting import escape_html, request_header, results_message
from .parsing import BookingRequest, ParseError, parse_request
from .providers.base import SearchQuery
from .storage import Storage

log = logging.getLogger(__name__)

ASK_ADDRESS, ASK_NIGHTS, ASK_BEDS = range(3)

WELCOME = (
    "👋 <b>Hotel booking assistant</b>\n\n"
    "Send me the hotel or address, how many nights and how many beds — all in one "
    "message. For example:\n\n"
    "<code>Hilton Garden Inn, 780 Mission St San Francisco, 3 nights, 2 beds</code>\n"
    "<code>Amir Temur ko'chasi 15, Tashkent, 4 kun, 2 krovat</code>\n"
    "<code>ул. Пушкина 10, Москва, 2 ночи, 1 кровать, с 12 сентября</code>\n\n"
    "I look up what is actually there, then send you Booking.com links with your "
    "dates, rooms and guests already filled in.\n\n"
    "Commands: /book (step by step) · /history · /help"
)

HELP = (
    "<b>How to use me</b>\n\n"
    "One message is enough — include:\n"
    "• the hotel name or street address\n"
    "• how many nights (<code>3 nights</code>, <code>4 kun</code>, <code>2 ночи</code>)\n"
    "• how many beds (<code>2 beds</code>, <code>3 кровати</code>)\n"
    "• optionally a start date (<code>from 12 Sept</code>, <code>tomorrow</code>)\n\n"
    "Defaults if you leave something out: check-in tomorrow, 1 night, 1 bed.\n\n"
    "<b>What I can and cannot do</b>\n"
    "I find the properties and prepare the Booking.com page for you. I do not "
    "enter your card or confirm the reservation — Booking.com has no public API "
    "for that, and I am not going to type your payment details into a website on "
    "your behalf. The last tap is yours.\n\n"
    "/book — answer three questions instead of typing one message\n"
    "/history — your last searches\n"
    "/cancel — abandon the current step-by-step booking"
)


def _authorised(settings: Settings, update: Update) -> bool:
    if not settings.allowed_user_ids:
        return True
    user = update.effective_user
    return bool(user and user.id in settings.allowed_user_ids)


def _keyboard(result, request: BookingRequest) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(f"{index}. {hotel.name[:48]}", url=hotel.url)]
        for index, hotel in enumerate(result.hotels, start=1)
    ]
    rows.append(
        [InlineKeyboardButton("🔍 See all results on Booking.com", url=result.search_url)]
    )
    return InlineKeyboardMarkup(rows)


async def _run_search(update: Update, context: ContextTypes.DEFAULT_TYPE, request: BookingRequest) -> None:
    settings: Settings = context.bot_data["settings"]
    provider = context.bot_data["provider"]
    storage: Storage = context.bot_data["storage"]
    message = update.effective_message

    status = await message.reply_html(
        request_header(request) + "\n\n⏳ Looking that up…"
    )

    query = SearchQuery(
        address=request.address,
        checkin=request.checkin_date,
        checkout=request.checkout_date,
        adults=request.adults,
        rooms=request.rooms,
        currency=settings.default_currency,
        language=settings.default_language,
        limit=settings.max_results,
    )

    try:
        result = await provider.search(query)
    except Exception:  # noqa: BLE001 - never let a lookup kill the handler
        log.exception("search failed for %r", request.address)
        await status.edit_text(
            "Something went wrong while searching. Try again in a moment.",
        )
        return

    user = update.effective_user
    try:
        storage.record(
            user_id=user.id if user else 0,
            username=user.username if user else None,
            raw_message=message.text or "",
            request=request,
            provider=result.provider,
            search_url=result.search_url,
            hotels=result.hotels,
        )
    except Exception:  # noqa: BLE001 - logging a search must never block the reply
        log.exception("could not store request")

    await status.edit_text(
        results_message(request, result),
        parse_mode=ParseMode.HTML,
        reply_markup=_keyboard(result, request),
        disable_web_page_preview=True,
    )


# --- commands ---------------------------------------------------------------


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_html(WELCOME, disable_web_page_preview=True)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_html(HELP, disable_web_page_preview=True)


async def history(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.bot_data["storage"]
    user = update.effective_user
    rows = storage.history(user.id if user else 0)
    if not rows:
        await update.effective_message.reply_text("No searches yet.")
        return

    lines = ["<b>Your recent searches</b>", ""]
    for row in rows:
        lines.append(
            f"• <b>{escape_html(row['address'])}</b> — {row['nights']} night(s), "
            f"{row['beds']} bed(s)\n  {row['checkin']} → {row['checkout']}"
        )
    await update.effective_message.reply_html("\n".join(lines), disable_web_page_preview=True)


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: Settings = context.bot_data["settings"]
    if not _authorised(settings, update):
        await update.effective_message.reply_text("This bot is private.")
        return

    text = update.effective_message.text or ""
    try:
        request = parse_request(text)
    except ParseError:
        await update.effective_message.reply_html(
            "I could not find an address in that. Send something like:\n\n"
            "<code>Radisson Blu, Tashkent, 3 nights, 2 beds</code>\n\n"
            "or use /book to go step by step."
        )
        return

    await _run_search(update, context, request)


# --- step-by-step conversation ---------------------------------------------


async def book_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    settings: Settings = context.bot_data["settings"]
    if not _authorised(settings, update):
        await update.effective_message.reply_text("This bot is private.")
        return ConversationHandler.END

    context.user_data.pop("draft", None)
    await update.effective_message.reply_html(
        "🏨 Which hotel or address? (You can add a start date, e.g. "
        "<code>Hotel Uzbekistan, Tashkent, from 12 Sept</code>.)",
        reply_markup=ReplyKeyboardRemove(),
    )
    return ASK_ADDRESS


async def book_address(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = (update.effective_message.text or "").strip()
    try:
        draft = parse_request(text)
    except ParseError:
        await update.effective_message.reply_text(
            "That does not look like an address. Try again, or /cancel."
        )
        return ASK_ADDRESS

    context.user_data["draft"] = draft
    await update.effective_message.reply_text("📅 How many nights?")
    return ASK_NIGHTS


async def book_nights(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = (update.effective_message.text or "").strip()
    nights = _first_int(text)
    if nights is None or not 1 <= nights <= 30:
        await update.effective_message.reply_text("Give me a number of nights between 1 and 30.")
        return ASK_NIGHTS

    draft: BookingRequest = context.user_data["draft"]
    context.user_data["draft"] = replace(draft, nights=nights)
    await update.effective_message.reply_text("🛏 How many beds?")
    return ASK_BEDS


async def book_beds(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = (update.effective_message.text or "").strip()
    beds = _first_int(text)
    if beds is None or not 1 <= beds <= 30:
        await update.effective_message.reply_text("Give me a number of beds between 1 and 30.")
        return ASK_BEDS

    draft: BookingRequest = context.user_data.pop("draft")
    request = replace(draft, beds=beds, rooms=min(draft.rooms, beds))
    await _run_search(update, context, request)
    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.pop("draft", None)
    await update.effective_message.reply_text("Cancelled.", reply_markup=ReplyKeyboardRemove())
    return ConversationHandler.END


def _first_int(text: str) -> int | None:
    import re

    match = re.search(r"\d{1,3}", text)
    return int(match.group()) if match else None


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.exception("unhandled error", exc_info=context.error)


def register(application: Application) -> None:
    conversation = ConversationHandler(
        entry_points=[CommandHandler("book", book_start)],
        states={
            ASK_ADDRESS: [MessageHandler(filters.TEXT & ~filters.COMMAND, book_address)],
            ASK_NIGHTS: [MessageHandler(filters.TEXT & ~filters.COMMAND, book_nights)],
            ASK_BEDS: [MessageHandler(filters.TEXT & ~filters.COMMAND, book_beds)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("history", history))
    application.add_handler(conversation)
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    application.add_error_handler(on_error)
