"""Booking.com Demand API v3 adapter.

This is the only sanctioned way to query Booking.com availability and pricing
programmatically, and it requires an accredited partner account — Booking.com
issues the API key and affiliate id after signing a partner agreement. Set
``BOOKING_DEMAND_API_KEY`` and ``BOOKING_DEMAND_AFFILIATE_ID`` and the bot uses
this provider automatically; otherwise it stays on the deep-link provider.

Reserving a room is deliberately *not* implemented here. Order creation on the
Demand API carries the guest's payment details and is contractually restricted
to accredited partners with a passed certification; wiring it up blind, against
an endpoint that cannot be tested without that accreditation, would be a
liability rather than a feature. The bot therefore stops at "here is the exact
room, one tap from checkout".
"""

from __future__ import annotations

import logging
from dataclasses import replace

import httpx

from ..config import Settings
from ..geocode import geocode
from .base import Hotel, SearchQuery, SearchResult
from .deeplink import DeepLinkProvider

log = logging.getLogger(__name__)


class DemandApiProvider:
    name = "booking-demand-api"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self._settings = settings
        self._client = client
        self._owns_client = client is None
        # Reused for geocoding and as the fallback when the API errors out.
        self._links = DeepLinkProvider(settings, client=client)

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=self._settings.http_timeout, follow_redirects=True
            )
            self._links._client = self._client  # share the connection pool
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None

    @property
    def _headers(self) -> dict[str, str]:
        return {
            "X-Affiliate-Id": self._settings.demand_api_affiliate_id or "",
            "Authorization": f"Bearer {self._settings.demand_api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": self._settings.user_agent,
        }

    async def search(self, query: SearchQuery) -> SearchResult:
        client = await self._get_client()
        settings = self._settings

        if query.latitude is None or query.longitude is None:
            place = await geocode(
                query.address,
                client=client,
                url=settings.geocoder_url,
                user_agent=settings.user_agent,
                language=query.language.split("-")[0],
            )
            if place is not None:
                query = replace(query, latitude=place.latitude, longitude=place.longitude)

        if query.latitude is None or query.longitude is None:
            return await self._links.search(query)

        body = {
            "checkin": query.checkin.isoformat(),
            "checkout": query.checkout.isoformat(),
            "city": None,
            "coordinates": {"latitude": query.latitude, "longitude": query.longitude},
            "radius": 5,
            "currency": query.currency,
            "guests": {"number_of_adults": query.adults, "number_of_rooms": query.rooms},
            "extras": ["extra_charges", "products"],
            "rows": max(query.limit, 1),
        }
        body = {key: value for key, value in body.items() if value is not None}

        try:
            response = await client.post(
                f"{settings.demand_api_base_url}/accommodations/search",
                json=body,
                headers=self._headers,
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("Demand API search failed, falling back to links: %s", exc)
            fallback = await self._links.search(query)
            return replace(
                fallback,
                note="Booking.com's API did not answer, so these are live search links instead.",
            )

        hotels = [self._to_hotel(item, query) for item in payload.get("data", [])]
        hotels = [hotel for hotel in hotels if hotel is not None][: query.limit]

        return SearchResult(
            hotels=hotels,
            search_url=self._links.build_search_url(query),
            provider=self.name,
        )

    def _to_hotel(self, item: dict, query: SearchQuery) -> Hotel | None:
        accommodation_id = item.get("id") or item.get("accommodation_id")
        name = item.get("name")
        if isinstance(name, dict):
            name = name.get(query.language) or next(iter(name.values()), None)
        if not name:
            return None

        price, currency = None, None
        product = (item.get("products") or [{}])[0]
        price_block = (product.get("price") or {}).get("total") or {}
        if price_block:
            try:
                price = float(price_block.get("amount"))
            except (TypeError, ValueError):
                price = None
            currency = price_block.get("currency")

        reviews = item.get("reviews") or {}
        photos = item.get("photos") or []

        return Hotel(
            name=name,
            url=item.get("url") or self._links.build_search_url(query, term=name),
            address=(item.get("address") or {}).get("address"),
            price=price,
            currency=currency or query.currency,
            review_score=_as_float(reviews.get("score")),
            review_count=_as_int(reviews.get("count")),
            stars=_as_int((item.get("accommodation_class") or {}).get("value")),
            photo_url=photos[0].get("url") if photos and isinstance(photos[0], dict) else None,
            provider_id=str(accommodation_id) if accommodation_id else None,
        )


def _as_float(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_int(value) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None
