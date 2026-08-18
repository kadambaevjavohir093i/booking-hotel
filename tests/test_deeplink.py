from datetime import date
from urllib.parse import parse_qs, urlparse

import pytest

from bot.config import Settings
from bot.parsing import parse_request
from bot.providers.base import Hotel, SearchQuery, SearchResult
from bot.providers.deeplink import DeepLinkProvider
from bot.formatting import results_message


@pytest.fixture
def provider():
    return DeepLinkProvider(Settings(telegram_token="test", affiliate_id="12345"))


@pytest.fixture
def query():
    return SearchQuery(
        address="780 Mission St, San Francisco",
        checkin=date(2026, 9, 12),
        checkout=date(2026, 9, 15),
        adults=2,
        rooms=1,
        latitude=37.7853,
        longitude=-122.4034,
    )


def test_url_carries_every_field(provider, query):
    params = parse_qs(urlparse(provider.build_search_url(query)).query)
    assert params["ss"] == ["780 Mission St, San Francisco"]
    assert params["checkin"] == ["2026-09-12"]
    assert params["checkout"] == ["2026-09-15"]
    assert params["group_adults"] == ["2"]
    assert params["no_rooms"] == ["1"]
    assert params["aid"] == ["12345"]
    assert params["latitude"] == ["37.785300"]


def test_affiliate_id_omitted_when_unset(query):
    provider = DeepLinkProvider(Settings(telegram_token="test"))
    assert "aid=" not in provider.build_search_url(query)


def test_coordinates_omitted_when_unknown(provider, query):
    bare = SearchQuery(
        address="somewhere",
        checkin=query.checkin,
        checkout=query.checkout,
        adults=1,
        rooms=1,
    )
    url = provider.build_search_url(bare)
    assert "latitude" not in url


def test_search_term_override(provider, query):
    url = provider.build_search_url(query, term="Hotel Zetta")
    assert parse_qs(urlparse(url).query)["ss"] == ["Hotel Zetta"]


def test_nights_derived_from_dates(query):
    assert query.nights == 3


def test_results_message_escapes_html():
    request = parse_request("Bed & Breakfast <Central>, 2 nights, 2 beds")
    result = SearchResult(
        hotels=[Hotel(name="A & B <Hotel>", url="https://example.com", price=120, currency="USD")],
        search_url="https://example.com/search",
        provider="test",
    )
    message = results_message(request, result)
    assert "&amp;" in message
    assert "<Hotel>" not in message
    assert "120 USD" in message


def test_price_label_variants():
    assert Hotel(name="a", url="u", price=310.5, currency="USD").price_label() == "310.50 USD"
    assert Hotel(name="a", url="u", price=1200.0, currency="EUR").price_label() == "1,200 EUR"
    assert Hotel(name="a", url="u").price_label() == "price on Booking.com"


def test_results_message_handles_no_hotels():
    request = parse_request("Nowhere, 1 night, 1 bed")
    result = SearchResult(hotels=[], search_url="https://example.com", provider="test", note="none found")
    message = results_message(request, result)
    assert "could not list" in message
    assert "none found" in message
