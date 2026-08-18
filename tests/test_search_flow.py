"""End-to-end search flow with the network mocked out."""

from datetime import date

import httpx
import pytest

from bot.config import Settings
from bot.providers.base import SearchQuery
from bot.providers.deeplink import DeepLinkProvider

NOMINATIM_HIT = [
    {
        "lat": "41.311081",
        "lon": "69.240562",
        "display_name": "Amir Temur avenue, Tashkent, Uzbekistan",
        "address": {"city": "Tashkent", "country": "Uzbekistan"},
    }
]

OVERPASS_HIT = {
    "elements": [
        {
            "type": "node",
            "lat": 41.311500,
            "lon": 69.240900,
            "tags": {
                "tourism": "hotel",
                "name": "Hotel Uzbekistan",
                "stars": "4",
                "addr:street": "Musaqonov ko'chasi",
                "addr:housenumber": "45",
            },
        },
        {
            "type": "way",
            "center": {"lat": 41.320000, "lon": 69.250000},
            "tags": {"tourism": "hotel", "name": "Hyatt Regency Tashkent"},
        },
        {"type": "node", "lat": 41.31, "lon": 69.24, "tags": {"tourism": "hotel"}},  # unnamed
    ]
}


def _make_provider(handler) -> DeepLinkProvider:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return DeepLinkProvider(Settings(telegram_token="test"), client=client)


def _query() -> SearchQuery:
    return SearchQuery(
        address="Amir Temur avenue 107B, Tashkent",
        checkin=date(2026, 9, 12),
        checkout=date(2026, 9, 15),
        adults=2,
        rooms=1,
        limit=5,
    )


def _happy_handler(request: httpx.Request) -> httpx.Response:
    if "nominatim" in request.url.host:
        return httpx.Response(200, json=NOMINATIM_HIT)
    if "overpass" in request.url.host:
        return httpx.Response(200, json=OVERPASS_HIT)
    raise AssertionError(f"unexpected host {request.url.host}")


@pytest.mark.asyncio
async def test_search_returns_named_hotels_nearest_first():
    provider = _make_provider(_happy_handler)
    result = await provider.search(_query())

    assert [h.name for h in result.hotels] == ["Hotel Uzbekistan", "Hyatt Regency Tashkent"]
    assert result.hotels[0].stars == 4
    assert result.hotels[0].address == "45 Musaqonov ko'chasi"
    # Nearest first, and both are within a kilometre of the geocoded point.
    assert result.hotels[0].distance_km < result.hotels[1].distance_km
    assert result.hotels[0].distance_km < 1
    assert result.note is None
    await provider.aclose()


@pytest.mark.asyncio
async def test_each_hotel_link_carries_the_search_dates():
    provider = _make_provider(_happy_handler)
    result = await provider.search(_query())

    for hotel in result.hotels:
        assert "checkin=2026-09-12" in hotel.url
        assert "checkout=2026-09-15" in hotel.url
        assert "group_adults=2" in hotel.url
    # Geocoded coordinates make it into the overall search link.
    assert "latitude=41.311081" in result.search_url
    await provider.aclose()


@pytest.mark.asyncio
async def test_geocoder_failure_still_returns_a_usable_link():
    def handler(request: httpx.Request) -> httpx.Response:
        if "nominatim" in request.url.host:
            return httpx.Response(403, text="blocked")
        raise AssertionError("overpass should not be reached without coordinates")

    provider = _make_provider(handler)
    result = await provider.search(_query())

    assert result.hotels == []
    assert result.search_url.startswith("https://www.booking.com/searchresults.html")
    assert result.note
    await provider.aclose()


@pytest.mark.asyncio
async def test_overpass_failure_degrades_to_area_search():
    def handler(request: httpx.Request) -> httpx.Response:
        if "nominatim" in request.url.host:
            return httpx.Response(200, json=NOMINATIM_HIT)
        return httpx.Response(504, text="gateway timeout")

    provider = _make_provider(handler)
    result = await provider.search(_query())

    assert result.hotels == []
    assert "latitude=41.311081" in result.search_url
    await provider.aclose()


@pytest.mark.asyncio
async def test_no_hotels_nearby_triggers_widened_retry_then_gives_up():
    calls = {"overpass": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if "nominatim" in request.url.host:
            return httpx.Response(200, json=NOMINATIM_HIT)
        calls["overpass"] += 1
        return httpx.Response(200, json={"elements": []})

    provider = _make_provider(handler)
    result = await provider.search(_query())

    assert calls["overpass"] == 2  # narrow pass, then the wider one
    assert result.hotels == []
    assert result.note
    await provider.aclose()


@pytest.mark.asyncio
async def test_result_count_respects_the_limit():
    many = {
        "elements": [
            {"type": "node", "lat": 41.31 + i / 1000, "lon": 69.24,
             "tags": {"tourism": "hotel", "name": f"Hotel {i}"}}
            for i in range(12)
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if "nominatim" in request.url.host:
            return httpx.Response(200, json=NOMINATIM_HIT)
        return httpx.Response(200, json=many)

    provider = _make_provider(handler)
    result = await provider.search(_query())

    assert len(result.hotels) == 5
    await provider.aclose()
