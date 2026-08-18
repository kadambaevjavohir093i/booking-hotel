"""Telegram message rendering."""

from __future__ import annotations

from html import escape

from .parsing import BookingRequest
from .providers.base import Hotel, SearchResult


def escape_html(text: str) -> str:
    return escape(text, quote=False)


def request_header(request: BookingRequest) -> str:
    return (
        f"🔎 <b>{escape_html(request.address)}</b>\n"
        f"📅 {request.checkin_date:%a %d %b %Y} → {request.checkout_date:%a %d %b %Y}"
        f"  ({request.nights} night{'s' if request.nights != 1 else ''})\n"
        f"🛏 {request.beds} bed{'s' if request.beds != 1 else ''}"
        f" · {request.rooms} room{'s' if request.rooms != 1 else ''}"
    )


def hotel_line(index: int, hotel: Hotel) -> str:
    bits: list[str] = [f"<b>{index}. {escape_html(hotel.name)}</b>"]

    facts: list[str] = []
    if hotel.stars:
        facts.append("⭐" * min(hotel.stars, 5))
    if hotel.review_score:
        reviews = f"{hotel.review_score:.1f}/10"
        if hotel.review_count:
            reviews += f" ({hotel.review_count:,} reviews)"
        facts.append(reviews)
    if hotel.distance_km is not None:
        facts.append(f"{hotel.distance_km * 1000:.0f} m away" if hotel.distance_km < 1
                     else f"{hotel.distance_km:.1f} km away")
    if hotel.price is not None:
        facts.append(f"from <b>{escape_html(hotel.price_label())}</b>")
    if facts:
        bits.append("   " + " · ".join(facts))
    if hotel.address:
        bits.append(f"   <i>{escape_html(hotel.address)}</i>")
    return "\n".join(bits)


def results_message(request: BookingRequest, result: SearchResult) -> str:
    parts = [request_header(request), ""]

    if result.hotels:
        parts.append("Options near that address:\n")
        for index, hotel in enumerate(result.hotels, start=1):
            parts.append(hotel_line(index, hotel))
            parts.append("")
    else:
        parts.append("I could not list individual properties for that address.")
        parts.append("")

    if result.note:
        parts.append(f"<i>{escape_html(result.note)}</i>")
        parts.append("")

    parts.append(
        "Tap a button below to open it on Booking.com with your dates, rooms and "
        "guests already filled in — you confirm and pay there."
    )
    return "\n".join(parts).strip()
