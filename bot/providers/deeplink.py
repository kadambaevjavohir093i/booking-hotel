"""Default provider: real hotels from OpenStreetMap, booked on Booking.com.

Booking.com does not publish an open search API, so this provider does the
next best thing without breaking anyone's terms of service:

1. geocode the address the user sent,
2. list the actual hotels around that point (OpenStreetMap / Overpass),
3. hand back a Booking.com URL per hotel with the dates, room count and guest
   count already applied, so the user lands one tap away from checkout.
"""

from __future__ import annotations

from dataclasses import replace
from urllib.parse import urlencode

import httpx

from ..config import Settings
from ..geocode import Place, geocode, nearby_hotels
from .base import Hotel, SearchQuery, SearchResult

SEARCH_ENDPOINT = "https://www.booking.com/searchresults.html"


class DeepLinkProvider:
    name = "booking-deeplink"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self._settings = settings
        self._client = client
        self._owns_client = client is None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=self._settings.http_timeout, follow_redirects=True
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None

    # --- link building ------------------------------------------------------

    def build_search_url(self, query: SearchQuery, *, term: str | None = None) -> str:
        """A Booking.com search URL with every field the user gave pre-filled."""
        params: dict[str, str] = {
            "ss": term or query.address,
            "checkin": query.checkin.isoformat(),
            "checkout": query.checkout.isoformat(),
            "group_adults": str(query.adults),
            "group_children": "0",
            "no_rooms": str(query.rooms),
            "selected_currency": query.currency,
            "lang": query.language,
            "sb_travel_purpose": "leisure",
        }
        if query.latitude is not None and query.longitude is not None:
            params["latitude"] = f"{query.latitude:.6f}"
            params["longitude"] = f"{query.longitude:.6f}"
        if self._settings.affiliate_id:
            params["aid"] = self._settings.affiliate_id
        return f"{SEARCH_ENDPOINT}?{urlencode(params)}"

    # --- search -------------------------------------------------------------

    async def search(self, query: SearchQuery) -> SearchResult:
        client = await self._get_client()
        settings = self._settings

        place: Place | None = None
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
        else:
            place = Place(query.address, query.latitude, query.longitude)

        search_url = self.build_search_url(query)

        if place is None:
            return SearchResult(
                hotels=[],
                search_url=search_url,
                provider=self.name,
                note="I could not pin that address on the map, so here is a plain text search.",
            )

        found = await nearby_hotels(
            place,
            client=client,
            user_agent=settings.user_agent,
            limit=query.limit,
        )

        hotels = [
            Hotel(
                name=item.name,
                url=self.build_search_url(
                    query, term=f"{item.name}, {place.city or query.address}"
                ),
                address=item.street or place.city,
                stars=item.stars,
                distance_km=item.distance_km,
                provider_id=f"osm:{item.latitude:.5f},{item.longitude:.5f}",
            )
            for item in found
        ]

        note = None
        if not hotels:
            note = "No hotels mapped right at that address — the search link covers the area."

        return SearchResult(
            hotels=hotels, search_url=search_url, provider=self.name, note=note
        )
