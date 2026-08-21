"""Orchestrates a real reservation: prebook → form → pay → poll → confirm.

Everything that spends money lives here, in one place, so the rules around it
are easy to audit:

* the price is re-validated by ``prebook`` immediately before paying, and the
  booking is abandoned if it moved by more than the configured tolerance;
* ``partner_order_id`` is generated once per attempt and reused on retries, so
  a network failure cannot produce two reservations;
* ``dry_run`` walks the whole flow but stops short of the paying call, which is
  how you test an integration without spending the deposit.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from .providers.base import SearchQuery
from .providers.ratehawk import (
    Order,
    Rate,
    RateHawkError,
    RateHawkProvider,
    new_partner_order_id,
)

log = logging.getLogger(__name__)


@dataclass
class Guest:
    first_name: str
    last_name: str

    def as_payload(self) -> dict:
        return {"first_name": self.first_name, "last_name": self.last_name}


@dataclass
class GuestProfile:
    """Who the reservation is for. Collected once via /setup."""

    first_name: str
    last_name: str
    email: str
    phone: str

    @property
    def lead_guest(self) -> Guest:
        return Guest(self.first_name, self.last_name)


class PriceChanged(RateHawkError):
    """Prebook came back with a price we did not quote to the user."""

    def __init__(self, quoted: float, actual: float, currency: str) -> None:
        super().__init__(
            f"price moved from {quoted:.2f} to {actual:.2f} {currency}",
            code="price_changed",
        )
        self.quoted = quoted
        self.actual = actual
        self.currency = currency


class BookingEngine:
    def __init__(self, provider: RateHawkProvider, settings) -> None:
        self._provider = provider
        self._settings = settings

    async def find_rates(self, query: SearchQuery) -> tuple[list[Rate], SearchQuery]:
        return await self._provider.search_rates(query)

    def pick_rate(self, rates: list[Rate]) -> Rate | None:
        """Cheapest rate, preferring one that can still be cancelled for free."""
        if not rates:
            return None
        refundable = [rate for rate in rates if rate.refundable]
        pool = refundable if (refundable and self._settings.ratehawk_prefer_refundable) else rates
        return min(pool, key=lambda rate: rate.amount)

    async def book(
        self,
        *,
        rate: Rate,
        profile: GuestProfile,
        query: SearchQuery,
        guests: list[Guest] | None = None,
        partner_order_id: str | None = None,
        user_ip: str = "127.0.0.1",
        comment: str | None = None,
        dry_run: bool | None = None,
    ) -> Order:
        """Run the full booking. Returns a confirmed :class:`Order` or raises."""
        api = self._provider.api
        dry_run = self._settings.ratehawk_dry_run if dry_run is None else dry_run
        partner_order_id = partner_order_id or new_partner_order_id()
        guests = guests or [profile.lead_guest]

        # 1. Re-validate the rate. The hash can be reissued here, and the price
        #    is authoritative only at this point.
        prebook = await api.prebook(rate.book_hash)
        book_hash = _prebook_hash(prebook) or rate.book_hash
        actual_amount, actual_currency = _prebook_price(prebook)

        if actual_amount is not None:
            tolerance = self._settings.ratehawk_price_tolerance
            if actual_amount > rate.amount * (1 + tolerance):
                raise PriceChanged(rate.amount, actual_amount, actual_currency or rate.currency)
            rate = Rate(**{**rate.__dict__, "amount": actual_amount,
                           "currency": actual_currency or rate.currency})

        # 2. Open the order and read back what the API will accept as payment.
        form = await api.booking_form(book_hash, partner_order_id, user_ip)
        payment = _choose_deposit_payment(form, rate)

        if dry_run:
            log.info("dry run: stopping before payment for %s", partner_order_id)
            return Order(
                partner_order_id=partner_order_id,
                order_id=form.get("order_id"),
                status="dry_run",
                hotel_name=rate.hotel_name,
                checkin=query.checkin.isoformat(),
                checkout=query.checkout.isoformat(),
                amount=rate.amount,
                currency=rate.currency,
            )

        # 3. Pay from the deposit balance and confirm.
        await api.booking_finish(
            partner_order_id=partner_order_id,
            guests=[guest.as_payload() for guest in guests],
            rooms=query.rooms,
            payment=payment,
            email=profile.email,
            phone=profile.phone,
            first_name=profile.first_name,
            last_name=profile.last_name,
            comment=comment,
        )

        # 4. The booking settles asynchronously.
        final = await api.wait_for_booking(partner_order_id)
        status = final.get("status") or "unknown"

        return Order(
            partner_order_id=partner_order_id,
            order_id=form.get("order_id"),
            status=status,
            hotel_name=rate.hotel_name,
            checkin=query.checkin.isoformat(),
            checkout=query.checkout.isoformat(),
            amount=rate.amount,
            currency=rate.currency,
            confirmation_number=_confirmation_number(final),
            error=None if status == "ok" else str(final.get("error") or status),
        )

    async def cancel(self, partner_order_id: str) -> dict:
        return await self._provider.api.cancel(partner_order_id)


def _prebook_hash(prebook: dict) -> str | None:
    hotels = prebook.get("hotels") or []
    for hotel in hotels:
        for rate in hotel.get("rates") or []:
            if rate.get("book_hash"):
                return rate["book_hash"]
    return prebook.get("book_hash")


def _prebook_price(prebook: dict) -> tuple[float | None, str | None]:
    for hotel in prebook.get("hotels") or []:
        for rate in hotel.get("rates") or []:
            types = (rate.get("payment_options") or {}).get("payment_types") or []
            if types:
                try:
                    return float(types[0].get("amount")), types[0].get("currency_code")
                except (TypeError, ValueError):
                    return None, None
    return None, None


def _choose_deposit_payment(form: dict, rate: Rate) -> dict:
    """Pick the deposit payment option the booking form offers.

    Deposit means the agency balance is charged; nothing that needs a credit
    card is ever selected, so no card data reaches this process.
    """
    options = form.get("payment_types") or []
    for option in options:
        if option.get("type") == "deposit" and not option.get("is_need_credit_card_data"):
            return {
                "type": "deposit",
                "amount": str(option.get("amount", rate.amount)),
                "currency_code": option.get("currency_code") or rate.currency,
            }

    offered = ", ".join(sorted({str(option.get("type")) for option in options})) or "none"
    raise RateHawkError(
        "this rate cannot be paid from the deposit balance "
        f"(offered: {offered}) — book it manually on RateHawk",
        code="no_deposit_payment",
    )


def _confirmation_number(final: dict) -> str | None:
    for key in ("agreement_number", "confirmation_number", "supplier_confirmation"):
        value = final.get(key)
        if value:
            return str(value)
    return None
