"""Demand API adapter: payload mapping and graceful fallback."""

from datetime import date

import httpx
import pytest

from bot.config import Settings
from bot.providers import build_provider
from bot.providers.base import SearchQuery
from bot.providers.deeplink import DeepLinkProvider
from bot.providers.demand_api import DemandApiProvider

NOMINATIM_HIT = [
    {"lat": "41.311081", "lon": "69.240562", "display_name": "Tashkent", "address": {"city": "Tashkent"}}
]

API_PAYLOAD = {
    "data": [
        {
            "id": 123456,
            "name": {"en-gb": "Hotel Uzbekistan"},
            "url": "https://www.booking.com/hotel/uz/uzbekistan.html",
            "address": {"address": "45 Musaqonov ko'chasi"},
            "accommodation_class": {"value": 4},
            "reviews": {"score": 8.4, "count": 2130},
            "products": [{"price": {"total": {"amount": "310.50", "currency": "USD"}}}],
            "photos": [{"url": "https://cf.bstatic.com/photo.jpg"}],
        }
    ]
}


def _settings(**overrides) -> Settings:
    base = {
        "telegram_token": "test",
        "demand_api_key": "key",
        "demand_api_affiliate_id": "999",
    }
    base.update(overrides)
    return Settings(**base)


def _query() -> SearchQuery:
    return SearchQuery(
        address="Tashkent",
        checkin=date(2026, 9, 12),
        checkout=date(2026, 9, 15),
        adults=2,
        rooms=1,
        limit=5,
    )


def test_provider_selection_follows_credentials():
    assert isinstance(build_provider(_settings()), DemandApiProvider)
    assert isinstance(build_provider(Settings(telegram_token="test")), DeepLinkProvider)
    # A key with no affiliate id is not usable credentials.
    half = Settings(telegram_token="test", demand_api_key="key")
    assert isinstance(build_provider(half), DeepLinkProvider)


@pytest.mark.asyncio
async def test_api_response_maps_to_hotels():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if "nominatim" in request.url.host:
            return httpx.Response(200, json=NOMINATIM_HIT)
        captured["auth"] = request.headers.get("Authorization")
        captured["affiliate"] = request.headers.get("X-Affiliate-Id")
        return httpx.Response(200, json=API_PAYLOAD)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = DemandApiProvider(_settings(), client=client)
    result = await provider.search(_query())

    assert captured["auth"] == "Bearer key"
    assert captured["affiliate"] == "999"
    hotel = result.hotels[0]
    assert hotel.name == "Hotel Uzbekistan"
    assert hotel.price == 310.50
    assert hotel.currency == "USD"
    assert hotel.review_score == 8.4
    assert hotel.review_count == 2130
    assert hotel.stars == 4
    assert hotel.url.endswith("uzbekistan.html")
    assert hotel.price_label() == "310.50 USD"
    await provider.aclose()


@pytest.mark.asyncio
async def test_api_error_falls_back_to_deep_links():
    def handler(request: httpx.Request) -> httpx.Response:
        if "nominatim" in request.url.host:
            return httpx.Response(200, json=NOMINATIM_HIT)
        if "demandapi" in request.url.host:
            return httpx.Response(401, json={"error": "unauthorized"})
        return httpx.Response(200, json={"elements": []})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = DemandApiProvider(_settings(), client=client)
    result = await provider.search(_query())

    assert result.provider == "booking-deeplink"
    assert result.search_url.startswith("https://www.booking.com/searchresults.html")
    assert "did not answer" in (result.note or "")
    await provider.aclose()


@pytest.mark.asyncio
async def test_entries_without_a_name_are_dropped():
    def handler(request: httpx.Request) -> httpx.Response:
        if "nominatim" in request.url.host:
            return httpx.Response(200, json=NOMINATIM_HIT)
        return httpx.Response(200, json={"data": [{"id": 1}, API_PAYLOAD["data"][0]]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = DemandApiProvider(_settings(), client=client)
    result = await provider.search(_query())

    assert len(result.hotels) == 1
    await provider.aclose()
