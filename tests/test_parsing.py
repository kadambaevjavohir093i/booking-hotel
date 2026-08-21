from datetime import date, timedelta

import pytest

from bot.parsing import ParseError, parse_request


def test_english_single_line():
    request = parse_request("Hilton Garden Inn, 780 Mission St San Francisco, 3 nights, 2 beds")
    assert request.nights == 3
    assert request.beds == 2
    assert "Hilton Garden Inn" in request.address
    assert "Mission St" in request.address
    assert "nights" not in request.address.lower()
    assert "beds" not in request.address.lower()


def test_days_and_guests_synonyms():
    request = parse_request("Radisson Blu Tashkent 5 days 4 guests")
    assert request.nights == 5
    assert request.beds == 4
    assert request.address == "Radisson Blu Tashkent"


def test_russian():
    request = parse_request("ул. Пушкина 10, Москва, 2 ночи, 1 кровать")
    assert request.nights == 2
    assert request.beds == 1
    assert "Пушкина" in request.address


def test_uzbek():
    request = parse_request("Amir Temur ko'chasi 15, Toshkent, 4 kun, 2 krovat")
    assert request.nights == 4
    assert request.beds == 2
    assert "Amir Temur" in request.address


def test_defaults_when_omitted():
    request = parse_request("Hotel Uzbekistan, Tashkent")
    assert request.nights == 1
    assert request.beds == 1
    # "N days" with no date means starting today.
    assert request.checkin_date == date.today()


def test_default_checkin_offset_is_configurable():
    request = parse_request("Hotel Uzbekistan, Tashkent", default_offset_days=1)
    assert request.checkin_date == date.today() + timedelta(days=1)


def test_days_from_today():
    request = parse_request("Hyatt Regency Tashkent, 3 days, 2 beds")
    assert request.checkin_date == date.today()
    assert request.checkout_date == date.today() + timedelta(days=3)


def test_checkout_follows_nights():
    request = parse_request("Grand Hotel, Vienna, 7 nights, 2 beds")
    assert (request.checkout_date - request.checkin_date).days == 7


def test_relative_date():
    request = parse_request("Ibis Kyiv, 2 nights, 1 bed, tomorrow")
    assert request.checkin_date == date.today() + timedelta(days=1)
    assert "tomorrow" not in request.address.lower()


def test_explicit_date_is_stripped_from_address():
    request = parse_request("Marriott Marquis, 3 nights, 2 beds, from 2027-03-04")
    assert request.checkin_date == date(2027, 3, 4)
    assert "2027" not in request.address


def test_past_bare_date_rolls_to_next_year():
    yesterday = date.today() - timedelta(days=1)
    request = parse_request(f"Hotel Astoria, 1 night, from {yesterday:%d %B}")
    assert request.checkin_date > date.today()


def test_rooms_never_exceed_beds():
    request = parse_request("Hotel California, 2 nights, 1 bed, 3 rooms")
    assert request.rooms == 1


def test_rooms_parsed():
    request = parse_request("Hotel California, 2 nights, 4 beds, 2 rooms")
    assert request.rooms == 2
    assert request.beds == 4


def test_values_are_clamped():
    request = parse_request("Somewhere, 99 nights, 99 beds")
    assert request.nights == 30
    assert request.beds == 30


def test_adults_track_beds():
    assert parse_request("Somewhere, 3 beds").adults == 3


def test_leading_preposition_removed():
    request = parse_request("Hotel Astoria for 3 nights for 2 beds")
    assert request.address == "Hotel Astoria"


@pytest.mark.parametrize("text", ["", "   ", "3 nights 2 beds"])
def test_rejects_input_without_address(text):
    with pytest.raises(ParseError):
        parse_request(text)


def test_summary_is_readable():
    summary = parse_request("Hotel Uzbekistan, Tashkent, 2 nights, 2 beds").summary()
    assert "2 night(s)" in summary
    assert "2 bed(s)" in summary
