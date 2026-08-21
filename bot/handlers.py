"""Telegram command, conversation and message handlers."""

from __future__ import annotations

import logging
import re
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
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from . import booking_flow
from .booking import GuestProfile
from .config import Settings
from .formatting import escape_html, request_header, results_message
from .parsing import BookingRequest, ParseError, parse_request
from .providers.base import SearchQuery
from .providers.ratehawk import RateHawkError
from .storage import Storage

log = logging.getLogger(__name__)

ASK_ADDRESS, ASK_NIGHTS, ASK_BEDS = range(3)
ASK_FIRST, ASK_LAST, ASK_EMAIL, ASK_PHONE = range(10, 14)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
PHONE_RE = re.compile(r"^\+?\d[\d\s().-]{5,20}$")

SEARCH_WELCOME = (
    "👋 <b>Hotel booking assistant</b>\n\n"
    "Send me the hotel or address, how many days and how many beds — all in one "
    "message. For example:\n\n"
    "<code>Hilton Garden Inn, 780 Mission St San Francisco, 3 days, 2 beds</code>\n"
    "<code>Amir Temur ko'chasi 15, Tashkent, 4 kun, 2 krovat</code>\n\n"
    "I look up what is actually there, then send you Booking.com links with your "
    "dates, rooms and guests already filled in.\n\n"
    "Commands: /book (step by step) · /history · /help"
)

BOOKING_WELCOME = (
    "👋 <b>Hotel booking assistant</b>\n\n"
    "Send me an address and how many days, and I will find a room, book it and "
    "pay for it from your RateHawk deposit.\n\n"
    "<code>Amir Temur ko'chasi 15, Tashkent, 3 days, 2 beds</code>\n"
    "<code>780 Mission St San Francisco, 2 days</code>\n\n"
    "Days count from today unless you name a date. First run /setup once so I "
    "know whose name the reservation goes in.\n\n"
    "Commands: /setup · /orders · /cancel_order · /help"
)

SEARCH_HELP = (
    "<b>How to use me</b>\n\n"
    "One message is enough — include:\n"
    "• the hotel name or street address\n"
    "• how many days (<code>3 days</code>, <code>4 kun</code>, <code>2 ночи</code>)\n"
    "• how many beds (<code>2 beds</code>, <code>3 кровати</code>)\n"
    "• optionally a start date (<code>from 12 Sept</code>, <code>tomorrow</code>)\n\n"
    "Defaults: check-in today, 1 night, 1 bed.\n\n"
    "<b>What I can and cannot do right now</b>\n"
    "I am running in search mode: I find properties and prepare the Booking.com "
    "page, but I cannot complete the reservation. Add RateHawk credentials "
    "(<code>RATEHAWK_KEY_ID</code> and <code>RATEHAWK_KEY</code>) and I can book "
    "and pay directly.\n\n"
    "/book — answer three questions instead of typing one message\n"
    "/history — your last searches"
)

BOOKING_HELP = (
    "<b>How to use me</b>\n\n"
    "Send one message with the address and how many days:\n\n"
    "<code>Hyatt Regency, Tashkent, 3 days, 2 beds</code>\n\n"
    "Days count from today unless you name a date. I search live RateHawk rates, "
    "pick the cheapest room that still allows free cancellation, show you the "
    "price, and book it when you tap confirm. Payment comes off your RateHawk "
    "deposit balance — no card is ever entered here.\n\n"
    "<b>Commands</b>\n"
    "/setup — who the reservation is for (needed once)\n"
    "/orders — your bookings\n"
    "/cancel_order &lt;reference&gt; — cancel one\n"
    "/history — past searches\n"
    "/cancel — abandon the current step\n\n"
    "<b>Safety rails</b>\n"
    "Every booking shows the price and waits for your tap unless "
    "<code>AUTO_CONFIRM</code> is on. Anything above "
    "<code>MAX_BOOKING_AMOUNT</code> is refused. If the price moves between the "
    "quote and payment, I abandon the booking instead of paying more."
)


def _welcome(settings: Settings) -> str:
    return BOOKING_WELCOME if settings.can_book else SEARCH_WELCOME


def _help(settings: Settings) -> str:
    return BOOKING_HELP if settings.can_book else SEARCH_HELP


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
    settings: Settings = context.bot_data["settings"]
    await update.effective_message.reply_html(_welcome(settings), disable_web_page_preview=True)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: Settings = context.bot_data["settings"]
    await update.effective_message.reply_html(_help(settings), disable_web_page_preview=True)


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
        request = parse_request(
            text, default_offset_days=settings.default_checkin_offset_days
        )
    except ParseError:
        await update.effective_message.reply_html(
            "I could not find an address in that. Send something like:\n\n"
            "<code>Radisson Blu, Tashkent, 3 nights, 2 beds</code>\n\n"
            "or use /book to go step by step."
        )
        return

    if settings.can_book:
        await booking_flow.start_booking(update, context, request)
    else:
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
    settings: Settings = context.bot_data["settings"]
    if settings.can_book:
        await booking_flow.start_booking(update, context, request)
    else:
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


# --- guest profile ----------------------------------------------------------


async def setup_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    settings: Settings = context.bot_data["settings"]
    if not _authorised(settings, update):
        await update.effective_message.reply_text("This bot is private.")
        return ConversationHandler.END

    storage: Storage = context.bot_data["storage"]
    existing = storage.get_profile(update.effective_user.id)
    prefix = ""
    if existing:
        prefix = (
            f"Current profile: <b>{escape_html(existing.first_name)} "
            f"{escape_html(existing.last_name)}</b>, {escape_html(existing.email)}\n\n"
        )

    context.user_data["profile_draft"] = {}
    await update.effective_message.reply_html(
        prefix
        + "Reservations need a guest name exactly as it appears on the passport.\n\n"
        "What is the guest's <b>first name</b>?",
        reply_markup=ReplyKeyboardRemove(),
    )
    return ASK_FIRST


async def setup_first(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    name = (update.effective_message.text or "").strip()
    if not _valid_name(name):
        await update.effective_message.reply_text("Use Latin letters only, please. First name?")
        return ASK_FIRST
    context.user_data["profile_draft"]["first_name"] = name
    await update.effective_message.reply_text("Last name?")
    return ASK_LAST


async def setup_last(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    name = (update.effective_message.text or "").strip()
    if not _valid_name(name):
        await update.effective_message.reply_text("Use Latin letters only, please. Last name?")
        return ASK_LAST
    context.user_data["profile_draft"]["last_name"] = name
    await update.effective_message.reply_text("Email for the confirmation voucher?")
    return ASK_EMAIL


async def setup_email(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    email = (update.effective_message.text or "").strip()
    if not EMAIL_RE.match(email):
        await update.effective_message.reply_text("That is not a valid email. Try again.")
        return ASK_EMAIL
    context.user_data["profile_draft"]["email"] = email
    await update.effective_message.reply_text("Phone number, with country code?")
    return ASK_PHONE


async def setup_phone(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    phone = (update.effective_message.text or "").strip()
    if not PHONE_RE.match(phone):
        await update.effective_message.reply_text(
            "That does not look like a phone number. Include the country code, e.g. +998901234567."
        )
        return ASK_PHONE

    draft = context.user_data.pop("profile_draft")
    profile = GuestProfile(
        first_name=draft["first_name"],
        last_name=draft["last_name"],
        email=draft["email"],
        phone=re.sub(r"[^\d+]", "", phone),
    )

    storage: Storage = context.bot_data["storage"]
    storage.save_profile(update.effective_user.id, profile)

    await update.effective_message.reply_html(
        "✅ Saved.\n\n"
        f"<b>{escape_html(profile.first_name)} {escape_html(profile.last_name)}</b>\n"
        f"{escape_html(profile.email)} · {escape_html(profile.phone)}\n\n"
        "Now send me an address and how many days, for example:\n"
        "<code>Hyatt Regency Tashkent, 3 days, 2 beds</code>"
    )
    return ConversationHandler.END


def _valid_name(name: str) -> bool:
    """RateHawk wants Latin names matching the travel document."""
    return bool(re.fullmatch(r"[A-Za-z][A-Za-z '\-]{0,48}", name or ""))


async def forget(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    storage: Storage = context.bot_data["storage"]
    storage.delete_profile(update.effective_user.id)
    await update.effective_message.reply_text(
        "Guest profile deleted. Run /setup before booking again."
    )


# --- orders -----------------------------------------------------------------


async def orders(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: Settings = context.bot_data["settings"]
    if not settings.can_book:
        await update.effective_message.reply_text(
            "I am in search mode, so there are no bookings. See /history instead."
        )
        return

    storage: Storage = context.bot_data["storage"]
    rows = storage.orders(update.effective_user.id)
    if not rows:
        await update.effective_message.reply_text("No bookings yet.")
        return

    icons = {"ok": "✅", "dry_run": "🧪"}
    lines = ["<b>Your bookings</b>", ""]
    for row in rows:
        icon = icons.get(row["status"], "❌")
        amount = (
            f"{row['amount']:,.2f} {row['currency'] or ''}".strip()
            if row["amount"] is not None
            else "—"
        )
        lines.append(
            f"{icon} <b>{escape_html(row['hotel_name'])}</b>\n"
            f"   {row['checkin']} → {row['checkout']} · {escape_html(amount)}\n"
            f"   <code>{escape_html(row['partner_order_id'])}</code>"
        )
    lines += ["", "Cancel one with /cancel_order &lt;reference&gt;"]
    await update.effective_message.reply_html("\n".join(lines), disable_web_page_preview=True)


async def cancel_order(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: Settings = context.bot_data["settings"]
    message = update.effective_message

    if not settings.can_book:
        await message.reply_text("Nothing to cancel — I am in search mode.")
        return

    if not context.args:
        await message.reply_html(
            "Which booking? Use <code>/cancel_order &lt;reference&gt;</code> — "
            "/orders lists your references."
        )
        return

    partner_order_id = context.args[0].strip()
    storage: Storage = context.bot_data["storage"]

    # Scoped to the requester, so one user cannot cancel another's booking.
    row = storage.get_order(partner_order_id, update.effective_user.id)
    if row is None:
        await message.reply_text("No booking of yours with that reference.")
        return
    if row["status"] == "cancelled":
        await message.reply_text("That booking is already cancelled.")
        return
    if row["status"] == "dry_run":
        await message.reply_text("That was a dry run — there is nothing to cancel.")
        return

    engine = context.bot_data["engine"]
    try:
        await engine.cancel(partner_order_id)
    except RateHawkError as exc:
        await message.reply_text(f"Could not cancel: {exc}")
        return

    storage.set_order_status(partner_order_id, "cancelled")
    await message.reply_html(
        f"✅ Cancelled <code>{escape_html(partner_order_id)}</code>.\n"
        "Any refund follows the rate's cancellation policy."
    )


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

    setup_conversation = ConversationHandler(
        entry_points=[CommandHandler("setup", setup_start)],
        states={
            ASK_FIRST: [MessageHandler(filters.TEXT & ~filters.COMMAND, setup_first)],
            ASK_LAST: [MessageHandler(filters.TEXT & ~filters.COMMAND, setup_last)],
            ASK_EMAIL: [MessageHandler(filters.TEXT & ~filters.COMMAND, setup_email)],
            ASK_PHONE: [MessageHandler(filters.TEXT & ~filters.COMMAND, setup_phone)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("history", history))
    application.add_handler(CommandHandler("orders", orders))
    application.add_handler(CommandHandler("cancel_order", cancel_order))
    application.add_handler(CommandHandler("forget", forget))
    application.add_handler(setup_conversation)
    application.add_handler(conversation)
    application.add_handler(
        CallbackQueryHandler(booking_flow.on_confirm, pattern=r"^(confirm|discard):")
    )
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    application.add_error_handler(on_error)
