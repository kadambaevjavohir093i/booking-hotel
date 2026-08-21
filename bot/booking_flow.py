"""The Telegram half of making a real reservation.

Kept apart from ``handlers.py`` because this is the code path that spends
money: it holds the quote the user was shown, the confirmation gate, and the
per-booking limit.
"""

from __future__ import annotations

import logging
import secrets
import time
from dataclasses import dataclass

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from .booking import BookingEngine, GuestProfile, PriceChanged
from .formatting import escape_html
from .parsing import BookingRequest
from .providers.base import SearchQuery
from .providers.ratehawk import Rate, RateHawkError

log = logging.getLogger(__name__)

# A held quote goes stale quickly — RateHawk prices and availability move.
OFFER_TTL_SECONDS = 600


@dataclass
class Offer:
    """A quote shown to the user, waiting for their confirmation."""

    token: str
    rate: Rate
    query: SearchQuery
    request: BookingRequest
    user_id: int
    created_at: float

    @property
    def expired(self) -> bool:
        return time.time() - self.created_at > OFFER_TTL_SECONDS


def _offers(context: ContextTypes.DEFAULT_TYPE) -> dict[str, Offer]:
    return context.bot_data.setdefault("offers", {})


def _prune(offers: dict[str, Offer]) -> None:
    for token in [token for token, offer in offers.items() if offer.expired]:
        offers.pop(token, None)


def offer_message(offer: Offer, settings) -> str:
    rate = offer.rate
    request = offer.request

    cancellation = (
        f"free cancellation until {escape_html(rate.free_cancellation_before[:16])}"
        if rate.free_cancellation_before
        else "⚠️ non-refundable"
    )

    lines = [
        f"🏨 <b>{escape_html(rate.hotel_name)}</b>",
        f"🛏 {escape_html(rate.room_name)}",
        f"📅 {request.checkin_date:%a %d %b} → {request.checkout_date:%a %d %b}"
        f" ({request.nights} night{'s' if request.nights != 1 else ''})",
        f"👤 {request.beds} guest{'s' if request.beds != 1 else ''}"
        f" · {request.rooms} room{'s' if request.rooms != 1 else ''}",
        "",
        f"💰 <b>{rate.amount:,.2f} {escape_html(rate.currency)}</b> total",
        f"↩️ {cancellation}",
        "",
    ]

    if settings.ratehawk_dry_run:
        lines.append("🧪 <b>Dry run</b> — I will walk the whole flow but not pay.")
    else:
        lines.append("Confirming charges your RateHawk deposit balance.")

    return "\n".join(lines)


def offer_keyboard(token: str, dry_run: bool) -> InlineKeyboardMarkup:
    label = "🧪 Run without paying" if dry_run else "✅ Confirm & pay"
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(label, callback_data=f"confirm:{token}")],
            [InlineKeyboardButton("❌ Cancel", callback_data=f"discard:{token}")],
        ]
    )


def order_message(order, dry_run: bool) -> str:
    if order.status == "dry_run":
        return (
            "🧪 <b>Dry run complete</b>\n\n"
            f"Everything up to payment worked for <b>{escape_html(order.hotel_name)}</b>.\n"
            f"Quoted {order.amount:,.2f} {escape_html(order.currency or '')}\n"
            f"Order id: <code>{order.order_id}</code>\n\n"
            "Set <code>RATEHAWK_DRY_RUN=false</code> to book for real."
        )

    if order.confirmed:
        lines = [
            "✅ <b>Booked and paid</b>",
            "",
            f"🏨 {escape_html(order.hotel_name)}",
            f"📅 {order.checkin} → {order.checkout}",
            f"💰 {order.amount:,.2f} {escape_html(order.currency or '')} charged to your deposit",
            f"🔖 Reference: <code>{escape_html(order.partner_order_id)}</code>",
        ]
        if order.confirmation_number:
            lines.append(f"🏷 Hotel confirmation: <code>{escape_html(order.confirmation_number)}</code>")
        lines += ["", "Use /orders to see it again, or /cancel_order to cancel."]
        return "\n".join(lines)

    return (
        "❌ <b>Booking did not go through</b>\n\n"
        f"🏨 {escape_html(order.hotel_name)}\n"
        f"Status: <code>{escape_html(order.status)}</code>\n"
        f"{escape_html(order.error or 'No further detail from RateHawk.')}\n\n"
        "Nothing was charged. Try again or pick another hotel."
    )


async def start_booking(
    update: Update, context: ContextTypes.DEFAULT_TYPE, request: BookingRequest
) -> None:
    """Search live rates and either quote the user or book straight away."""
    settings = context.bot_data["settings"]
    engine: BookingEngine = context.bot_data["engine"]
    storage = context.bot_data["storage"]
    message = update.effective_message
    user = update.effective_user

    profile: GuestProfile | None = storage.get_profile(user.id)
    if profile is None:
        await message.reply_html(
            "Before I can book I need to know who the reservation is for.\n\n"
            "Run /setup once — name, email and phone. It takes about 20 seconds."
        )
        return

    status = await message.reply_html(
        f"🔎 Searching <b>{escape_html(request.address)}</b> for live rates…"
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
        rates, query = await engine.find_rates(query)
    except RateHawkError as exc:
        await status.edit_text(
            f"Could not search that address: {exc}", parse_mode=None
        )
        return

    rate = engine.pick_rate(rates)
    if rate is None:
        await status.edit_text(
            "No rooms available there for those dates. Try different dates or a wider area.",
        )
        return

    if rate.amount > settings.max_booking_amount:
        await status.edit_text(
            f"That room costs {rate.amount:,.2f} {rate.currency}, which is over the "
            f"{settings.max_booking_amount:,.2f} per-booking limit. Raise "
            "MAX_BOOKING_AMOUNT if that is intended.",
        )
        return

    offers = _offers(context)
    _prune(offers)
    token = secrets.token_urlsafe(12)
    offers[token] = Offer(
        token=token,
        rate=rate,
        query=query,
        request=request,
        user_id=user.id,
        created_at=time.time(),
    )

    if settings.auto_confirm:
        await status.edit_text(
            offer_message(offers[token], settings) + "\n\n⏳ Auto-confirm is on — booking now…",
            parse_mode=ParseMode.HTML,
        )
        await _execute(update, context, offers.pop(token), status)
        return

    await status.edit_text(
        offer_message(offers[token], settings),
        parse_mode=ParseMode.HTML,
        reply_markup=offer_keyboard(token, settings.ratehawk_dry_run),
    )


async def on_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Inline-button handler for confirm / discard."""
    query = update.callback_query
    await query.answer()

    action, _, token = (query.data or "").partition(":")
    offers = _offers(context)
    offer = offers.get(token)

    if offer is None or offer.expired:
        offers.pop(token, None)
        await query.edit_message_text(
            "That quote has expired — prices move fast. Send the address again."
        )
        return

    # Buttons travel with the message; only the requester may spend on it.
    if offer.user_id != update.effective_user.id:
        await query.answer("That booking is not yours.", show_alert=True)
        return

    offers.pop(token, None)

    if action == "discard":
        await query.edit_message_text("Cancelled. Nothing was booked.")
        return

    await _execute(update, context, offer, query.message)


async def _execute(update: Update, context: ContextTypes.DEFAULT_TYPE, offer: Offer, message) -> None:
    settings = context.bot_data["settings"]
    engine: BookingEngine = context.bot_data["engine"]
    storage = context.bot_data["storage"]
    user = update.effective_user

    profile = storage.get_profile(user.id)
    if profile is None:
        await message.edit_text("Your guest profile disappeared. Run /setup again.")
        return

    await message.edit_text("⏳ Booking and paying…", parse_mode=None)

    try:
        order = await engine.book(
            rate=offer.rate,
            profile=profile,
            query=offer.query,
            comment=f"Telegram @{user.username or user.id}",
        )
    except PriceChanged as exc:
        await message.edit_text(
            f"The price changed from {exc.quoted:,.2f} to {exc.actual:,.2f} "
            f"{exc.currency} while you were deciding, so I did not book it. "
            "Send the address again for a fresh quote.",
        )
        return
    except RateHawkError as exc:
        log.warning("booking failed: %s", exc)
        await message.edit_text(f"Booking failed: {exc}\n\nNothing was charged.")
        return

    try:
        storage.save_order(user.id, order)
    except Exception:  # noqa: BLE001 - a storage failure must not hide a real booking
        log.exception("could not store order %s", order.partner_order_id)

    await message.edit_text(
        order_message(order, settings.ratehawk_dry_run), parse_mode=ParseMode.HTML
    )
