"""RateHawk client and booking engine, against a mocked API."""

from datetime import date

import httpx
import pytest

from bot.booking import BookingEngine, GuestProfile, PriceChanged
from bot.config import Settings
from bot.providers.base import SearchQuery
from bot.providers.ratehawk import (
    Rate,
    RateHawkClient,
    RateHawkError,
    RateHawkProvider,
    _split_guests,
)

PROFILE = GuestProfile(first_name="Martin", last_name="Smith",
                       email="martin@example.com", phone="+998901234567")


def _settings(**overrides) -> Settings:
    base = {
        "telegram_token": "test",
        "ratehawk_key_id": "1000",
        "ratehawk_key": "secret",
        "ratehawk_dry_run": False,
        "ratehawk_status_delay": 0.0,
    }
    base.update(overrides)
    return Settings(**base)


def _query(rooms: int = 1) -> SearchQuery:
    return SearchQuery(
        address="Amir Temur 15, Tashkent",
        checkin=date(2026, 9, 12),
        checkout=date(2026, 9, 15),
        adults=2,
        rooms=rooms,
        latitude=41.311081,
        longitude=69.240562,
        limit=5,
    )


def _rate(amount: float = 120.0, refundable: bool = True) -> Rate:
    return Rate(
        book_hash="h-original",
        hotel_id="test_hotel",
        hotel_name="Hotel Uzbekistan",
        room_name="Standard Double",
        amount=amount,
        currency="USD",
        free_cancellation_before="2026-09-10T12:00:00" if refundable else None,
    )


def _search_payload(*amounts: float) -> dict:
    return {
        "hotels": [
            {
                "id": "test_hotel",
                "name": "Hotel Uzbekistan",
                "rates": [
                    {
                        "book_hash": f"h-{amount}",
                        "room_name": f"Room {amount}",
                        "payment_options": {
                            "payment_types": [
                                {
                                    "amount": str(amount),
                                    "currency_code": "USD",
                                    "type": "deposit",
                                    "cancellation_penalties": {
                                        "free_cancellation_before": "2026-09-10T12:00:00"
                                    },
                                }
                            ]
                        },
                    }
                    for amount in amounts
                ],
            }
        ]
    }


def _ok(data: dict) -> httpx.Response:
    return httpx.Response(200, json={"data": data, "status": "ok", "error": None})


def _prebook_payload(amount: float = 120.0, book_hash: str = "h-fresh") -> dict:
    return {
        "hotels": [
            {
                "rates": [
                    {
                        "book_hash": book_hash,
                        "payment_options": {
                            "payment_types": [{"amount": str(amount), "currency_code": "USD"}]
                        },
                    }
                ]
            }
        ]
    }


FORM_PAYLOAD = {
    "order_id": 559350847,
    "partner_order_id": "x",
    "item_id": 128903852,
    "payment_types": [
        {"amount": "120.00", "currency_code": "USD", "type": "deposit",
         "is_need_credit_card_data": False, "is_need_cvc": False}
    ],
}


class FakeApi:
    """Records every call so tests can assert on the exact booking sequence."""

    def __init__(self, **payloads):
        self.calls: list[tuple[str, dict]] = []
        self.payloads = payloads
        self.status_sequence = list(payloads.get("statuses", [{"status": "ok"}]))

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = __import__("json").loads(request.content or b"{}")
        self.calls.append((path, body))

        if path.endswith("/search/serp/geo/"):
            return _ok(self.payloads.get("search", _search_payload(120.0)))
        if path.endswith("/hotel/prebook/"):
            return _ok(self.payloads.get("prebook", _prebook_payload()))
        if path.endswith("/hotel/order/booking/form/"):
            return _ok(self.payloads.get("form", FORM_PAYLOAD))
        if path.endswith("/hotel/order/booking/finish/"):
            return _ok({})
        if path.endswith("/hotel/order/booking/finish/status/"):
            nxt = self.status_sequence.pop(0) if len(self.status_sequence) > 1 else self.status_sequence[0]
            return _ok(nxt)
        if path.endswith("/hotel/order/cancel/"):
            return _ok({"cancelled": True})
        raise AssertionError(f"unexpected path {path}")

    @property
    def paths(self) -> list[str]:
        return [path for path, _ in self.calls]

    def body(self, suffix: str) -> dict:
        for path, body in self.calls:
            if path.endswith(suffix):
                return body
        raise AssertionError(f"no call to {suffix}")


def _engine(api: FakeApi, settings: Settings | None = None):
    settings = settings or _settings()
    client = httpx.AsyncClient(transport=httpx.MockTransport(api.handler))
    provider = RateHawkProvider(settings, client=client)
    provider.api = RateHawkClient(settings, client=client)
    return BookingEngine(provider, settings), provider


# --- client -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_flattens_rates_cheapest_first():
    api = FakeApi(search=_search_payload(240.0, 95.0, 150.0))
    engine, provider = _engine(api)

    rates, _ = await engine.find_rates(_query())
    assert [rate.amount for rate in rates] == [95.0, 150.0, 240.0]
    assert rates[0].hotel_name == "Hotel Uzbekistan"

    body = api.body("/search/serp/geo/")
    assert body["checkin"] == "2026-09-12"
    assert body["checkout"] == "2026-09-15"
    assert body["guests"] == [{"adults": 2, "children": []}]
    await provider.aclose()


@pytest.mark.asyncio
async def test_basic_auth_is_sent():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("Authorization")
        return _ok(_search_payload(100.0))

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    api = RateHawkClient(_settings(), client=client)
    await api.search_by_geo(_query())

    import base64
    assert base64.b64decode(seen["auth"].split()[1]).decode() == "1000:secret"
    await api.aclose()


@pytest.mark.asyncio
async def test_envelope_errors_raise():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": None, "status": "error", "error": "no_availability"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    api = RateHawkClient(_settings(), client=client)
    with pytest.raises(RateHawkError) as exc:
        await api.search_by_geo(_query())
    assert exc.value.code == "no_availability"
    await api.aclose()


# --- rate selection ---------------------------------------------------------


def test_pick_rate_prefers_refundable_then_cheapest():
    engine = BookingEngine(None, _settings())
    cheap_nonref = _rate(80.0, refundable=False)
    pricier_ref = _rate(110.0, refundable=True)
    assert engine.pick_rate([cheap_nonref, pricier_ref]) is pricier_ref


def test_pick_rate_takes_cheapest_when_refundable_not_preferred():
    engine = BookingEngine(None, _settings(ratehawk_prefer_refundable=False))
    cheap = _rate(80.0, refundable=False)
    assert engine.pick_rate([cheap, _rate(110.0)]) is cheap


def test_pick_rate_handles_empty():
    assert BookingEngine(None, _settings()).pick_rate([]) is None


# --- the booking sequence ---------------------------------------------------


@pytest.mark.asyncio
async def test_full_booking_calls_endpoints_in_order():
    api = FakeApi()
    engine, provider = _engine(api)

    order = await engine.book(rate=_rate(), profile=PROFILE, query=_query())

    assert api.paths == [
        "/api/b2b/v3/hotel/prebook/",
        "/api/b2b/v3/hotel/order/booking/form/",
        "/api/b2b/v3/hotel/order/booking/finish/",
        "/api/b2b/v3/hotel/order/booking/finish/status/",
    ]
    assert order.confirmed
    assert order.order_id == 559350847
    assert order.amount == 120.0
    await provider.aclose()


@pytest.mark.asyncio
async def test_booking_pays_from_deposit_never_a_card():
    api = FakeApi()
    engine, provider = _engine(api)
    await engine.book(rate=_rate(), profile=PROFILE, query=_query())

    payment = api.body("/booking/finish/")["payment_type"]
    assert payment["type"] == "deposit"
    assert payment["amount"] == "120.00"
    assert payment["currency_code"] == "USD"
    # Nothing card-shaped anywhere in the request.
    serialised = str(api.calls)
    for forbidden in ("card_number", "cvc", "pan", "expiry"):
        assert forbidden not in serialised
    await provider.aclose()


@pytest.mark.asyncio
async def test_guest_and_contact_details_are_sent():
    api = FakeApi()
    engine, provider = _engine(api)
    await engine.book(rate=_rate(), profile=PROFILE, query=_query())

    body = api.body("/booking/finish/")
    assert body["user"]["email"] == "martin@example.com"
    assert body["user"]["phone"] == "+998901234567"
    assert body["rooms"] == [{"guests": [{"first_name": "Martin", "last_name": "Smith"}]}]
    assert body["supplier_data"]["first_name_original"] == "Martin"
    await provider.aclose()


@pytest.mark.asyncio
async def test_fresh_hash_from_prebook_is_used_for_the_form():
    api = FakeApi(prebook=_prebook_payload(book_hash="h-reissued"))
    engine, provider = _engine(api)
    await engine.book(rate=_rate(), profile=PROFILE, query=_query())

    assert api.body("/booking/form/")["book_hash"] == "h-reissued"
    await provider.aclose()


@pytest.mark.asyncio
async def test_price_increase_beyond_tolerance_aborts_before_paying():
    api = FakeApi(prebook=_prebook_payload(amount=200.0))
    engine, provider = _engine(api)

    with pytest.raises(PriceChanged) as exc:
        await engine.book(rate=_rate(120.0), profile=PROFILE, query=_query())

    assert exc.value.quoted == 120.0
    assert exc.value.actual == 200.0
    # Critically: it stopped at prebook, so nothing was charged.
    assert "/api/b2b/v3/hotel/order/booking/finish/" not in api.paths
    await provider.aclose()


@pytest.mark.asyncio
async def test_price_drop_is_accepted_and_charged_at_the_lower_amount():
    api = FakeApi(prebook=_prebook_payload(amount=90.0))
    engine, provider = _engine(api)

    order = await engine.book(rate=_rate(120.0), profile=PROFILE, query=_query())
    assert order.amount == 90.0
    assert api.body("/booking/finish/")["payment_type"]["amount"] == "120.00"  # from form
    await provider.aclose()


@pytest.mark.asyncio
async def test_tiny_increase_within_tolerance_is_allowed():
    api = FakeApi(prebook=_prebook_payload(amount=121.0))
    engine, provider = _engine(api, _settings(ratehawk_price_tolerance=0.05))
    order = await engine.book(rate=_rate(120.0), profile=PROFILE, query=_query())
    assert order.confirmed
    await provider.aclose()


@pytest.mark.asyncio
async def test_rate_needing_a_credit_card_is_refused():
    form = {
        "order_id": 1,
        "payment_types": [
            {"amount": "120.00", "currency_code": "USD", "type": "now",
             "is_need_credit_card_data": True, "is_need_cvc": True}
        ],
    }
    api = FakeApi(form=form)
    engine, provider = _engine(api)

    with pytest.raises(RateHawkError) as exc:
        await engine.book(rate=_rate(), profile=PROFILE, query=_query())

    assert exc.value.code == "no_deposit_payment"
    assert "/api/b2b/v3/hotel/order/booking/finish/" not in api.paths
    await provider.aclose()


@pytest.mark.asyncio
async def test_dry_run_stops_before_payment():
    api = FakeApi()
    engine, provider = _engine(api, _settings(ratehawk_dry_run=True))

    order = await engine.book(rate=_rate(), profile=PROFILE, query=_query())

    assert order.status == "dry_run"
    assert api.paths == [
        "/api/b2b/v3/hotel/prebook/",
        "/api/b2b/v3/hotel/order/booking/form/",
    ]
    await provider.aclose()


@pytest.mark.asyncio
async def test_status_is_polled_until_it_settles():
    api = FakeApi(statuses=[{"status": "processing"}, {"status": "processing"}, {"status": "ok"}])
    engine, provider = _engine(api)

    order = await engine.book(rate=_rate(), profile=PROFILE, query=_query())

    assert order.confirmed
    assert api.paths.count("/api/b2b/v3/hotel/order/booking/finish/status/") == 3
    await provider.aclose()


@pytest.mark.asyncio
async def test_polling_gives_up_rather_than_hanging():
    api = FakeApi(statuses=[{"status": "processing"}])
    engine, provider = _engine(api, _settings(ratehawk_status_attempts=3, ratehawk_status_delay=0.0))

    with pytest.raises(RateHawkError) as exc:
        await engine.book(rate=_rate(), profile=PROFILE, query=_query())
    assert exc.value.code == "timeout"
    await provider.aclose()


@pytest.mark.asyncio
async def test_failed_booking_is_reported_not_silently_confirmed():
    api = FakeApi(statuses=[{"status": "error", "error": "insufficient_deposit"}])
    engine, provider = _engine(api)

    order = await engine.book(rate=_rate(), profile=PROFILE, query=_query())
    assert not order.confirmed
    assert "insufficient_deposit" in order.error
    await provider.aclose()


@pytest.mark.asyncio
async def test_partner_order_id_is_reused_so_retries_cannot_double_book():
    api = FakeApi()
    engine, provider = _engine(api)

    order = await engine.book(
        rate=_rate(), profile=PROFILE, query=_query(), partner_order_id="fixed-id"
    )
    assert order.partner_order_id == "fixed-id"
    assert api.body("/booking/form/")["partner_order_id"] == "fixed-id"
    assert api.body("/booking/finish/")["partner"]["partner_order_id"] == "fixed-id"
    await provider.aclose()


def test_generated_order_ids_are_unique():
    from bot.providers.ratehawk import new_partner_order_id

    assert len({new_partner_order_id() for _ in range(100)}) == 100


# --- guest splitting --------------------------------------------------------


def test_guests_spread_across_rooms():
    guests = [{"first_name": f"G{i}", "last_name": "X"} for i in range(4)]
    assert len(_split_guests(guests, 2)) == 2
    assert sum(len(room) for room in _split_guests(guests, 2)) == 4


def test_every_room_gets_at_least_one_guest():
    guests = [{"first_name": "Solo", "last_name": "X"}]
    rooms = _split_guests(guests, 3)
    assert len(rooms) == 3
    assert all(room for room in rooms)


def test_single_room_keeps_all_guests_together():
    guests = [{"first_name": "A", "last_name": "X"}, {"first_name": "B", "last_name": "X"}]
    assert _split_guests(guests, 1) == [guests]
