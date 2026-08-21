"""Turn a free-form Telegram message into a structured search request.

The bot is meant to accept whatever the user naturally types::

    Hilton Garden Inn, 780 Mission St San Francisco, 3 nights, 2 beds
    Hotel Astoria Tashkent 5 kun 2 krovat from 12 Sept
    ул. Амира Темура 15, Ташкент, 4 ночи, 3 кровати

so the parser pulls the numbers it recognises out of the text and treats
whatever is left over as the address.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from dateutil import parser as dateparser

# --- vocabulary -------------------------------------------------------------
# English, Russian and Uzbek, because those are what this bot's users type.

_NIGHT_WORDS = r"(?:nights?|nite?s?|days?|d|kun|kecha|kechalik|sutok|sutki|ноч(?:ь|и|ей)|дн(?:я|ей|ь)|день|суток)"
_BED_WORDS = r"(?:beds?|bedded|sleeps?|guests?|adults?|people|persons?|pax|p|krovat(?:lar)?|joy|kishi|odam|кроват(?:ь|и|ей)|мест(?:о|а)?|человек(?:а)?|гост(?:ь|я|ей)|взросл(?:ый|ых))"
_ROOM_WORDS = r"(?:rooms?|xona(?:lar)?|номер(?:а|ов)?|комнат(?:а|ы|у))"

_NIGHTS_RE = re.compile(rf"(\d{{1,2}})\s*{_NIGHT_WORDS}\b", re.IGNORECASE | re.UNICODE)
_BEDS_RE = re.compile(rf"(\d{{1,2}})\s*{_BED_WORDS}\b", re.IGNORECASE | re.UNICODE)
_ROOMS_RE = re.compile(rf"(\d{{1,2}})\s*{_ROOM_WORDS}\b", re.IGNORECASE | re.UNICODE)

# "for 3 nights" / "на 3 ночи" — the leading preposition should vanish too.
_LEADING_PREP = r"(?:for|on|from|starting|за|на|с|uchun|dan)?\s*"

_CHECKIN_RE = re.compile(
    r"\b(?:from|starting|check[\s-]?in|check[\s-]?in\s+on|с|начиная\s+с|dan)\s+"
    r"([0-9]{1,4}[./-][0-9]{1,2}(?:[./-][0-9]{2,4})?"
    r"|[0-9]{1,2}\s+\w+(?:\s+[0-9]{4})?"
    r"|\w+\s+[0-9]{1,2}(?:,?\s+[0-9]{4})?)",
    re.IGNORECASE | re.UNICODE,
)

_RELATIVE_DATES: dict[str, int] = {
    "today": 0,
    "tonight": 0,
    "сегодня": 0,
    "bugun": 0,
    "tomorrow": 1,
    "завтра": 1,
    "ertaga": 1,
    "day after tomorrow": 2,
    "послезавтра": 2,
    "indinga": 2,
}

MAX_NIGHTS = 30
MAX_BEDS = 30
MAX_ROOMS = 10


class ParseError(ValueError):
    """The message did not contain enough to search with."""


# "3 days" with no date means "starting today" — that is how people phrase it.
DEFAULT_CHECKIN_OFFSET_DAYS = 0


@dataclass
class BookingRequest:
    """A search the user has asked for, with the gaps filled by defaults."""

    address: str
    nights: int = 1
    beds: int = 1
    rooms: int = 1
    checkin: date | None = None
    default_offset_days: int = DEFAULT_CHECKIN_OFFSET_DAYS

    @property
    def checkin_date(self) -> date:
        """Check-in, defaulting to today when the user did not name a date."""
        if self.checkin:
            return self.checkin
        return date.today() + timedelta(days=self.default_offset_days)

    @property
    def checkout_date(self) -> date:
        return self.checkin_date + timedelta(days=self.nights)

    @property
    def adults(self) -> int:
        """Booking.com searches by guests; one bed per guest is the sane mapping."""
        return max(self.beds, 1)

    def missing_fields(self) -> list[str]:
        missing = []
        if not self.address.strip():
            missing.append("address")
        return missing

    def summary(self) -> str:
        return (
            f"{self.address} — {self.nights} night(s), {self.beds} bed(s), "
            f"{self.rooms} room(s), {self.checkin_date:%d %b %Y} → {self.checkout_date:%d %b %Y}"
        )


def _clamp(value: int, lo: int, hi: int) -> int:
    return max(lo, min(value, hi))


def _extract_relative_date(text: str) -> tuple[date | None, str]:
    lowered = text.lower()
    # Longest phrase first so "day after tomorrow" beats "tomorrow".
    for word in sorted(_RELATIVE_DATES, key=len, reverse=True):
        idx = lowered.find(word)
        if idx != -1:
            found = date.today() + timedelta(days=_RELATIVE_DATES[word])
            cleaned = text[:idx] + " " + text[idx + len(word) :]
            return found, cleaned
    return None, text


def _extract_checkin(text: str) -> tuple[date | None, str]:
    found, text = _extract_relative_date(text)
    if found:
        return found, text

    match = _CHECKIN_RE.search(text)
    if not match:
        return None, text

    candidate = match.group(1).strip()
    # ISO dates are unambiguous; everything else is read day-first, which is
    # what users of this bot write.
    iso_first = bool(re.match(r"^\d{4}-\d{1,2}-\d{1,2}$", candidate))
    try:
        parsed = dateparser.parse(
            candidate,
            dayfirst=not iso_first,
            yearfirst=iso_first,
            fuzzy=False,
            default=_default_for_parse(),
        ).date()
    except (ValueError, OverflowError, TypeError, AttributeError):
        return None, text

    # A bare "3 Sept" that already went by means next year.
    if parsed < date.today():
        try:
            parsed = parsed.replace(year=parsed.year + 1)
        except ValueError:  # 29 Feb
            parsed = parsed + timedelta(days=365)

    cleaned = text[: match.start()] + " " + text[match.end() :]
    return parsed, cleaned


def _default_for_parse():
    from datetime import datetime

    today = date.today()
    return datetime(today.year, today.month, today.day)


def _extract_number(pattern: re.Pattern[str], text: str, lo: int, hi: int) -> tuple[int | None, str]:
    match = pattern.search(text)
    if not match:
        return None, text
    value = _clamp(int(match.group(1)), lo, hi)

    # Swallow a preposition sitting right in front of the number.
    start = match.start()
    prefix = text[:start]
    prep = re.search(_LEADING_PREP + r"$", prefix, re.IGNORECASE | re.UNICODE)
    if prep and prep.group(0).strip():
        start = prep.start()

    cleaned = text[:start] + " " + text[match.end() :]
    return value, cleaned


def _tidy_address(text: str) -> str:
    text = re.sub(r"[,;]{2,}", ",", text)
    text = re.sub(r"\s+", " ", text)
    text = text.strip(" ,;:-–—\t\n")
    # Drop separators left stranded by removed segments: "Hotel , , Tashkent".
    text = re.sub(r"\s*,\s*(,\s*)+", ", ", text)
    return text.strip(" ,;:-–—")


def parse_request(
    message: str, *, default_offset_days: int = DEFAULT_CHECKIN_OFFSET_DAYS
) -> BookingRequest:
    """Parse a free-form request. Raises :class:`ParseError` if no address is left."""
    if not message or not message.strip():
        raise ParseError("empty message")

    text = message.strip()
    checkin, text = _extract_checkin(text)
    nights, text = _extract_number(_NIGHTS_RE, text, 1, MAX_NIGHTS)
    beds, text = _extract_number(_BEDS_RE, text, 1, MAX_BEDS)
    rooms, text = _extract_number(_ROOMS_RE, text, 1, MAX_ROOMS)

    address = _tidy_address(text)
    if not address or not re.search(r"[^\W\d_]", address, re.UNICODE):
        raise ParseError("no address found in message")

    request = BookingRequest(
        address=address,
        nights=nights or 1,
        beds=beds or 1,
        rooms=rooms or 1,
        checkin=checkin,
        default_offset_days=default_offset_days,
    )
    # More beds than rooms can hold is fine; fewer is not what the user meant.
    if request.rooms > request.beds:
        request.rooms = request.beds
    return request
