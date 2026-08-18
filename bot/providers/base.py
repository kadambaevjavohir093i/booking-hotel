"""Shared types for hotel search providers."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Protocol


@dataclass(frozen=True)
class SearchQuery:
    """A normalised search, independent of which backend answers it."""

    address: str
    checkin: date
    checkout: date
    adults: int
    rooms: int
    latitude: float | None = None
    longitude: float | None = None
    currency: str = "USD"
    language: str = "en-gb"
    limit: int = 5

    @property
    def nights(self) -> int:
        return (self.checkout - self.checkin).days


@dataclass
class Hotel:
    """One bookable option to show the user."""

    name: str
    url: str
    address: str | None = None
    price: float | None = None
    currency: str | None = None
    review_score: float | None = None
    review_count: int | None = None
    stars: int | None = None
    distance_km: float | None = None
    photo_url: str | None = None
    provider_id: str | None = None
    extra: dict = field(default_factory=dict)

    def price_label(self) -> str:
        """Human-readable total. Keeps cents only when the price has them."""
        if self.price is None:
            return "price on Booking.com"
        amount = (
            f"{self.price:,.0f}"
            if float(self.price).is_integer()
            else f"{self.price:,.2f}"
        )
        return f"{amount} {self.currency or ''}".strip()


@dataclass
class SearchResult:
    """What a provider returns: options plus a link to the full result page."""

    hotels: list[Hotel]
    search_url: str
    provider: str
    note: str | None = None


class HotelProvider(Protocol):
    """Anything that can answer a :class:`SearchQuery`."""

    name: str

    async def search(self, query: SearchQuery) -> SearchResult: ...
