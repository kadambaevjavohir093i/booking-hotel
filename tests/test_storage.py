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


def test_profile_round_trip_and_upsert(tmp_path):
    from bot.booking import GuestProfile

    storage = Storage(str(tmp_path / "bookings.db"))
    assert storage.get_profile(5) is None

    storage.save_profile(5, GuestProfile("Martin", "Smith", "m@example.com", "+998901234567"))
    profile = storage.get_profile(5)
    assert (profile.first_name, profile.email) == ("Martin", "m@example.com")

    # Running /setup again replaces rather than duplicates.
    storage.save_profile(5, GuestProfile("Eliot", "Jones", "e@example.com", "+123456789"))
    assert storage.get_profile(5).first_name == "Eliot"

    storage.delete_profile(5)
    assert storage.get_profile(5) is None


def _order(partner_order_id="po-1", status="ok", amount=120.0):
    from bot.providers.ratehawk import Order

    return Order(
        partner_order_id=partner_order_id,
        order_id=999,
        status=status,
        hotel_name="Hotel Uzbekistan",
        checkin="2026-09-12",
        checkout="2026-09-15",
        amount=amount,
        currency="USD",
        confirmation_number="ABC123",
    )


def test_order_round_trip(tmp_path):
    storage = Storage(str(tmp_path / "bookings.db"))
    storage.save_order(7, _order())

    rows = storage.orders(7)
    assert len(rows) == 1
    assert rows[0]["hotel_name"] == "Hotel Uzbekistan"
    assert rows[0]["confirmation_number"] == "ABC123"


def test_saving_the_same_order_twice_updates_in_place(tmp_path):
    storage = Storage(str(tmp_path / "bookings.db"))
    storage.save_order(7, _order(status="processing"))
    storage.save_order(7, _order(status="ok"))

    rows = storage.orders(7)
    assert len(rows) == 1  # not two reservations
    assert rows[0]["status"] == "ok"


def test_orders_are_scoped_to_their_owner(tmp_path):
    storage = Storage(str(tmp_path / "bookings.db"))
    storage.save_order(7, _order("po-mine"))

    assert storage.get_order("po-mine", user_id=7) is not None
    # Another user cannot reach it even knowing the reference.
    assert storage.get_order("po-mine", user_id=8) is None


def test_status_update(tmp_path):
    storage = Storage(str(tmp_path / "bookings.db"))
    storage.save_order(7, _order())
    storage.set_order_status("po-1", "cancelled")
    assert storage.get_order("po-1", 7)["status"] == "cancelled"
