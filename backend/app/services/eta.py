"""Deterministic, SIMULATED delivery ETA.

ETA (minutes) = preparation_time + handoff_buffer + travel_time
travel_time   = haversine_distance_km / average_speed_kmph * 60

This is a straight-line (great-circle) estimate with a configurable average
speed. It is NOT road routing and does NOT use live traffic. Every API/MCP
response that exposes an ETA labels it as simulated.
"""

import math
from dataclasses import dataclass

EARTH_RADIUS_KM = 6371.0088


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two WGS84 points in kilometres."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


@dataclass(frozen=True)
class EtaEstimate:
    prep_minutes: int
    travel_minutes: int
    handoff_minutes: int
    distance_km: float
    total_minutes: int
    simulated: bool = True
    method: str = "haversine_straight_line"


def estimate_eta(
    prep_minutes: int,
    distance_km: float,
    avg_speed_kmph: float,
    handoff_minutes: int,
) -> EtaEstimate:
    if prep_minutes < 0:
        raise ValueError("prep_minutes must be >= 0")
    if distance_km < 0:
        raise ValueError("distance_km must be >= 0")
    if avg_speed_kmph <= 0:
        raise ValueError("avg_speed_kmph must be > 0")
    travel = math.ceil(distance_km / avg_speed_kmph * 60)
    total = prep_minutes + handoff_minutes + travel
    return EtaEstimate(
        prep_minutes=prep_minutes,
        travel_minutes=travel,
        handoff_minutes=handoff_minutes,
        distance_km=round(distance_km, 2),
        total_minutes=total,
    )
