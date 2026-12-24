"""Distance and ETA. Search filters and every reported ETA use these same functions."""

import math

from app.core.config import get_settings

_EARTH_RADIUS_KM = 6371.0


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * _EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def travel_minutes(distance_km: float) -> int:
    s = get_settings()
    return math.ceil(distance_km / s.travel_speed_kmh * 60) + s.pickup_buffer_minutes


def eta_minutes(prep_minutes: int, travel: int) -> int:
    """Delivery ETA for a dish (or an order, using its slowest dish's prep time)."""
    return prep_minutes + travel
