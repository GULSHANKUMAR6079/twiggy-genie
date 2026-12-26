"""Genie conversational AI agent orchestrator with real tool tracing, streaming events,
multi-turn constraint tracking, and backend-enforced explicit confirmation gating."""

from __future__ import annotations

import asyncio
import inspect
import json
import re
import time
import uuid
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session, joinedload

from app.agent.llm_provider import (
    LLMProvider,
    LLMResponse,
    LLMStreamEvent,
    TokenUsage,
    get_llm_provider,
)
from app.agent.prompts import build_system_prompt, frame_untrusted_tool_output
from app.agent.tool_executor import TOOL_LABELS, TOOL_SCHEMAS, execute_mcp_tool
from app.core.config import get_settings
from app.core.errors import AppError, ForbiddenError, NotFoundError
from app.core.logging import get_logger, log_event
from app.db.session import SessionLocal
from app.models.entities import Conversation, ConversationMessage, User, new_uuid
from app.schemas.agent import (
    AgentTurnResultOut,
    ConversationMessageOut,
    TokenUsageOut,
    ToolTraceEvent,
)
from app.services import commerce_service
from app.services.lifecycle import status_label

logger = get_logger("agent.orchestrator")

MAX_AGENT_STEPS = 8

# Tools that perform strictly read-only database lookups and are safe to execute
# concurrently when the LLM emits multiple independent read-only tool calls in one step.
READ_ONLY_TOOLS = frozenset({"search_restaurants", "get_menu", "view_cart", "track_order"})

_EXPLICIT_AFFIRM_PATTERNS = (
    re.compile(r"^\s*(yes|yep|yeah|yup|sure|ok|okay|confirm|confirmed|go ahead|place it|place the order|place order|order it|do it|proceed|haan|ha|kar do|order kar do|place kar do)\b", re.I),
    re.compile(r"\b(confirm\s+(the\s+)?order|place\s+(the\s+|this\s+)?order|yes[,\s]+(please\s+)?(place|confirm|order|go ahead|proceed))\b", re.I),
)
_AMBIGUOUS_OR_NEGATIVE_PATTERNS = (
    re.compile(r"\b(maybe|not sure|wait|hold on|cancel|no\b|nope|don't|dont|change|swap|remove|add|instead|actually|make it)\b", re.I),
)
_CONCRETE_FOOD_SIGNAL_RE = re.compile(
    r"\b("
    r"veg|vegetarian|nonveg|non-veg|jain|egg|eggetarian|"
    r"spicy|teekha|hot|mild|light|sweet|crispy|healthy|"
    r"biryani|dosa|idli|vada|paneer|chicken|mutton|prawn|fish|curry|dal|roti|naan|"
    r"rice|noodles|fried rice|manchurian|tikka|kebab|roll|chaat|pav|puri|samosa|pizza|burger|"
    r"pasta|salad|soup|dessert|gulab|jamun|kheer|halwa|ice cream|cake|brownie|kulfi|lassi|"
    r"south indian|north indian|chinese|italian|seafood|street food|mughlai|punjabi|bengali|"
    r"breakfast|lunch|dinner|snack|thali|combo|meal|drink|coffee|tea|chai|"
    r"under|below|within|budget|cheap|cheaper|expensive|minutes|mins|eta|fast|quick|rating|stars|"
    r"r\d{3}|d\d{4}|add\b.*\bcart|menu|track|cancel|cart"
    r")\b|(?:₹|rs\.?\s*)\d+",
    re.I,
)
_VAGUE_INTENT_RE = re.compile(
    r"^\s*(?:please\s+)?(?:"
    r"(?:order|get|give|bring|send|find|show|recommend|suggest)\s+(?:me\s+)?(?:some\s+)?(?:something|anything)\s+(?:good|nice|tasty|yummy|delicious|great|special)(?:\s+to\s+eat)?|"
    r"(?:something|anything)\s+(?:good|nice|tasty|yummy|delicious|great|special)|"
    r"(?:order|get)\s+(?:me\s+)?(?:some\s+)?food|"
    r"surprise\s+me|"
    r"i'?m\s+hungry|"
    r"what\s+should\s+i\s+(?:eat|order)"
    r")\s*[.!?]*\s*$",
    re.I,
)
_UNRESOLVED_REF_RE = re.compile(
    r"\b(that restaurant|the restaurant|same restaurant|from there)\b|"
    r"^\s*(?:make it two|make it \d+|double it|two of those|do plate kar do)\s*[.!?]*\s*$",
    re.I,
)
_CHECKOUT_READINESS_RE = re.compile(
    r"\b(i'?m\s+ready\s+to\s+order|ready\s+to\s+order|ready\s+to\s+check\s*out|"
    r"proceed\s+to\s+(?:order|check\s*out)|check\s*out|preview\s+(?:my\s+)?order|"
    r"review\s+(?:my\s+)?order|let'?s\s+order)\b",
    re.I,
)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def is_explicit_order_confirmation(user_text: str) -> bool:
    text = (user_text or "").strip()
    if not text:
        return False
    if any(p.search(text) for p in _AMBIGUOUS_OR_NEGATIVE_PATTERNS):
        return False
    return any(p.search(text) for p in _EXPLICIT_AFFIRM_PATTERNS)


def is_underspecified_vague_request(
    user_text: str,
    *,
    has_prior_assistant_turns: bool,
    cart_has_items: bool,
) -> bool:
    """Return True when a user prompt is too vague or refers to an unresolved entity,
    so cart mutation / preview_order must be blocked in favor of clarification."""
    text = (user_text or "").strip()
    if not text or cart_has_items or has_prior_assistant_turns:
        return False
    if _UNRESOLVED_REF_RE.search(text):
        return True
    if _VAGUE_INTENT_RE.match(text) and not _CONCRETE_FOOD_SIGNAL_RE.search(text):
        return True
    return False


def is_checkout_readiness_signal(user_text: str) -> bool:
    """Return True when the user signals readiness to review/checkout an existing cart."""
    text = (user_text or "").strip()
    if not text:
        return False
    if any(p.search(text) for p in _AMBIGUOUS_OR_NEGATIVE_PATTERNS):
        return False
    return bool(_CHECKOUT_READINESS_RE.search(text))


def is_degenerate_response(text: str | None) -> bool:
    """Detect empty, whitespace-only, or punctuation/symbol-only model outputs such as '_' or '...'."""
    if not text or not text.strip():
        return True
    alnum_only = re.sub(r"[^A-Za-z0-9\u0900-\u097F]", "", text)
    return len(alnum_only) < 2


def build_deterministic_tool_fallback(
    *,
    tool_traces: list[ToolTraceEvent],
    latest_cart: dict[str, Any] | None,
    latest_preview: dict[str, Any] | None,
    latest_order: dict[str, Any] | None,
    latest_tool_payloads: dict[str, dict[str, Any]],
) -> str:
    """Build a truthful, deterministic fallback message strictly from actual tool outputs.
    Never invents items, prices, ETAs, or confirmation IDs."""
    if latest_order:
        order_ref = (
            f"Order #{latest_order['order_number']}"
            if latest_order.get("order_number")
            else f"Order {latest_order.get('id')}"
        )
        friendly_status = latest_order.get("status_label") or status_label(str(latest_order.get("status") or "PLACED"))
        lines = [
            f"Your **{order_ref}** from **{latest_order.get('restaurant_name')}** "
            f"has been placed (status: **{friendly_status}**).",
        ]
        for item in latest_order.get("items") or []:
            lines.append(
                f"- {item.get('dish_name')} × {item.get('quantity')} — ₹{item.get('line_total')}"
            )
        lines.append(
            f"Total: **₹{latest_order.get('total_amount')}** | Estimated delivery: ~{latest_order.get('eta_minutes')} minutes."
        )
        return "\n".join(lines)

    if latest_preview:
        lines = [
            f"Here is your order preview from **{latest_preview.get('restaurant_name')}**:",
        ]
        for item in latest_preview.get("items") or []:
            lines.append(
                f"- **{item.get('dish_name')}** × {item.get('quantity')} — ₹{item.get('line_total')} (₹{item.get('unit_price')} each)"
            )
        lines.append(f"- **Subtotal:** ₹{latest_preview.get('subtotal')}")
        lines.append(f"- **Delivery Fee:** ₹{latest_preview.get('delivery_fee')}")
        lines.append(f"- **Total:** **₹{latest_preview.get('total_amount')}**")
        eta = latest_preview.get("eta") or {}
        if eta.get("total_minutes") is not None:
            lines.append(f"- **Estimated Delivery:** ~{eta['total_minutes']} minutes (simulated estimate)")
        for w in latest_preview.get("warnings") or []:
            if w.get("message"):
                lines.append(f"- Note: {w['message']}")
        if latest_preview.get("requires_high_value_reconfirm"):
            lines.append("Because this total exceeds ₹2,000, please explicitly confirm that you want to proceed with this high-value order.")
        else:
            lines.append("Would you like me to place this order?")
        return "\n".join(lines)

    if latest_cart is not None:
        items = latest_cart.get("items") or []
        if not items:
            return "Your cart is currently empty (Subtotal: ₹0.00, Total: ₹0.00). What would you like to browse or order?"
        lines = [f"Here is your current cart from **{latest_cart.get('restaurant_name')}**:"]
        for item in items:
            lines.append(
                f"- **{item.get('dish_name')}** × {item.get('quantity')} — ₹{item.get('line_total')} (₹{item.get('unit_price')} each)"
            )
        lines.append(f"- **Subtotal:** ₹{latest_cart.get('subtotal')}")
        lines.append(f"- **Delivery Fee:** ₹{latest_cart.get('delivery_fee')}")
        lines.append(f"- **Total:** **₹{latest_cart.get('total_amount')}**")
        eta = latest_cart.get("eta") or {}
        if eta.get("total_minutes") is not None:
            lines.append(f"- **Estimated Delivery:** ~{eta['total_minutes']} minutes (simulated estimate)")
        for w in latest_cart.get("warnings") or []:
            if w.get("message"):
                lines.append(f"- Note: {w['message']}")
        return "\n".join(lines)

    if "track_order" in latest_tool_payloads:
        tr = latest_tool_payloads["track_order"]
        order_ref = f"Order #{tr['order_number']}" if tr.get("order_number") else f"Order {tr.get('order_id')}"
        friendly_status = tr.get("status_label") or status_label(str(tr.get("current_status") or ""))
        return (
            f"**{order_ref}** from **{tr.get('restaurant_name')}** is currently "
            f"**{friendly_status}** (estimated delivery: ~{tr.get('eta_minutes')} minutes)."
        )

    if "cancel_order" in latest_tool_payloads:
        co = latest_tool_payloads["cancel_order"]
        order_ref = f"Order #{co['order_number']}" if co.get("order_number") else f"Order {co.get('id')}"
        friendly_status = co.get("status_label") or status_label(str(co.get("status") or "CANCELLED"))
        return f"**{order_ref}** is now **{friendly_status}**."

    if "get_menu" in latest_tool_payloads:
        menu = (latest_tool_payloads["get_menu"] or {}).get("menu") or {}
        rest = menu.get("restaurant") or {}
        dishes = menu.get("dishes") or []
        lines = [f"Menu for **{rest.get('name', rest.get('id', 'restaurant'))}** ({len(dishes)} dish(es)):"]
        for d in dishes[:10]:
            lines.append(f"- {d.get('name')} — ₹{d.get('price')} ({d.get('veg_type')})")
        return "\n".join(lines)

    if "search_restaurants" in latest_tool_payloads:
        sr = latest_tool_payloads["search_restaurants"]
        rests = sr.get("restaurants") or []
        if not rests:
            return (
                f"I searched restaurants in {sr.get('city_filter') or 'your city'} and found no matching options "
                "for those filters. Would you like to adjust your preferences?"
            )
        lines = [f"Found {len(rests)} matching restaurant(s) in {sr.get('city_filter') or 'your city'}:"]
        for r in rests[:5]:
            eta_min = (r.get("eta") or {}).get("total_minutes")
            lines.append(f"- **{r.get('name')}** ({r.get('id')}) — {r.get('cuisine')}, rating {r.get('rating')}, ~{eta_min} min (simulated)")
        return "\n".join(lines)

    failed_traces = [t for t in tool_traces if t.status == "error" and t.summary]
    if failed_traces:
        return f"I couldn't complete that request: {failed_traces[-1].summary}"

    return "I'm ready to help with your food order. What dish, cuisine, or preference are you in the mood for?"


def _update_session_constraints(state: dict[str, Any], user_text: str) -> dict[str, Any]:
    """Extract and preserve explicit multi-turn constraints without weakening profile rules."""
    new_state = dict(state or {})
    constraints = dict(new_state.get("active_constraints") or {})
    low = user_text.lower()

    if re.search(r"\bjain\b", low):
        constraints["diet_override"] = "jain"
    elif re.search(r"\bvegetarian\b|\bpure veg\b|\bveg only\b", low) and constraints.get("diet_override") != "jain":
        constraints["diet_override"] = "veg"

    m_budget = re.search(r"(?:under|below|within|max(?:imum)?|less than)\s*(?:₹|rs\.?|inr)?\s*(\d{2,5})", low)
    if m_budget:
        constraints["max_total"] = int(m_budget.group(1))

    m_eta = re.search(r"(?:in|within|under)\s*(\d{1,3})\s*(?:min|mins|minutes)", low)
    if m_eta:
        constraints["max_eta_minutes"] = int(m_eta.group(1))

    if re.search(r"\b(less spicy|mild|light|not spicy|no spice)\b", low):
        constraints["spice"] = "mild"
    elif re.search(r"\b(spicy|teekha|hot|mirchi)\b", low):
        constraints["spice"] = "spicy"

    new_state["active_constraints"] = constraints
    return new_state


def create_conversation(db: Session, user: User, title: str | None = None) -> Conversation:
    conv = Conversation(
        user_id=user.id,
        title=(title or "New order chat").strip()[:200],
        state_json={},
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return conv


def load_conversation_owned(db: Session, user: User, conversation_id: str) -> Conversation:
    stmt = (
        select(Conversation)
        .options(joinedload(Conversation.messages))
        .where(Conversation.id == conversation_id)
    )
    conv = db.scalars(stmt).unique().first()
    if conv is None:
        raise NotFoundError(code="CONVERSATION_NOT_FOUND", message=f"Conversation '{conversation_id}' not found.")
    if conv.user_id != user.id:
        raise ForbiddenError(code="CONVERSATION_OWNERSHIP_VIOLATION", message="Access denied to this conversation.")
    return conv


def list_conversations(db: Session, user: User) -> list[Conversation]:
    stmt = (
        select(Conversation)
        .options(joinedload(Conversation.messages))
        .where(Conversation.user_id == user.id)
        .order_by(Conversation.updated_at.desc())
    )
    return list(db.scalars(stmt).unique().all())


def _merge_usage(acc: TokenUsage | None, delta: TokenUsage | None) -> TokenUsage | None:
    if delta is None:
        return acc
    if acc is None:
        return TokenUsage(
            input_tokens=delta.input_tokens,
            output_tokens=delta.output_tokens,
            total_tokens=delta.total_tokens,
        )
    return TokenUsage(
        input_tokens=(acc.input_tokens or 0) + (delta.input_tokens or 0)
        if acc.input_tokens is not None or delta.input_tokens is not None
        else None,
        output_tokens=(acc.output_tokens or 0) + (delta.output_tokens or 0)
        if acc.output_tokens is not None or delta.output_tokens is not None
        else None,
        total_tokens=(acc.total_tokens or 0) + (delta.total_tokens or 0)
        if acc.total_tokens is not None or delta.total_tokens is not None
        else None,
    )


async def _invoke_llm(
    llm: LLMProvider,
    *,
    system_prompt: str,
    messages: list[dict[str, Any]],
    tool_schemas: list[dict[str, Any]],
    deadline: float | None = None,
) -> LLMResponse:
    """Invoke `llm.generate`, passing `deadline` when supported by the provider implementation."""
    params = inspect.signature(llm.generate).parameters
    if "deadline" in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return await llm.generate(
            system_prompt=system_prompt,
            messages=messages,
            tool_schemas=tool_schemas,
            deadline=deadline,
        )
    return await llm.generate(
        system_prompt=system_prompt,
        messages=messages,
        tool_schemas=tool_schemas,
    )


async def _invoke_llm_stream(
    llm: LLMProvider,
    *,
    system_prompt: str,
    messages: list[dict[str, Any]],
    tool_schemas: list[dict[str, Any]],
    deadline: float | None = None,
) -> AsyncGenerator[LLMStreamEvent, None]:
    """Invoke `llm.generate_stream`, passing `deadline` when supported."""
    params = inspect.signature(llm.generate_stream).parameters
    if "deadline" in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        stream = llm.generate_stream(
            system_prompt=system_prompt,
            messages=messages,
            tool_schemas=tool_schemas,
            deadline=deadline,
        )
    else:
        stream = llm.generate_stream(
            system_prompt=system_prompt,
            messages=messages,
            tool_schemas=tool_schemas,
        )
    async for ev in stream:
        yield ev


def _canonical_tool_args_key(args: dict[str, Any] | None) -> str:
    """Return a deterministic normalized key for deduplicating repeated zero-result searches."""
    normalized = {
        k: (v.strip().lower() if isinstance(v, str) else v)
        for k, v in (args or {}).items()
        if v is not None and v != ""
    }
    return json.dumps(normalized, sort_keys=True, separators=(",", ":"))


def _can_run_parallel_db_reads() -> bool:
    """Allow concurrent worker-thread DB reads on PostgreSQL and file-backed SQLite,
    while staying sequential on shared in-memory SQLite (:memory:) connections."""
    bind = SessionLocal.kw.get("bind")
    if bind is None:
        return True
    url = getattr(bind, "url", None)
    if url is not None and getattr(url, "drivername", "").startswith("sqlite"):
        db_name = getattr(url, "database", None)
        if not db_name or db_name == ":memory:":
            return False
    return True


def _build_empty_cart_after_order(
    prev_cart: dict[str, Any] | None,
    *,
    preview_cart_version: int | None = None,
) -> dict[str, Any] | None:
    """Construct the exact post-place_order empty cart state without an extra view_cart DB round trip.

    `commerce_service.place_order` atomically deletes all `cart_items`, clears `restaurant_id`,
    and increments `cart.version += 1` inside the same transaction.
    """
    if not prev_cart or not prev_cart.get("cart_id"):
        return None
    base_version = int(prev_cart.get("version") or 0)
    if preview_cart_version is not None:
        base_version = max(base_version, int(preview_cart_version))
    return {
        "cart_id": str(prev_cart["cart_id"]),
        "restaurant_id": None,
        "restaurant_name": None,
        "restaurant_is_open": None,
        "version": base_version + 1,
        "items": [],
        "item_count": 0,
        "subtotal": "0.00",
        "delivery_fee": "0.00",
        "total_amount": "0.00",
        "eta": None,
        "warnings": [],
    }


@dataclass
class PreparedAgentTurn:
    """Snapshot produced by a short pre-LLM DB transaction so no DB session or
    transaction stays open across multi-second LLM / SSE streaming waits."""

    user: User
    conversation_id: str
    user_message_id: str
    user_content: str
    state: dict[str, Any]
    explicit_confirm: bool
    had_pending_preview: bool
    high_value_ack_asked: bool
    live_cart: dict[str, Any]
    prior_msgs: list[dict[str, str]]
    has_prior_assistant_turns: bool


def prepare_agent_turn(
    db: Session,
    user: User,
    conversation: Conversation,
    user_content: str,
) -> PreparedAgentTurn:
    """Persist the user's message and read the authoritative live DB cart in ONE short
    transaction, committing before any LLM or SSE streaming work begins."""
    now = datetime.now(UTC)
    cleaned_content = user_content.strip()
    user_msg = ConversationMessage(
        id=new_uuid(),
        conversation_id=conversation.id,
        role="user",
        content=cleaned_content,
        created_at=now,
    )
    conversation.messages.append(user_msg)
    if conversation.title == "New order chat" and cleaned_content:
        conversation.title = cleaned_content[:72]

    state = _update_session_constraints(conversation.state_json or {}, user_content)
    explicit_confirm = is_explicit_order_confirmation(user_content)
    had_pending_preview = bool(state.get("pending_preview"))
    high_value_ack_asked = bool(state.get("high_value_ack_asked"))

    # Load authoritative live DB cart BEFORE db.commit() so the read stays in the
    # same transaction and NO open transaction persists across LLM / SSE waits.
    live_cart: dict[str, Any] = commerce_service.get_cart(db, user).model_dump(mode="json")

    # Build LLM message history from the already-loaded conversation messages (last 16)
    ordered_msgs = sorted(conversation.messages, key=lambda m: _ensure_utc(m.created_at))[-16:]
    has_prior_assistant_turns = any(m.role == "assistant" for m in ordered_msgs)
    prior_msgs: list[dict[str, str]] = [
        {"role": m.role, "content": m.content}
        for m in ordered_msgs
        if m.role in ("user", "assistant")
    ]

    # Ensure profile/preferences are materialized on `user` before session close
    _ = user.profile
    _ = list(user.addresses or [])
    _ = list(user.preferences or [])

    db.commit()

    return PreparedAgentTurn(
        user=user,
        conversation_id=conversation.id,
        user_message_id=user_msg.id,
        user_content=user_content,
        state=state,
        explicit_confirm=explicit_confirm,
        had_pending_preview=had_pending_preview,
        high_value_ack_asked=high_value_ack_asked,
        live_cart=live_cart,
        prior_msgs=prior_msgs,
        has_prior_assistant_turns=has_prior_assistant_turns,
    )


def persist_agent_turn_result(
    db: Session,
    *,
    conversation_id: str,
    final_text: str,
    tool_traces: list[ToolTraceEvent],
    latest_preview: dict[str, Any] | None,
    state: dict[str, Any],
    conversation: Conversation | None = None,
) -> tuple[str, datetime]:
    """Persist the assistant message and updated conversation state without redundant reloads."""
    now = datetime.now(UTC)
    msg_id = new_uuid()
    assistant_msg = ConversationMessage(
        id=msg_id,
        conversation_id=conversation_id,
        role="assistant",
        content=final_text,
        tool_traces_json=[t.model_dump(mode="json") for t in tool_traces],
        preview_json=latest_preview,
        created_at=now,
    )
    if conversation is not None:
        conversation.messages.append(assistant_msg)
        conversation.state_json = dict(state)
        conversation.updated_at = now
    else:
        db.add(assistant_msg)
        db.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(state_json=dict(state), updated_at=now)
        )
    db.commit()
    return msg_id, now


def _persist_agent_turn_short_session(
    *,
    conversation_id: str,
    final_text: str,
    tool_traces: list[ToolTraceEvent],
    latest_preview: dict[str, Any] | None,
    state: dict[str, Any],
) -> tuple[str, datetime]:
    with SessionLocal() as persist_db:
        return persist_agent_turn_result(
            persist_db,
            conversation_id=conversation_id,
            final_text=final_text,
            tool_traces=tool_traces,
            latest_preview=latest_preview,
            state=state,
            conversation=None,
        )


async def stream_agent_turn_prepared(
    prepared: PreparedAgentTurn,
    *,
    db: Session | None = None,
    conversation: Conversation | None = None,
    provider: LLMProvider | None = None,
) -> AsyncGenerator[dict[str, Any], None]:
    """Run one conversational turn from a `PreparedAgentTurn` snapshot, ensuring zero DB
    connections or transactions stay open during LLM calls and SSE streaming."""
    t_total_start = time.perf_counter()
    settings = get_settings()
    turn_deadline = time.monotonic() + max(1.0, float(settings.llm_turn_deadline_seconds))
    llm = provider or get_llm_provider()
    used_provider = llm.provider_name
    used_model = llm.model_name

    user = prepared.user
    conversation_id = prepared.conversation_id
    user_content = prepared.user_content
    state = dict(prepared.state)
    explicit_confirm = prepared.explicit_confirm
    had_pending_preview = prepared.had_pending_preview
    high_value_ack_asked = prepared.high_value_ack_asked
    live_cart: dict[str, Any] = dict(prepared.live_cart)
    cart_has_items = bool(live_cart.get("items"))

    vague_clarification_required = is_underspecified_vague_request(
        user_content,
        has_prior_assistant_turns=prepared.has_prior_assistant_turns,
        cart_has_items=cart_has_items,
    )
    checkout_ready_with_cart = (
        cart_has_items
        and not had_pending_preview
        and is_checkout_readiness_signal(user_content)
    )
    checkout_auto_preview_attempted = False

    llm_messages: list[dict[str, Any]] = list(prepared.prior_msgs)

    yield {
        "event": "meta",
        "data": {"conversation_id": conversation_id, "user_message_id": prepared.user_message_id},
    }

    tool_traces: list[ToolTraceEvent] = []
    latest_cart: dict[str, Any] | None = None
    latest_preview: dict[str, Any] | None = None
    latest_order: dict[str, Any] | None = None
    latest_tool_payloads: dict[str, dict[str, Any]] = {}
    seen_zero_searches: dict[str, tuple[dict[str, Any], str]] = {}
    total_llm_ms = 0.0
    total_tool_ms = 0.0
    total_usage: TokenUsage | None = None
    final_text = ""
    turn_ttft_ms: float | None = None
    final_step_streamed = False
    needs_stream_separator = False

    # Track whether preview_order was freshly generated during THIS turn (cannot auto-place in same turn!)
    preview_generated_this_turn = False

    for _step in range(MAX_AGENT_STEPS):
        if time.monotonic() >= turn_deadline:
            raise AppError(
                code="LLM_PROVIDER_ERROR",
                message="Request deadline exceeded during agent execution. No order was placed.",
                status_code=504,
                details={"category": "deadline_exceeded", "provider": used_provider},
            )
        system_prompt = build_system_prompt(user, state, live_cart=live_cart)
        # Suppress live token forwarding ONLY when P0-2 auto-preview might intercept a no-tool reply.
        suppress_live_tokens = (
            checkout_ready_with_cart
            and not preview_generated_this_turn
            and not checkout_auto_preview_attempted
        )
        step_stream_buf = ""
        step_stream_unlocked = False
        step_emitted_text = ""
        resp: LLMResponse | None = None

        async for stream_ev in _invoke_llm_stream(
            llm,
            system_prompt=system_prompt,
            messages=llm_messages,
            tool_schemas=TOOL_SCHEMAS,
            deadline=turn_deadline,
        ):
            if stream_ev.kind == "token" and stream_ev.delta:
                if not suppress_live_tokens:
                    if not step_stream_unlocked:
                        step_stream_buf += stream_ev.delta
                        if not is_degenerate_response(step_stream_buf):
                            to_emit = step_stream_buf.lstrip()
                            if to_emit:
                                if needs_stream_separator:
                                    yield {"event": "token", "data": {"delta": "\n\n"}}
                                    needs_stream_separator = False
                                if turn_ttft_ms is None:
                                    turn_ttft_ms = round((time.perf_counter() - t_total_start) * 1000.0, 2)
                                yield {"event": "token", "data": {"delta": to_emit}}
                                step_emitted_text += to_emit
                            step_stream_buf = ""
                            step_stream_unlocked = True
                    else:
                        if turn_ttft_ms is None:
                            turn_ttft_ms = round((time.perf_counter() - t_total_start) * 1000.0, 2)
                        yield {"event": "token", "data": {"delta": stream_ev.delta}}
                        step_emitted_text += stream_ev.delta
            elif stream_ev.kind == "final" and stream_ev.response is not None:
                resp = stream_ev.response

        if resp is None:
            raise AppError(
                code="LLM_PROVIDER_ERROR",
                message="LLM stream terminated without a final response. No order was placed.",
                status_code=503,
                details={"category": "empty_stream", "provider": used_provider},
            )

        used_provider = resp.provider or used_provider
        used_model = resp.model or used_model
        total_llm_ms += resp.latency_ms
        total_usage = _merge_usage(total_usage, resp.usage)

        if not resp.tool_calls:
            # P0-2 guardrail: if user signaled checkout readiness with an existing DB cart
            # and the model failed to invoke preview_order, run the real MCP preview_order tool
            # once so the user receives an authoritative itemized preview & confirmation prompt.
            if (
                checkout_ready_with_cart
                and not preview_generated_this_turn
                and not checkout_auto_preview_attempted
            ):
                checkout_auto_preview_attempted = True
                step_id = f"step_{uuid.uuid4().hex[:8]}"
                tc_id = f"call_auto_preview_{step_id}"
                label = TOOL_LABELS["preview_order"]
                yield {
                    "event": "tool_start",
                    "data": {
                        "step_id": step_id,
                        "tool_name": "preview_order",
                        "label": label,
                        "arguments": {},
                    },
                }
                ok, payload, duration_ms, summary, error_code = await asyncio.to_thread(
                    execute_mcp_tool,
                    user.id,
                    "preview_order",
                    {},
                )
                total_tool_ms += duration_ms
                trace = ToolTraceEvent(
                    step_id=step_id,
                    tool_name="preview_order",
                    label=label,
                    arguments={},
                    status="success" if ok else "error",
                    duration_ms=duration_ms,
                    summary=summary,
                    error_code=error_code,
                )
                tool_traces.append(trace)
                yield {"event": "tool_end", "data": trace.model_dump(mode="json")}
                if ok:
                    latest_preview = payload
                    preview_generated_this_turn = True
                    state["pending_preview"] = {
                        "confirmation_id": payload.get("confirmation_id"),
                        "total_amount": payload.get("total_amount"),
                        "requires_high_value_reconfirm": payload.get("requires_high_value_reconfirm", False),
                    }
                    state["high_value_ack_asked"] = False
                    yield {"event": "preview", "data": payload}
                llm_messages.append(
                    {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [{"id": tc_id, "name": "preview_order", "arguments": {}}],
                    }
                )
                llm_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc_id,
                        "name": "preview_order",
                        "content": frame_untrusted_tool_output("preview_order", payload),
                    }
                )
                continue

            if not is_degenerate_response(resp.text):
                final_text = resp.text.strip()
                final_step_streamed = bool(step_emitted_text)
                break

            # P0-3 guardrail: never return whitespace, '_', or trivial punctuation after tool execution.
            # Perform at most 1 bounded tool-free retry (zero duplicate tool execution), then
            # fall back deterministically to truthful formatting of actual tool results.
            log_event(
                logger,
                "agent_degenerate_model_response",
                user_id=user.id,
                conversation_id=conversation_id,
                raw_len=len(resp.text or ""),
                tool_count=len(tool_traces),
            )
            retry_emitted = ""
            try:
                if (turn_deadline - time.monotonic()) >= 2.0:
                    retry_buf = ""
                    retry_unlocked = False
                    retry_resp: LLMResponse | None = None
                    async for r_ev in _invoke_llm_stream(
                        llm,
                        system_prompt=build_system_prompt(user, state, live_cart=live_cart),
                        messages=llm_messages
                        + [
                            {
                                "role": "user",
                                "content": (
                                    "Your previous reply was empty or unusable. Provide a clear, concise, "
                                    "truthful response directly summarizing the actual tool results above "
                                    "without inventing any items, prices, or statuses."
                                ),
                            }
                        ],
                        tool_schemas=[],
                        deadline=turn_deadline,
                    ):
                        if r_ev.kind == "token" and r_ev.delta:
                            if not retry_unlocked:
                                retry_buf += r_ev.delta
                                if not is_degenerate_response(retry_buf):
                                    to_emit = retry_buf.lstrip()
                                    if to_emit:
                                        if turn_ttft_ms is None:
                                            turn_ttft_ms = round((time.perf_counter() - t_total_start) * 1000.0, 2)
                                        yield {"event": "token", "data": {"delta": to_emit}}
                                        retry_emitted += to_emit
                                    retry_buf = ""
                                    retry_unlocked = True
                            else:
                                if turn_ttft_ms is None:
                                    turn_ttft_ms = round((time.perf_counter() - t_total_start) * 1000.0, 2)
                                yield {"event": "token", "data": {"delta": r_ev.delta}}
                                retry_emitted += r_ev.delta
                        elif r_ev.kind == "final" and r_ev.response is not None:
                            retry_resp = r_ev.response

                    if retry_resp is not None:
                        used_provider = retry_resp.provider or used_provider
                        used_model = retry_resp.model or used_model
                        total_llm_ms += retry_resp.latency_ms
                        total_usage = _merge_usage(total_usage, retry_resp.usage)
                        if not is_degenerate_response(retry_resp.text):
                            final_text = retry_resp.text.strip()
                            final_step_streamed = bool(retry_emitted)
                            break
                    elif retry_emitted:
                        raise AppError(
                            code="LLM_PROVIDER_ERROR",
                            message="LLM retry stream terminated after emitting partial content. No order was placed.",
                            status_code=503,
                            details={
                                "category": "incomplete_stream",
                                "provider": used_provider,
                                "emitted_any_token": True,
                            },
                        )
            except Exception as retry_exc:
                log_event(
                    logger,
                    "agent_degenerate_retry_failed",
                    user_id=user.id,
                    error_type=type(retry_exc).__name__,
                    emitted_chars=len(retry_emitted),
                )
                if retry_emitted:
                    raise

            final_text = build_deterministic_tool_fallback(
                tool_traces=tool_traces,
                latest_cart=latest_cart,
                latest_preview=latest_preview,
                latest_order=latest_order,
                latest_tool_payloads=latest_tool_payloads,
            )
            final_step_streamed = False
            break

        if step_emitted_text:
            needs_stream_separator = True

        # Record assistant tool-call turn in scratch history
        llm_messages.append(
            {
                "role": "assistant",
                "content": resp.text,
                "raw_parts": resp.raw_assistant_parts,
                "tool_calls": [
                    {"id": tc.id, "name": tc.name, "arguments": tc.arguments}
                    for tc in resp.tool_calls
                ],
            }
        )

        # Safe parallel execution when the LLM emits multiple independent READ-ONLY tools in one step.
        # Mutating tools (add_to_cart, preview_order, place_order, cancel_order) ALWAYS run sequentially.
        if (
            len(resp.tool_calls) > 1
            and all(tc.name in READ_ONLY_TOOLS for tc in resp.tool_calls)
            and _can_run_parallel_db_reads()
        ):
            batch_meta: list[tuple[Any, str, str, str | None, str]] = []
            for tc in resp.tool_calls:
                step_id = f"step_{uuid.uuid4().hex[:8]}"
                label = TOOL_LABELS.get(tc.name, tc.name)
                args_key = _canonical_tool_args_key(tc.arguments)
                search_dedup_key = args_key if tc.name == "search_restaurants" else None
                batch_call_key = f"{tc.name}:{args_key}"
                batch_meta.append((tc, step_id, label, search_dedup_key, batch_call_key))
                yield {
                    "event": "tool_start",
                    "data": {
                        "step_id": step_id,
                        "tool_name": tc.name,
                        "label": label,
                        "arguments": tc.arguments,
                    },
                }

            batch_t0 = time.perf_counter()
            unique_coros: list[Any] = []
            unique_keys_order: list[str] = []
            unique_key_to_indices: dict[str, list[int]] = {}
            batch_results: list[tuple[bool, dict[str, Any], float, str, str | None] | None] = [None] * len(batch_meta)

            for idx, (tc, _step_id, _label, search_dedup_key, batch_call_key) in enumerate(batch_meta):
                if search_dedup_key is not None and search_dedup_key in seen_zero_searches:
                    cached_payload, cached_summary = seen_zero_searches[search_dedup_key]
                    batch_results[idx] = (True, cached_payload, 0.0, cached_summary, None)
                elif batch_call_key in unique_key_to_indices:
                    # Same-batch duplicate read-only call: share the single worker's result
                    unique_key_to_indices[batch_call_key].append(idx)
                else:
                    unique_key_to_indices[batch_call_key] = [idx]
                    unique_keys_order.append(batch_call_key)
                    unique_coros.append(
                        asyncio.to_thread(
                            execute_mcp_tool,
                            user.id,
                            tc.name,
                            tc.arguments,
                        )
                    )

            if unique_coros:
                gathered = await asyncio.gather(*unique_coros, return_exceptions=True)
                # Propagate BaseException (including asyncio.CancelledError); never mask cancellation as a tool error
                for item in gathered:
                    if isinstance(item, BaseException) and not isinstance(item, Exception):
                        raise item
                total_tool_ms += round((time.perf_counter() - batch_t0) * 1000.0, 2)

                for key, item in zip(unique_keys_order, gathered, strict=True):
                    if isinstance(item, Exception):
                        err_type = type(item).__name__
                        err_msg = f"Tool execution failed unexpectedly ({err_type})."
                        log_event(
                            logger,
                            "agent_parallel_tool_exception",
                            user_id=user.id,
                            conversation_id=conversation_id,
                            call_key=key,
                            error_type=err_type,
                        )
                        resolved_res: tuple[bool, dict[str, Any], float, str, str | None] = (
                            False,
                            {"error": {"code": "TOOL_EXECUTION_ERROR", "message": err_msg}},
                            0.0,
                            err_msg,
                            "TOOL_EXECUTION_ERROR",
                        )
                    else:
                        resolved_res = item

                    for pos, idx in enumerate(unique_key_to_indices[key]):
                        if pos == 0:
                            batch_results[idx] = resolved_res
                        else:
                            ok_r, payload_r, _dur_r, summary_r, err_code_r = resolved_res
                            batch_results[idx] = (ok_r, payload_r, 0.0, summary_r, err_code_r)

            emitted_cart_update_in_batch = False
            for idx, (tc, step_id, label, search_dedup_key, _batch_call_key) in enumerate(batch_meta):
                res = batch_results[idx]
                assert res is not None
                ok, payload, duration_ms, summary, error_code = res
                trace = ToolTraceEvent(
                    step_id=step_id,
                    tool_name=tc.name,
                    label=label,
                    arguments=tc.arguments,
                    status="success" if ok else "error",
                    duration_ms=duration_ms,
                    summary=summary,
                    error_code=error_code,
                )
                tool_traces.append(trace)
                yield {"event": "tool_end", "data": trace.model_dump(mode="json")}

                if ok:
                    latest_tool_payloads[tc.name] = payload
                    if tc.name == "search_restaurants" and search_dedup_key is not None and not payload.get("restaurants"):
                        seen_zero_searches[search_dedup_key] = (payload, summary)
                    elif tc.name == "view_cart":
                        latest_cart = payload
                        live_cart = payload
                        if not emitted_cart_update_in_batch:
                            emitted_cart_update_in_batch = True
                            yield {"event": "cart_update", "data": payload}

                llm_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "name": tc.name,
                        "content": frame_untrusted_tool_output(tc.name, payload),
                    }
                )
            continue

        for tc in resp.tool_calls:
            step_id = f"step_{uuid.uuid4().hex[:8]}"
            label = TOOL_LABELS.get(tc.name, tc.name)
            yield {
                "event": "tool_start",
                "data": {
                    "step_id": step_id,
                    "tool_name": tc.name,
                    "label": label,
                    "arguments": tc.arguments,
                },
            }

            # --- HARD CODE SAFETY GATES ---
            blocked_payload: dict[str, Any] | None = None
            if vague_clarification_required and tc.name in ("add_to_cart", "preview_order"):
                blocked_payload = {
                    "error": {
                        "code": "CLARIFICATION_REQUIRED",
                        "message": (
                            "Cart mutation blocked by clarification policy: the user's request is too vague "
                            "or missing an explicit dish/cuisine/restaurant selection. Do not add arbitrary items; "
                            "ask ONE concise clarifying question first."
                        ),
                    }
                }
            elif tc.name == "place_order":
                if not explicit_confirm or not had_pending_preview or preview_generated_this_turn:
                    blocked_payload = {
                        "error": {
                            "code": "EXPLICIT_CONFIRMATION_REQUIRED",
                            "message": (
                                "Order placement blocked by safety gate: you must show the order preview "
                                "and wait for an explicit affirmative confirmation from the user in a subsequent turn."
                            ),
                        }
                    }
                else:
                    pending = state.get("pending_preview") or {}
                    if pending.get("requires_high_value_reconfirm"):
                        if not high_value_ack_asked:
                            # First yes on >₹2,000 order -> require second explicit confirmation!
                            state["high_value_ack_asked"] = True
                            blocked_payload = {
                                "error": {
                                    "code": "HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED",
                                    "message": (
                                        f"Order total ₹{pending.get('total_amount')} exceeds ₹2,000. "
                                        "Ask the user for a SECOND explicit confirmation specifically acknowledging "
                                        "the high-value total above ₹2,000 before placing."
                                    ),
                                }
                            }
                        else:
                            # User explicitly confirmed the second prompt -> set high_value_confirmed=True
                            tc.arguments["high_value_confirmed"] = True

            if blocked_payload is not None:
                err_code = blocked_payload["error"]["code"]
                err_msg = blocked_payload["error"]["message"]
                trace = ToolTraceEvent(
                    step_id=step_id,
                    tool_name=tc.name,
                    label=label,
                    arguments=tc.arguments,
                    status="error",
                    duration_ms=0.0,
                    summary=err_msg,
                    error_code=err_code,
                )
                tool_traces.append(trace)
                yield {"event": "tool_end", "data": trace.model_dump(mode="json")}
                llm_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "name": tc.name,
                        "content": frame_untrusted_tool_output(tc.name, blocked_payload),
                    }
                )
                continue

            # Deduplicate identical zero-result search_restaurants calls within the same turn
            dedup_key = _canonical_tool_args_key(tc.arguments) if tc.name == "search_restaurants" else None
            if dedup_key is not None and dedup_key in seen_zero_searches:
                cached_payload, cached_summary = seen_zero_searches[dedup_key]
                ok, payload, duration_ms, summary, error_code = True, cached_payload, 0.0, cached_summary, None
            else:
                # Execute actual MCP tool via shared commerce service
                ok, payload, duration_ms, summary, error_code = await asyncio.to_thread(
                    execute_mcp_tool,
                    user.id,
                    tc.name,
                    tc.arguments,
                )
                total_tool_ms += duration_ms

            trace = ToolTraceEvent(
                step_id=step_id,
                tool_name=tc.name,
                label=label,
                arguments=tc.arguments,
                status="success" if ok else "error",
                duration_ms=duration_ms,
                summary=summary,
                error_code=error_code,
            )
            tool_traces.append(trace)
            yield {"event": "tool_end", "data": trace.model_dump(mode="json")}

            if ok:
                latest_tool_payloads[tc.name] = payload
                if tc.name == "search_restaurants" and dedup_key is not None and not payload.get("restaurants"):
                    seen_zero_searches[dedup_key] = (payload, summary)
                elif tc.name in ("add_to_cart", "view_cart"):
                    latest_cart = payload
                    live_cart = payload
                    if tc.name == "add_to_cart":
                        # Cart changed -> invalidate cached preview state
                        state.pop("pending_preview", None)
                        state["high_value_ack_asked"] = False
                    yield {"event": "cart_update", "data": payload}
                elif tc.name == "preview_order":
                    latest_preview = payload
                    preview_generated_this_turn = True
                    state["pending_preview"] = {
                        "confirmation_id": payload.get("confirmation_id"),
                        "total_amount": payload.get("total_amount"),
                        "requires_high_value_reconfirm": payload.get("requires_high_value_reconfirm", False),
                    }
                    state["high_value_ack_asked"] = False
                    yield {"event": "preview", "data": payload}
                elif tc.name == "place_order":
                    latest_order = payload
                    state.pop("pending_preview", None)
                    state["high_value_ack_asked"] = False
                    state["last_order_id"] = payload.get("id")
                    yield {"event": "order_placed", "data": payload}
                    # Deterministic empty cart projection (place_order clears cart atomically in DB)
                    empty_cart = _build_empty_cart_after_order(
                        live_cart,
                        preview_cart_version=(latest_preview or {}).get("cart_version"),
                    )
                    if empty_cart is not None:
                        latest_cart = empty_cart
                        live_cart = empty_cart
                        yield {"event": "cart_update", "data": empty_cart}
                    else:
                        cart_ok, cart_payload, _, _, _ = await asyncio.to_thread(
                            execute_mcp_tool, user.id, "view_cart", {}
                        )
                        if cart_ok:
                            latest_cart = cart_payload
                            live_cart = cart_payload
                            yield {"event": "cart_update", "data": cart_payload}

            llm_messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "name": tc.name,
                    "content": frame_untrusted_tool_output(tc.name, payload),
                }
            )
    else:
        if is_degenerate_response(final_text):
            # One final tool-free synthesis turn so the user always gets a clear explanation
            synth_emitted = ""
            try:
                if (turn_deadline - time.monotonic()) >= 2.0:
                    synth_buf = ""
                    synth_unlocked = False
                    summary_resp: LLMResponse | None = None
                    async for s_ev in _invoke_llm_stream(
                        llm,
                        system_prompt=build_system_prompt(user, state, live_cart=live_cart),
                        messages=llm_messages
                        + [
                            {
                                "role": "user",
                                "content": "Summarize clearly what you found (or why no matching dishes were available) and ask how the user would like to proceed.",
                            }
                        ],
                        tool_schemas=[],
                        deadline=turn_deadline,
                    ):
                        if s_ev.kind == "token" and s_ev.delta:
                            if not synth_unlocked:
                                synth_buf += s_ev.delta
                                if not is_degenerate_response(synth_buf):
                                    to_emit = synth_buf.lstrip()
                                    if to_emit:
                                        if turn_ttft_ms is None:
                                            turn_ttft_ms = round((time.perf_counter() - t_total_start) * 1000.0, 2)
                                        yield {"event": "token", "data": {"delta": to_emit}}
                                        synth_emitted += to_emit
                                    synth_buf = ""
                                    synth_unlocked = True
                            else:
                                if turn_ttft_ms is None:
                                    turn_ttft_ms = round((time.perf_counter() - t_total_start) * 1000.0, 2)
                                yield {"event": "token", "data": {"delta": s_ev.delta}}
                                synth_emitted += s_ev.delta
                        elif s_ev.kind == "final" and s_ev.response is not None:
                            summary_resp = s_ev.response

                    if summary_resp is not None:
                        used_provider = summary_resp.provider or used_provider
                        used_model = summary_resp.model or used_model
                        total_llm_ms += summary_resp.latency_ms
                        total_usage = _merge_usage(total_usage, summary_resp.usage)
                        if not is_degenerate_response(summary_resp.text):
                            final_text = summary_resp.text.strip()
                            final_step_streamed = bool(synth_emitted)
                    elif synth_emitted:
                        raise AppError(
                            code="LLM_PROVIDER_ERROR",
                            message="LLM synthesis stream terminated after emitting partial content. No order was placed.",
                            status_code=503,
                            details={
                                "category": "incomplete_stream",
                                "provider": used_provider,
                                "emitted_any_token": True,
                            },
                        )
            except Exception as synth_exc:
                log_event(
                    logger,
                    "agent_max_steps_synthesis_failed",
                    user_id=user.id,
                    error_type=type(synth_exc).__name__,
                    emitted_chars=len(synth_emitted),
                )
                if synth_emitted:
                    raise
            if is_degenerate_response(final_text):
                final_text = build_deterministic_tool_fallback(
                    tool_traces=tool_traces,
                    latest_cart=latest_cart,
                    latest_preview=latest_preview,
                    latest_order=latest_order,
                    latest_tool_payloads=latest_tool_payloads,
                )
                final_step_streamed = False

    # Emit final_text once ONLY when it was not already streamed live (e.g., deterministic
    # fallback or non-streaming test provider). No artificial 48-character chunking loop.
    if not final_step_streamed and final_text:
        if turn_ttft_ms is None:
            turn_ttft_ms = round((time.perf_counter() - t_total_start) * 1000.0, 2)
        yield {"event": "token", "data": {"delta": final_text}}

    # Persist assistant message and updated conversation state in a short transaction
    if db is not None:
        assistant_msg_id, assistant_created_at = persist_agent_turn_result(
            db,
            conversation_id=conversation_id,
            final_text=final_text,
            tool_traces=tool_traces,
            latest_preview=latest_preview,
            state=state,
            conversation=conversation,
        )
    else:
        assistant_msg_id, assistant_created_at = await asyncio.to_thread(
            _persist_agent_turn_short_session,
            conversation_id=conversation_id,
            final_text=final_text,
            tool_traces=tool_traces,
            latest_preview=latest_preview,
            state=state,
        )

    total_ms = round((time.perf_counter() - t_total_start) * 1000, 2)
    log_event(
        logger,
        "agent_turn_completed",
        user_id=user.id,
        conversation_id=conversation_id,
        tool_count=len(tool_traces),
        llm_ms=round(total_llm_ms, 2),
        tool_ms=round(total_tool_ms, 2),
        total_ms=total_ms,
        ttft_ms=turn_ttft_ms,
        streamed_live=final_step_streamed,
        provider=used_provider,
        model=used_model,
    )

    result_out = AgentTurnResultOut(
        conversation_id=conversation_id,
        assistant_message=ConversationMessageOut(
            id=assistant_msg_id,
            role="assistant",
            content=final_text,
            tool_traces=tool_traces,
            preview=latest_preview,
            created_at=assistant_created_at,
        ),
        tool_traces=tool_traces,
        cart=latest_cart,
        preview=latest_preview,
        order=latest_order,
        provider=used_provider,
        model=used_model,
        llm_latency_ms=round(total_llm_ms, 2),
        tool_latency_ms=round(total_tool_ms, 2),
        total_latency_ms=total_ms,
        usage=TokenUsageOut(
            input_tokens=total_usage.input_tokens,
            output_tokens=total_usage.output_tokens,
            total_tokens=total_usage.total_tokens,
        )
        if total_usage
        else None,
    )
    yield {"event": "done", "data": result_out.model_dump(mode="json")}


async def stream_agent_turn(
    db: Session,
    user: User,
    conversation: Conversation,
    user_content: str,
    *,
    provider: LLMProvider | None = None,
) -> AsyncGenerator[dict[str, Any], None]:
    """Run one conversational turn, yielding real-time SSE event dicts as tools and text execute."""
    prepared = prepare_agent_turn(db, user, conversation, user_content)
    async for ev in stream_agent_turn_prepared(
        prepared,
        db=db,
        conversation=conversation,
        provider=provider,
    ):
        yield ev


async def run_agent_turn_prepared(
    prepared: PreparedAgentTurn,
    *,
    provider: LLMProvider | None = None,
) -> AgentTurnResultOut:
    """Non-streaming wrapper around `stream_agent_turn_prepared` (no held DB session)."""
    final_payload: dict[str, Any] | None = None
    async for ev in stream_agent_turn_prepared(prepared, db=None, conversation=None, provider=provider):
        if ev["event"] == "done":
            final_payload = ev["data"]
    assert final_payload is not None
    return AgentTurnResultOut.model_validate(final_payload)


async def run_agent_turn(
    db: Session,
    user: User,
    conversation: Conversation,
    user_content: str,
    *,
    provider: LLMProvider | None = None,
) -> AgentTurnResultOut:
    """Non-streaming wrapper around `stream_agent_turn` returning the complete turn result."""
    final_payload: dict[str, Any] | None = None
    async for ev in stream_agent_turn(db, user, conversation, user_content, provider=provider):
        if ev["event"] == "done":
            final_payload = ev["data"]
    assert final_payload is not None
    return AgentTurnResultOut.model_validate(final_payload)
