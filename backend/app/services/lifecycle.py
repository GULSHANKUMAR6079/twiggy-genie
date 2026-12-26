"""Order lifecycle state machine + deterministic time-based simulator.

PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED
CANCELLED is reachable only from PLACED or ACCEPTED (before cooking starts).

Simulator design ("lazy progression"):
Instead of a background worker (which free hosting tiers put to sleep), the
expected state is a pure function of (placed_at, now, durations). Whenever an
order is read/tracked we advance it to the expected state and record one
event per transition, timestamped at the *scheduled* transition time, not the
read time. This is deterministic, needs no manual DB edits, and tests can
inject `now` instead of sleeping.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum


class OrderStatus(StrEnum):
    PLACED = "PLACED"
    ACCEPTED = "ACCEPTED"
    PREPARING = "PREPARING"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


FORWARD_SEQUENCE: tuple[OrderStatus, ...] = (
    OrderStatus.PLACED,
    OrderStatus.ACCEPTED,
    OrderStatus.PREPARING,
    OrderStatus.OUT_FOR_DELIVERY,
    OrderStatus.DELIVERED,
)

CANCELLABLE: frozenset[OrderStatus] = frozenset({OrderStatus.PLACED, OrderStatus.ACCEPTED})
TERMINAL: frozenset[OrderStatus] = frozenset({OrderStatus.DELIVERED, OrderStatus.CANCELLED})

STATUS_LABELS: dict[OrderStatus, str] = {
    OrderStatus.PLACED: "Order Placed",
    OrderStatus.ACCEPTED: "Order Confirmed",
    OrderStatus.PREPARING: "Preparing Your Food",
    OrderStatus.OUT_FOR_DELIVERY: "Out for Delivery",
    OrderStatus.DELIVERED: "Delivered",
    OrderStatus.CANCELLED: "Cancelled",
}

CUSTOMER_TRANSITION_NOTES: dict[OrderStatus, str] = {
    OrderStatus.PLACED: "We've received your order and sent it to the restaurant.",
    OrderStatus.ACCEPTED: "The restaurant confirmed your order.",
    OrderStatus.PREPARING: "The kitchen is preparing your food.",
    OrderStatus.OUT_FOR_DELIVERY: "Your order is on the way to your doorstep.",
    OrderStatus.DELIVERED: "Your order has been delivered.",
    OrderStatus.CANCELLED: "Your order has been cancelled.",
}


def status_label(status: OrderStatus | str) -> str:
    """Return the customer-facing label for an internal OrderStatus enum value."""
    try:
        enum_val = status if isinstance(status, OrderStatus) else OrderStatus(status)
    except ValueError:
        return str(status).replace("_", " ").title()
    return STATUS_LABELS[enum_val]


def customer_transition_note(status: OrderStatus | str) -> str:
    """Return a customer-friendly activity description for an order lifecycle stage."""
    try:
        enum_val = status if isinstance(status, OrderStatus) else OrderStatus(status)
    except ValueError:
        return "Order status updated."
    return CUSTOMER_TRANSITION_NOTES[enum_val]

ALLOWED_TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.PLACED: frozenset({OrderStatus.ACCEPTED, OrderStatus.CANCELLED}),
    OrderStatus.ACCEPTED: frozenset({OrderStatus.PREPARING, OrderStatus.CANCELLED}),
    OrderStatus.PREPARING: frozenset({OrderStatus.OUT_FOR_DELIVERY}),
    OrderStatus.OUT_FOR_DELIVERY: frozenset({OrderStatus.DELIVERED}),
    OrderStatus.DELIVERED: frozenset(),
    OrderStatus.CANCELLED: frozenset(),
}


class InvalidTransition(Exception):
    def __init__(self, current: OrderStatus, target: OrderStatus):
        super().__init__(f"Cannot transition order from {current} to {target}")
        self.current = current
        self.target = target


def assert_transition(current: OrderStatus, target: OrderStatus) -> None:
    if target not in ALLOWED_TRANSITIONS[current]:
        raise InvalidTransition(current, target)


def can_cancel(current: OrderStatus) -> bool:
    return current in CANCELLABLE


@dataclass(frozen=True)
class SimDurations:
    """Seconds an order spends in each non-terminal state."""

    placed: int
    accepted: int
    preparing: int
    out_for_delivery: int

    def as_list(self) -> list[int]:
        return [self.placed, self.accepted, self.preparing, self.out_for_delivery]


def scheduled_transitions(placed_at: datetime, durations: SimDurations) -> list[tuple[OrderStatus, datetime]]:
    """Return [(state, entered_at)] for every forward state after PLACED."""
    out: list[tuple[OrderStatus, datetime]] = []
    t = placed_at
    for next_state, secs in zip(FORWARD_SEQUENCE[1:], durations.as_list(), strict=True):
        t = t + timedelta(seconds=secs)
        out.append((next_state, t))
    return out


def pending_transitions(
    current: OrderStatus,
    placed_at: datetime,
    now: datetime,
    durations: SimDurations,
) -> list[tuple[OrderStatus, datetime]]:
    """Transitions that should have happened by `now` but are not yet recorded.

    Cancelled/delivered orders never progress.
    """
    if current in TERMINAL:
        return []
    current_idx = FORWARD_SEQUENCE.index(current)
    result = []
    for state, at in scheduled_transitions(placed_at, durations):
        if FORWARD_SEQUENCE.index(state) <= current_idx:
            continue
        if at <= now:
            result.append((state, at))
        else:
            break
    return result


def estimated_delivery_at(placed_at: datetime, durations: SimDurations) -> datetime:
    return scheduled_transitions(placed_at, durations)[-1][1]
