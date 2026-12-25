from datetime import UTC, datetime, timedelta

import pytest

from app.services.lifecycle import (
    InvalidTransition,
    OrderStatus,
    SimDurations,
    assert_transition,
    can_cancel,
    estimated_delivery_at,
    pending_transitions,
)

D = SimDurations(placed=10, accepted=20, preparing=30, out_for_delivery=40)
T0 = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)


def test_valid_forward_transitions():
    assert_transition(OrderStatus.PLACED, OrderStatus.ACCEPTED)
    assert_transition(OrderStatus.ACCEPTED, OrderStatus.PREPARING)
    assert_transition(OrderStatus.PREPARING, OrderStatus.OUT_FOR_DELIVERY)
    assert_transition(OrderStatus.OUT_FOR_DELIVERY, OrderStatus.DELIVERED)


@pytest.mark.parametrize(
    "current,target",
    [
        (OrderStatus.PLACED, OrderStatus.DELIVERED),
        (OrderStatus.PLACED, OrderStatus.PREPARING),
        (OrderStatus.DELIVERED, OrderStatus.CANCELLED),
        (OrderStatus.DELIVERED, OrderStatus.PLACED),
        (OrderStatus.CANCELLED, OrderStatus.ACCEPTED),
        (OrderStatus.PREPARING, OrderStatus.CANCELLED),
        (OrderStatus.OUT_FOR_DELIVERY, OrderStatus.PREPARING),
    ],
)
def test_invalid_transitions_rejected(current, target):
    with pytest.raises(InvalidTransition):
        assert_transition(current, target)


def test_cancellation_eligibility():
    assert can_cancel(OrderStatus.PLACED)
    assert can_cancel(OrderStatus.ACCEPTED)
    assert not can_cancel(OrderStatus.PREPARING)
    assert not can_cancel(OrderStatus.OUT_FOR_DELIVERY)
    assert not can_cancel(OrderStatus.DELIVERED)
    assert not can_cancel(OrderStatus.CANCELLED)


def test_no_progress_before_first_interval():
    assert pending_transitions(OrderStatus.PLACED, T0, T0 + timedelta(seconds=9), D) == []


def test_progress_is_deterministic_and_timestamped_at_schedule():
    now = T0 + timedelta(seconds=35)  # past ACCEPTED (10s) and PREPARING (30s)
    got = pending_transitions(OrderStatus.PLACED, T0, now, D)
    assert got == [
        (OrderStatus.ACCEPTED, T0 + timedelta(seconds=10)),
        (OrderStatus.PREPARING, T0 + timedelta(seconds=30)),
    ]


def test_only_unrecorded_transitions_returned():
    now = T0 + timedelta(seconds=35)
    got = pending_transitions(OrderStatus.ACCEPTED, T0, now, D)
    assert got == [(OrderStatus.PREPARING, T0 + timedelta(seconds=30))]


def test_full_delivery():
    now = T0 + timedelta(hours=1)
    got = pending_transitions(OrderStatus.PLACED, T0, now, D)
    assert [s for s, _ in got] == [
        OrderStatus.ACCEPTED,
        OrderStatus.PREPARING,
        OrderStatus.OUT_FOR_DELIVERY,
        OrderStatus.DELIVERED,
    ]
    assert estimated_delivery_at(T0, D) == T0 + timedelta(seconds=100)


def test_terminal_states_never_progress():
    later = T0 + timedelta(hours=5)
    assert pending_transitions(OrderStatus.CANCELLED, T0, later, D) == []
    assert pending_transitions(OrderStatus.DELIVERED, T0, later, D) == []
