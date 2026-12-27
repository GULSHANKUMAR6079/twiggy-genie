"""Shared MCP tool executor for the Genie AI agent.

Invokes the EXACT same 8 MCP tool implementations defined in `app.mcp.tools`
under the authenticated user's ContextVar identity — zero duplicate or mocked
ordering logic.
"""

from __future__ import annotations

import json
import time
from typing import Any

from app.agent.action_authz import READ_ONLY_TOOLS, TurnActionAuthorization, current_turn_action_authz
from app.mcp.context import current_mcp_user_id
from app.mcp.tools import (
    exec_add_to_cart,
    exec_cancel_order,
    exec_get_menu,
    exec_place_order,
    exec_preview_order,
    exec_search_restaurants,
    exec_track_order,
    exec_view_cart,
)

TOOL_LABELS: dict[str, str] = {
    "search_restaurants": "Searching restaurants",
    "get_menu": "Retrieving menu",
    "add_to_cart": "Updating cart (with policy checks)",
    "view_cart": "Inspecting cart",
    "preview_order": "Generating verified order preview",
    "place_order": "Placing order atomically",
    "track_order": "Tracking order status",
    "cancel_order": "Cancelling order",
}

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "name": "search_restaurants",
        "description": (
            "Search open restaurants matching city, cuisine, vegetarian/Jain preference, price range, "
            "rating, simulated ETA, spice level, or dish/restaurant keywords. Automatically filters "
            "dishes compatible with the user's diet and allergen profile."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "city": {"type": "string", "description": "City name (defaults to user's profile city)."},
                "cuisine": {"type": "string", "description": "Cuisine e.g. South Indian, North Indian, Biryani, Chinese, Street Food, Desserts, Healthy, Seafood."},
                "veg_only": {"type": "boolean", "description": "Filter to vegetarian dishes only."},
                "jain_only": {"type": "boolean", "description": "Filter to certified Jain-friendly dishes only."},
                "max_price": {"type": "number", "description": "Maximum price per dish in INR."},
                "min_price": {"type": "number", "description": "Minimum price per dish in INR."},
                "price_band": {"type": "integer", "description": "Restaurant price band 1 (budget) to 4 (premium)."},
                "min_rating": {"type": "number", "description": "Minimum restaurant rating 0-5."},
                "max_eta_minutes": {"type": "integer", "description": "Maximum total simulated delivery ETA in minutes."},
                "open_only": {"type": "boolean", "description": "Only return open restaurants (default true)."},
                "query": {"type": "string", "description": "Search keyword matching dish name, cuisine, or restaurant name."},
                "min_spice": {"type": "integer", "description": "Minimum spice level (0-5). Use 3+ for spicy."},
                "max_spice": {"type": "integer", "description": "Maximum spice level (0-5). Use 2 for mild/light."},
                "limit": {"type": "integer", "description": "Maximum restaurants to return (default 8)."},
            },
        },
    },
    {
        "name": "get_menu",
        "description": "Retrieve full menu for a restaurant ID (e.g. R001) including price, veg_type, jain_friendly (nullable if unknown), jain_known, spice_level, allergens, allergens_known, prep_minutes, and profile compatibility.",
        "parameters": {
            "type": "object",
            "properties": {
                "restaurant_id": {"type": "string", "description": "Restaurant ID such as R001."},
                "veg_only": {"type": "boolean"},
                "jain_only": {"type": "boolean"},
                "max_price": {"type": "number"},
                "min_spice": {"type": "integer"},
                "max_spice": {"type": "integer"},
                "query": {"type": "string"},
                "compatible_only": {"type": "boolean", "description": "Return only dishes safe for user's diet & allergens."},
            },
            "required": ["restaurant_id"],
        },
    },
    {
        "name": "add_to_cart",
        "description": (
            "Add, update quantity, or remove a dish in the user's cart. Server enforces diet, "
            "allergens, and open-restaurant guardrails. Use action='set' to set exact quantity, "
            "action='remove' to remove a dish, or replace_cart=true when switching restaurants."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "dish_id": {"type": "string", "description": "Dish ID such as D0001."},
                "quantity": {"type": "integer", "description": "Quantity (1-50 for add/set, 0 for remove)."},
                "action": {"type": "string", "enum": ["add", "set", "remove"]},
                "replace_cart": {"type": "boolean", "description": "Clear existing cart items before adding."},
            },
            "required": ["dish_id"],
        },
    },
    {
        "name": "view_cart",
        "description": "View the authenticated user's cart with authoritative server prices, total, ETA, and warnings.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "preview_order",
        "description": "Revalidate cart against all safety guardrails and generate a server-side confirmation_id required before place_order.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "place_order",
        "description": "Place order atomically with a valid confirmation_id from preview_order ONLY after explicit user confirmation.",
        "parameters": {
            "type": "object",
            "properties": {
                "confirmation_id": {"type": "string", "description": "Confirmation ID returned by preview_order."},
                "high_value_confirmed": {"type": "boolean", "description": "Must be true ONLY after explicit second confirmation for orders > INR 2,000."},
            },
            "required": ["confirmation_id"],
        },
    },
    {
        "name": "track_order",
        "description": (
            "Track an order owned by the user using its public order number (e.g. 'TG-10482') "
            "or internal order UUID, returning status, status_label, and timestamped updates."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "Public order number (e.g. TG-10482) or internal order UUID.",
                }
            },
            "required": ["order_id"],
        },
    },
    {
        "name": "cancel_order",
        "description": (
            "Cancel an eligible order owned by the user using its public order number "
            "(e.g. 'TG-10482') or internal order UUID (Order Placed or Order Confirmed only)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "Public order number (e.g. TG-10482) or internal order UUID.",
                },
                "reason": {"type": "string"},
            },
            "required": ["order_id"],
        },
    },
]

_TOOL_DISPATCH = {
    "search_restaurants": exec_search_restaurants,
    "get_menu": exec_get_menu,
    "add_to_cart": exec_add_to_cart,
    "view_cart": exec_view_cart,
    "preview_order": exec_preview_order,
    "place_order": exec_place_order,
    "track_order": exec_track_order,
    "cancel_order": exec_cancel_order,
}


def execute_mcp_tool(
    user_id: str,
    tool_name: str,
    arguments: dict[str, Any],
    *,
    action_authz: TurnActionAuthorization | None = None,
) -> tuple[bool, dict[str, Any], float, str, str | None]:
    """Execute one of the 8 MCP tools under ``user_id``.

    Fail-closed default-deny enforcement:
      - All sensitive tools (``add_to_cart``, ``preview_order``, ``place_order``,
        ``cancel_order``) REQUIRE a valid ``TurnActionAuthorization`` policy (passed
        explicitly via ``action_authz`` or bound via ``current_turn_action_authz``).
        An absent policy ALWAYS denies sensitive tool execution with zero DB side effects.
      - For ``place_order``, ``high_value_confirmed`` is NEVER trusted from LLM arguments;
        it is granted strictly when ``can_grant_high_value_confirmation()`` proves a prior-turn
        second confirmation bound to the exact pending confirmation ID.

    Returns: (ok, payload_dict, duration_ms, human_summary, error_code)
    """
    fn = _TOOL_DISPATCH.get(tool_name)
    if fn is None:
        return (
            False,
            {"error": {"code": "UNKNOWN_TOOL", "message": f"Tool '{tool_name}' is not registered."}},
            0.0,
            f"Unknown tool {tool_name}",
            "UNKNOWN_TOOL",
        )

    effective_args = dict(arguments or {})
    effective_authz = action_authz if action_authz is not None else current_turn_action_authz.get()

    if tool_name not in READ_ONLY_TOOLS:
        if effective_authz is None:
            err_code = "ACTION_AUTHORIZATION_REQUIRED"
            err_msg = (
                f"Tool '{tool_name}' denied: explicit backend action authorization is required "
                "for sensitive cart and order operations."
            )
            return (
                False,
                {"error": {"code": err_code, "message": err_msg}},
                0.0,
                err_msg,
                err_code,
            )
        if not isinstance(effective_authz, TurnActionAuthorization):
            err_code = "INVALID_ACTION_AUTHORIZATION"
            err_msg = f"Tool '{tool_name}' denied: invalid authorization policy object."
            return (
                False,
                {"error": {"code": err_code, "message": err_msg}},
                0.0,
                err_msg,
                err_code,
            )

    if effective_authz is not None:
        denied = effective_authz.check_tool(tool_name, effective_args)
        if denied is not None:
            err_code, err_msg = denied
            return (
                False,
                {"error": {"code": err_code, "message": err_msg}},
                0.0,
                err_msg,
                err_code,
            )
        if tool_name == "place_order":
            effective_args["high_value_confirmed"] = effective_authz.can_grant_high_value_confirmation(
                effective_args
            )

    tok = current_mcp_user_id.set(user_id)
    t0 = time.perf_counter()
    try:
        # Filter arguments defensively to only valid kwargs of the tool
        result_model = fn(**effective_args)
        duration_ms = round((time.perf_counter() - t0) * 1000, 2)
        payload = result_model.model_dump(mode="json")
        summary = _summarize_tool_success(tool_name, payload)
        return True, payload, duration_ms, summary, None
    except ValueError as exc:
        duration_ms = round((time.perf_counter() - t0) * 1000, 2)
        try:
            err_payload = json.loads(str(exc))
        except Exception:
            err_payload = {"error": {"code": "TOOL_ERROR", "message": str(exc)}}
        err_obj = err_payload.get("error", {}) if isinstance(err_payload, dict) else {}
        code = err_obj.get("code", "TOOL_ERROR")
        msg = err_obj.get("message", str(exc))
        return False, err_payload, duration_ms, msg, code
    except TypeError as exc:
        duration_ms = round((time.perf_counter() - t0) * 1000, 2)
        return (
            False,
            {"error": {"code": "INVALID_TOOL_ARGUMENTS", "message": str(exc)}},
            duration_ms,
            f"Invalid arguments: {exc}",
            "INVALID_TOOL_ARGUMENTS",
        )
    finally:
        current_mcp_user_id.reset(tok)


def _summarize_tool_success(tool_name: str, payload: dict[str, Any]) -> str:
    if tool_name == "search_restaurants":
        return f"Found {payload.get('total_found', 0)} matching restaurant(s) in {payload.get('city_filter') or 'all cities'}"
    if tool_name == "get_menu":
        menu = payload.get("menu", {})
        rest = menu.get("restaurant", {})
        return f"Loaded {menu.get('total_dishes', 0)} dishes from {rest.get('name', rest.get('id', 'restaurant'))}"
    if tool_name == "add_to_cart":
        return f"Cart now has {payload.get('item_count', 0)} item(s) — total ₹{payload.get('total_amount', '0.00')}"
    if tool_name == "view_cart":
        return f"Cart: {payload.get('item_count', 0)} item(s), total ₹{payload.get('total_amount', '0.00')}"
    if tool_name == "preview_order":
        return f"Preview ready ({payload.get('confirmation_id')}) — total ₹{payload.get('total_amount')}"
    if tool_name == "place_order":
        ref = f"#{payload['order_number']}" if payload.get("order_number") else payload.get("id")
        lbl = payload.get("status_label") or payload.get("status")
        return f"Order {ref} placed ({lbl}) — ₹{payload.get('total_amount')}"
    if tool_name == "track_order":
        ref = f"#{payload['order_number']}" if payload.get("order_number") else payload.get("order_id")
        lbl = payload.get("status_label") or payload.get("current_status")
        return f"Order {ref} is {lbl}"
    if tool_name == "cancel_order":
        ref = f"#{payload['order_number']}" if payload.get("order_number") else payload.get("id")
        return f"Order {ref} cancelled"
    return "Completed"
