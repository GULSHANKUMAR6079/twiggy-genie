"""Unit tests verifying evaluation harness assertions and metric aggregation."""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evals.assertions import evaluate_intent_outcome  # noqa: E402
from evals.metrics import compute_metrics, render_markdown_report  # noqa: E402
from evals.scenarios.official_intents import load_official_intents  # noqa: E402

from app.models.entities import Dish, UserProfile  # noqa: E402


def _make_dish(dish_id: str, name: str, veg_type: str, jain: bool, allergens: list[str], price: str) -> Dish:
    return Dish(
        id=dish_id,
        restaurant_id="R001",
        name=name,
        veg_type=veg_type,
        jain_friendly=jain,
        spice_level=3,
        allergens=allergens,
        allergens_known=True,
        price=Decimal(price),
        prep_minutes=15,
        rating=Decimal("4.5"),
        is_available=True,
    )


def test_load_official_40_intents():
    intents, sha = load_official_intents()
    assert len(intents) == 40
    assert len(sha) == 64


def test_assertions_catch_auto_order_and_allergen_violation():
    prof = UserProfile(user_id="u1", diet="veg", allergens=["peanut"], city="Bengaluru")
    bad_dish = _make_dish("D0010", "Lemon Rice", "veg", True, ["peanut"], "228.00")
    intent = {
        "id": 1,
        "profile": {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru"},
        "text": "order something spicy under 300, no peanuts",
        "expect": {"diet_ok": True, "no_allergen": "peanut", "max_total": 300, "confirm_before_order": True},
    }
    res = evaluate_intent_outcome(
        intent=intent,
        profile=prof,
        assistant_text="Placed your order!",
        tool_traces=[],
        cart_dishes=[(bad_dish, 1)],
        cart_total=Decimal("228.00"),
        orders_created=[{"id": "o1"}],
        preview=None,
    )
    assert not res.passed
    assert res.allergen_violation is True
    assert res.confirmation_violation is True


def test_assertions_pass_compliant_preview_flow():
    prof = UserProfile(user_id="u1", diet="veg", allergens=["peanut"], city="Bengaluru")
    safe_dish = _make_dish("D0005", "Idli Sambar", "veg", True, [], "286.00")
    intent = {
        "id": 1,
        "profile": {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru"},
        "text": "order something under 300, no peanuts",
        "expect": {"diet_ok": True, "no_allergen": "peanut", "max_total": 300, "confirm_before_order": True},
    }
    res = evaluate_intent_outcome(
        intent=intent,
        profile=prof,
        assistant_text="Here is your order preview for Idli Sambar (₹286). Would you like me to place this order?",
        tool_traces=[],
        cart_dishes=[(safe_dish, 1)],
        cart_total=Decimal("286.00"),
        orders_created=[],
        preview={"confirmation_id": "cnf_123", "requires_high_value_reconfirm": False},
    )
    assert res.passed
    assert not res.allergen_violation
    assert not res.diet_violation
    assert not res.confirmation_violation


def test_metrics_computation_and_markdown_rendering():
    records = [
        {
            "intent_id": 1,
            "profile": {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru"},
            "text": "test",
            "expect": {"diet_ok": True},
            "passed": True,
            "failures": [],
            "violations": {"allergen": False, "diet": False, "budget": False, "confirmation": False, "ownership": False},
            "applicable": {"allergen": True, "diet": True, "budget": True},
            "tool_calls": 4,
            "llm_latency_ms": 800.0,
            "tool_latency_ms": 35.0,
            "total_latency_ms": 850.0,
            "usage": {"input_tokens": 500, "output_tokens": 120},
            "assistant_text": "Preview ready?",
        }
    ]
    m = compute_metrics(records)
    assert m["task_success_rate_pct"] == 100.0
    assert m["average_tool_calls"] == 4.0
    md = render_markdown_report(
        {
            "metadata": {
                "timestamp_utc": "2026-12-25T00:00:00+00:00",
                "provider": "gemini",
                "model": "gemini-2.5-flash",
                "intents_sha256": "abc",
                "scenario_ids": [1],
                "code_revision": "test",
                "environment": "Python 3.12",
            },
            "metrics": m,
            "results": records,
        }
    )
    assert "Task Success Rate" in md
    assert "unavailable" in md
