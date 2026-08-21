"""RateHawk / Emerging Travel Group API v3 client.

Unlike Booking.com, this API is built to complete reservations programmatically:
a booking is paid from the agency's deposit balance, so no card details ever
pass through the bot. Credentials come from a RateHawk B2B contract.

The booking flow, in the order the API requires it:

    search  → POST /search/serp/geo/                  rates near a point
    prebook → POST /hotel/prebook/                    lock the rate and price
    form    → POST /hotel/order/booking/form/         order_id, item_id, payment_types
    finish  → POST /hotel/order/booking/finish/       guests + payment_type=deposit
    status  → POST /hotel/order/booking/finish/status/ poll until it leaves "processing"
    info    → POST /hotel/order/info/                 the confirmed order
    cancel  → POST /hotel/order/cancel/               cancel a booking

Endpoint paths and payload shapes follow ETG's public API v3 documentation.
Verify them against your partner docs and the sandbox before going live — ETG
issues sandbox credentials with a test hotel for exactly this purpose.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass, replace

import httpx

from ..config import Settings
from ..geocode import geocode
from .base import Hotel, SearchQuery, SearchResult
from .deeplink import DeepLinkProvider

log = logging.getLogger(__name__)

# Statuses the finish/status poll can return.
STATUS_PROCESSING = "processing"
STATUS_OK = "ok"


class RateHawkError(RuntimeError):
    """The API refused a call. ``code`` is RateHawk's machine-readable error."""

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class Rate:
    """One bookable rate, identified by the hash the booking flow needs."""

    book_hash: str
    hotel_id: str
    hotel_name: str
    room_name: str
    amount: float
    currency: str
    meal: str | None = None
    free_cancellation_before: str | None = None
    payment_types: list[dict] | None = None

    @property
    def refundable(self) -> bool:
        return bool(self.free_cancellation_before)


@dataclass
class Order:
    """A confirmed (or failed) reservation."""

    partner_order_id: str
    order_id: int | None
    status: str
    hotel_name: str
    checkin: str
    checkout: str
    amount: float | None = None
    currency: str | None = None
    confirmation_number: str | None = None
    error: str | None = None

    @property
    def confirmed(self) -> bool:
        return self.status == STATUS_OK


class RateHawkClient:
    """Thin async wrapper over the ETG v3 endpoints the bot needs."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self._settings = settings
        self._client = client
        self._owns_client = client is None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self._settings.http_timeout)
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None

    async def _post(self, path: str, payload: dict) -> dict:
        """POST to the API and unwrap ETG's ``{data, status, error}`` envelope."""
        client = await self._get_client()
        url = f"{self._settings.ratehawk_base_url}/{path.strip('/')}/"

        response = await client.post(
            url,
            json=payload,
            auth=(self._settings.ratehawk_key_id or "", self._settings.ratehawk_key or ""),
            headers={"Content-Type": "application/json", "User-Agent": self._settings.user_agent},
        )

        try:
            body = response.json()
        except ValueError as exc:
            raise RateHawkError(
                f"{path} returned HTTP {response.status_code} with a non-JSON body"
            ) from exc

        # ETG reports business errors in the envelope, not only via HTTP status.
        if body.get("status") != "ok" or body.get("error"):
            error = body.get("error") or f"HTTP {response.status_code}"
            raise RateHawkError(f"{path} failed: {error}", code=str(error))

        return body.get("data") or {}

    # --- search -------------------------------------------------------------

    async def search_by_geo(self, query: SearchQuery) -> list[Rate]:
        """Rates near a coordinate, cheapest first."""
        payload = {
            "checkin": query.checkin.isoformat(),
            "checkout": query.checkout.isoformat(),
            "latitude": query.latitude,
            "longitude": query.longitude,
            "radius": self._settings.ratehawk_search_radius_m,
            "language": query.language.split("-")[0],
            "currency": query.currency,
            "residency": self._settings.ratehawk_residency,
            "guests": [{"adults": query.adults, "children": []} for _ in range(max(query.rooms, 1))],
        }
        data = await self._post("search/serp/geo", payload)
        rates = _rates_from_search(data)
        rates.sort(key=lambda rate: rate.amount)
        return rates[: query.limit]

    # --- booking ------------------------------------------------------------

    async def prebook(self, book_hash: str) -> dict:
        """Re-validate price and availability. The hash may be replaced here."""
        return await self._post("hotel/prebook", {"hash": book_hash, "price_increase_percent": 0})

    async def booking_form(self, book_hash: str, partner_order_id: str, user_ip: str) -> dict:
        """Open an order. Returns ``order_id``, ``item_id`` and ``payment_types``."""
        return await self._post(
            "hotel/order/booking/form",
            {
                "partner_order_id": partner_order_id,
                "book_hash": book_hash,
                "language": self._settings.default_language.split("-")[0],
                "user_ip": user_ip,
            },
        )

    async def booking_finish(
        self,
        *,
        partner_order_id: str,
        guests: list[dict],
        rooms: int,
        payment: dict,
        email: str,
        phone: str,
        first_name: str,
        last_name: str,
        comment: str | None = None,
    ) -> dict:
        """Submit the reservation and charge it to the agency deposit."""
        per_room = _split_guests(guests, rooms)
        payload = {
            "user": {"email": email, "phone": phone, "comment": comment or ""},
            "supplier_data": {
                "first_name_original": first_name,
                "last_name_original": last_name,
                "phone": phone,
                "email": email,
            },
            "partner": {"partner_order_id": partner_order_id, "comment": comment or ""},
            "language": self._settings.default_language.split("-")[0],
            "rooms": [{"guests": room_guests} for room_guests in per_room],
            "payment_type": payment,
            "return_path": self._settings.ratehawk_return_path,
        }
        return await self._post("hotel/order/booking/finish", payload)

    async def booking_status(self, partner_order_id: str) -> dict:
        """One poll of the async booking process."""
        return await self._post(
            "hotel/order/booking/finish/status", {"partner_order_id": partner_order_id}
        )

    async def order_info(self, partner_order_id: str) -> dict:
        return await self._post(
            "hotel/order/info",
            {"ordering": {"ordering_type": "desc", "ordering_by": "created_at"},
             "pagination": {"page_size": "1", "page_number": "1"},
             "search": {"partner_order_ids": [partner_order_id]}},
        )

    async def cancel(self, partner_order_id: str) -> dict:
        return await self._post("hotel/order/cancel", {"partner_order_id": partner_order_id})

    async def wait_for_booking(
        self, partner_order_id: str, *, attempts: int | None = None, delay: float | None = None
    ) -> dict:
        """Poll the status endpoint until the booking settles or we run out of time."""
        attempts = attempts or self._settings.ratehawk_status_attempts
        delay = delay if delay is not None else self._settings.ratehawk_status_delay

        last: dict = {}
        for attempt in range(attempts):
            last = await self.booking_status(partner_order_id)
            if last.get("status") != STATUS_PROCESSING:
                return last
            if attempt < attempts - 1:
                await asyncio.sleep(delay)

        raise RateHawkError(
            f"booking {partner_order_id} still processing after {attempts} checks",
            code="timeout",
        )


def _split_guests(guests: list[dict], rooms: int) -> list[list[dict]]:
    """Spread the named guests across the rooms, at least one guest per room."""
    rooms = max(rooms, 1)
    if not guests:
        return [[] for _ in range(rooms)]
    if rooms == 1:
        return [guests]

    buckets: list[list[dict]] = [[] for _ in range(rooms)]
    for index, guest in enumerate(guests):
        buckets[index % rooms].append(guest)
    # A room with no guest is rejected by the API; fall back to repeating the lead guest.
    return [bucket or [guests[0]] for bucket in buckets]


def _rates_from_search(data: dict) -> list[Rate]:
    """Flatten ETG's hotel→rates structure into one list of bookable rates."""
    rates: list[Rate] = []
    for hotel in data.get("hotels", []) or []:
        hotel_id = str(hotel.get("id") or hotel.get("hid") or "")
        hotel_name = hotel.get("name") or hotel_id or "Hotel"

        for rate in hotel.get("rates", []) or []:
            book_hash = rate.get("book_hash") or rate.get("match_hash")
            if not book_hash:
                continue

            payment_types = (rate.get("payment_options") or {}).get("payment_types") or []
            first_payment = payment_types[0] if payment_types else {}
            amount = _as_float(first_payment.get("amount"))
            if amount is None:
                continue

            cancellation = (first_payment.get("cancellation_penalties") or {}).get("free_cancellation_before")

            rates.append(
                Rate(
                    book_hash=book_hash,
                    hotel_id=hotel_id,
                    hotel_name=hotel_name,
                    room_name=rate.get("room_name") or "Room",
                    amount=amount,
                    currency=first_payment.get("currency_code") or "USD",
                    meal=rate.get("meal"),
                    free_cancellation_before=cancellation,
                    payment_types=payment_types,
                )
            )
    return rates


def _as_float(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class RateHawkProvider:
    """Search provider backed by RateHawk, matching the other providers' interface."""

    name = "ratehawk"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self._settings = settings
        self.api = RateHawkClient(settings, client=client)
        self._links = DeepLinkProvider(settings, client=client)
        self._client = client

    async def aclose(self) -> None:
        await self.api.aclose()
        await self._links.aclose()

    async def _resolve(self, query: SearchQuery) -> SearchQuery:
        if query.latitude is not None and query.longitude is not None:
            return query
        client = await self.api._get_client()
        place = await geocode(
            query.address,
            client=client,
            url=self._settings.geocoder_url,
            user_agent=self._settings.user_agent,
            language=query.language.split("-")[0],
        )
        if place is None:
            return query
        return replace(query, latitude=place.latitude, longitude=place.longitude)

    async def search_rates(self, query: SearchQuery) -> tuple[list[Rate], SearchQuery]:
        """Bookable rates plus the query with coordinates filled in."""
        query = await self._resolve(query)
        if query.latitude is None or query.longitude is None:
            raise RateHawkError(f"could not locate {query.address!r}", code="geocoding_failed")
        return await self.api.search_by_geo(query), query

    async def search(self, query: SearchQuery) -> SearchResult:
        """Interface-compatible search, so /help and formatting work unchanged."""
        try:
            rates, query = await self.search_rates(query)
        except RateHawkError as exc:
            log.warning("RateHawk search failed, falling back to links: %s", exc)
            fallback = await self._links.search(query)
            return replace(fallback, note="RateHawk did not answer, so these are search links.")

        hotels = [
            Hotel(
                name=rate.hotel_name,
                url=self._links.build_search_url(query, term=rate.hotel_name),
                price=rate.amount,
                currency=rate.currency,
                provider_id=rate.book_hash,
                extra={"room_name": rate.room_name, "refundable": rate.refundable},
            )
            for rate in rates
        ]
        return SearchResult(
            hotels=hotels,
            search_url=self._links.build_search_url(query),
            provider=self.name,
        )


def new_partner_order_id() -> str:
    """A unique id we own, used to correlate and to make retries idempotent."""
    return str(uuid.uuid4())
