"""Address lookup and nearby-hotel discovery via OpenStreetMap.

Nominatim turns the address the user typed into coordinates; Overpass then
lists the hotels around that point. Both are free and need no API key, which
is what lets the bot return real, named options out of the box.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

import httpx

log = logging.getLogger(__name__)

OVERPASS_URL = "https://overpass-api.de/api/interpreter"


@dataclass(frozen=True)
class Place:
    display_name: str
    latitude: float
    longitude: float
    city: str | None = None
    country: str | None = None


@dataclass(frozen=True)
class NearbyHotel:
    name: str
    latitude: float
    longitude: float
    distance_km: float
    street: str | None = None
    stars: int | None = None


async def geocode(
    address: str, *, client: httpx.AsyncClient, url: str, user_agent: str, language: str = "en"
) -> Place | None:
    """Resolve a free-form address to a point, or ``None`` if nothing matches."""
    params = {
        "q": address,
        "format": "jsonv2",
        "limit": "1",
        "addressdetails": "1",
        "accept-language": language,
    }
    try:
        response = await client.get(
            url, params=params, headers={"User-Agent": user_agent}, timeout=20.0
        )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("geocoding failed for %r: %s", address, exc)
        return None

    if not payload:
        return None

    hit = payload[0]
    details = hit.get("address") or {}
    return Place(
        display_name=hit.get("display_name", address),
        latitude=float(hit["lat"]),
        longitude=float(hit["lon"]),
        city=details.get("city") or details.get("town") or details.get("village"),
        country=details.get("country"),
    )


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    from math import asin, cos, radians, sin, sqrt

    r = 6371.0
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 2 * r * asin(sqrt(a))


async def nearby_hotels(
    place: Place,
    *,
    client: httpx.AsyncClient,
    user_agent: str,
    radius_m: int = 1500,
    limit: int = 10,
) -> list[NearbyHotel]:
    """List accommodation around ``place``, nearest first.

    Widens the radius once if the first pass comes back empty, which happens a
    lot for addresses outside dense city centres.
    """
    for attempt_radius in (radius_m, radius_m * 4):
        query = f"""
        [out:json][timeout:25];
        (
          node["tourism"~"^(hotel|guest_house|hostel|apartment|motel)$"](around:{attempt_radius},{place.latitude},{place.longitude});
          way["tourism"~"^(hotel|guest_house|hostel|apartment|motel)$"](around:{attempt_radius},{place.latitude},{place.longitude});
        );
        out center tags {limit * 4};
        """
        try:
            response = await client.post(
                OVERPASS_URL,
                content=query.encode("utf-8"),
                headers={"User-Agent": user_agent, "Content-Type": "text/plain"},
                timeout=30.0,
            )
            response.raise_for_status()
            elements = response.json().get("elements", [])
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("overpass lookup failed near %s: %s", place.display_name, exc)
            return []

        hotels: list[NearbyHotel] = []
        seen: set[str] = set()
        for element in elements:
            tags = element.get("tags") or {}
            name = tags.get("name") or tags.get("name:en")
            if not name or name.lower() in seen:
                continue
            seen.add(name.lower())

            center = element.get("center") or element
            lat, lon = center.get("lat"), center.get("lon")
            if lat is None or lon is None:
                continue

            street = " ".join(
                part
                for part in (tags.get("addr:housenumber"), tags.get("addr:street"))
                if part
            ) or None

            stars_raw = tags.get("stars")
            try:
                stars = int(float(stars_raw)) if stars_raw else None
            except ValueError:
                stars = None

            hotels.append(
                NearbyHotel(
                    name=name,
                    latitude=float(lat),
                    longitude=float(lon),
                    distance_km=_haversine_km(place.latitude, place.longitude, float(lat), float(lon)),
                    street=street,
                    stars=stars,
                )
            )

        if hotels:
            hotels.sort(key=lambda h: h.distance_km)
            return hotels[:limit]

        await asyncio.sleep(0)  # let the loop breathe before the wider retry

    return []
