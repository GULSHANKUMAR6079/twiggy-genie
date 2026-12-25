import math

import pytest

from app.services.eta import estimate_eta, haversine_km


def test_haversine_zero_distance():
    assert haversine_km(12.97, 77.59, 12.97, 77.59) == pytest.approx(0.0)


def test_haversine_known_distance_bengaluru_mg_road_to_koramangala():
    # MG Road (12.9756, 77.6050) -> Koramangala (12.9352, 77.6245) ~ 4.9 km straight line
    d = haversine_km(12.9756, 77.6050, 12.9352, 77.6245)
    assert 4.5 < d < 5.3


def test_haversine_symmetric():
    a = haversine_km(19.07, 72.87, 28.61, 77.20)
    b = haversine_km(28.61, 77.20, 19.07, 72.87)
    assert a == pytest.approx(b)


def test_eta_formula():
    est = estimate_eta(prep_minutes=15, distance_km=5.0, avg_speed_kmph=20, handoff_minutes=5)
    assert est.travel_minutes == 15
    assert est.total_minutes == 35
    assert est.simulated is True


def test_eta_rounds_travel_up():
    est = estimate_eta(prep_minutes=10, distance_km=1.01, avg_speed_kmph=20, handoff_minutes=0)
    assert est.travel_minutes == math.ceil(1.01 / 20 * 60)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"prep_minutes": -1, "distance_km": 1, "avg_speed_kmph": 20, "handoff_minutes": 0},
        {"prep_minutes": 1, "distance_km": -1, "avg_speed_kmph": 20, "handoff_minutes": 0},
        {"prep_minutes": 1, "distance_km": 1, "avg_speed_kmph": 0, "handoff_minutes": 0},
    ],
)
def test_eta_rejects_invalid_inputs(kwargs):
    with pytest.raises(ValueError):
        estimate_eta(**kwargs)
