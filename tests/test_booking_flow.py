"""Guards on the code path that spends money."""

import time

import pytest

from bot.booking_flow import Offer, OFFER_TTL_SECONDS, offer_keyboard, offer_message, order_message
from bot.config import Settings
from bot.parsing import parse_request
from bot.providers.base import SearchQuery
from bot.providers.ratehawk import Order, Rate
from datetime import date


def _offer(**overrides) -> Offer:
    request = parse_request("Hotel Uzbekistan, Tashkent, 3 days, 2 beds")
    base = dict(
        token="tok",
        rate=Rate(
            book_hash="h", hotel_id="1", hotel_name="Hotel Uzbekistan",
            room_name="Standard Double", amount=120.0, currency="USD",
            free_cancellation_before="2026-09-10T12:00:00",
        ),
        query=SearchQuery(
            address="Tashkent", checkin=date(2026, 9, 12), checkout=date(2026, 9, 15),
            adults=2, rooms=1,
        ),
        request=request,
        user_id=42,
        created_at=time.time(),
    )
    base.update(overrides)
    return Offer(**base)


def test_fresh_offer_is_not_expired():
    assert not _offer().expired


def test_offer_expires():
    assert _offer(created_at=time.time() - OFFER_TTL_SECONDS - 1).expired


def test_offer_message_shows_price_and_cancellation():
    text = offer_message(_offer(), Settings(telegram_token="t", ratehawk_dry_run=False))
    assert "120.00 USD" in text
    assert "free cancellation" in text
    assert "charges your RateHawk deposit" in text


def test_non_refundable_offer_is_flagged():
    offer = _offer()
    offer.rate.free_cancellation_before = None
    text = offer_message(offer, Settings(telegram_token="t", ratehawk_dry_run=False))
    assert "non-refundable" in text


def test_dry_run_offer_says_so():
    text = offer_message(_offer(), Settings(telegram_token="t", ratehawk_dry_run=True))
    assert "Dry run" in text
    assert "not pay" in text


def test_keyboard_labels_match_the_mode():
    live = offer_keyboard("tok", dry_run=False).inline_keyboard
    assert "Confirm & pay" in live[0][0].text
    assert live[0][0].callback_data == "confirm:tok"
    assert live[1][0].callback_data == "discard:tok"

    dry = offer_keyboard("tok", dry_run=True).inline_keyboard
    assert "without paying" in dry[0][0].text


def _order(status="ok", **overrides):
    base = dict(
        partner_order_id="po-1", order_id=1, status=status,
        hotel_name="Hotel Uzbekistan", checkin="2026-09-12", checkout="2026-09-15",
        amount=120.0, currency="USD", confirmation_number="ABC123",
    )
    base.update(overrides)
    return Order(**base)


def test_confirmed_order_message_carries_the_references():
    text = order_message(_order(), dry_run=False)
    assert "Booked and paid" in text
    assert "po-1" in text
    assert "ABC123" in text
    assert "120.00 USD" in text


def test_failed_order_message_says_nothing_was_charged():
    text = order_message(_order(status="error", error="insufficient_deposit"), dry_run=False)
    assert "did not go through" in text
    assert "Nothing was charged" in text
    assert "insufficient_deposit" in text


def test_dry_run_order_message_explains_how_to_go_live():
    text = order_message(_order(status="dry_run"), dry_run=True)
    assert "Dry run complete" in text
    assert "RATEHAWK_DRY_RUN=false" in text


def test_order_message_escapes_html():
    text = order_message(_order(hotel_name="A & B <script>"), dry_run=False)
    assert "&amp;" in text
    assert "<script>" not in text
