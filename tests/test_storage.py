from bot.parsing import parse_request
from bot.providers.base import Hotel
from bot.storage import Storage


def test_record_and_history_round_trip(tmp_path):
    storage = Storage(str(tmp_path / "nested" / "bookings.db"))
    request = parse_request("Hotel Uzbekistan, Tashkent, 3 nights, 2 beds")

    row_id = storage.record(
        user_id=42,
        username="tester",
        raw_message="Hotel Uzbekistan, Tashkent, 3 nights, 2 beds",
        request=request,
        provider="booking-deeplink",
        search_url="https://www.booking.com/searchresults.html?ss=x",
        hotels=[Hotel(name="Hotel Uzbekistan", url="https://example.com", price=310.5, currency="USD")],
    )
    assert row_id > 0

    rows = storage.history(42)
    assert len(rows) == 1
    assert rows[0]["address"] == "Hotel Uzbekistan, Tashkent"
    assert rows[0]["nights"] == 3
    assert rows[0]["beds"] == 2
    assert rows[0]["checkin"] == request.checkin_date.isoformat()
    assert "Hotel Uzbekistan" in rows[0]["results"]


def test_history_is_scoped_per_user(tmp_path):
    storage = Storage(str(tmp_path / "bookings.db"))
    request = parse_request("Somewhere, 1 night, 1 bed")
    for user_id in (1, 2, 2):
        storage.record(
            user_id=user_id, username=None, raw_message="x", request=request,
            provider="test", search_url="https://example.com", hotels=[],
        )

    assert len(storage.history(1)) == 1
    assert len(storage.history(2)) == 2
    assert storage.history(3) == []


def test_history_respects_limit(tmp_path):
    storage = Storage(str(tmp_path / "bookings.db"))
    request = parse_request("Somewhere, 1 night, 1 bed")
    for _ in range(8):
        storage.record(
            user_id=7, username=None, raw_message="x", request=request,
            provider="test", search_url="https://example.com", hotels=[],
        )
    assert len(storage.history(7, limit=3)) == 3
