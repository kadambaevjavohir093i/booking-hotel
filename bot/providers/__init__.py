"""Hotel search backends.

``DeepLinkProvider`` works with no credentials at all and is the default.
``DemandApiProvider`` talks to Booking.com's official Demand API and is used
automatically when partner credentials are present in the environment.
"""

from __future__ import annotations

from ..config import Settings
from .base import Hotel, HotelProvider, SearchQuery, SearchResult
from .deeplink import DeepLinkProvider
from .demand_api import DemandApiProvider
from .ratehawk import RateHawkProvider

__all__ = [
    "Hotel",
    "HotelProvider",
    "SearchQuery",
    "SearchResult",
    "DeepLinkProvider",
    "DemandApiProvider",
    "RateHawkProvider",
    "build_provider",
]


def build_provider(settings: Settings) -> HotelProvider:
    """Pick the best provider the current configuration supports.

    RateHawk wins when configured because it is the only backend that can
    complete a booking rather than just describe one.
    """
    if settings.ratehawk_enabled:
        return RateHawkProvider(settings)
    if settings.demand_api_enabled:
        return DemandApiProvider(settings)
    return DeepLinkProvider(settings)
