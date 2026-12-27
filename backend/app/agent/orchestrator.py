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

from app.agent.action_authz import (
    READ_ONLY_TOOLS,
    TurnActionAuthorization,
    current_turn_action_authz,
    evaluate_turn_action_authorization,
    is_checkout_readiness_signal,
    is_explicit_order_confirmation,
)
from app.agent.action_authz import (
    is_explicit_cancel_intent as is_explicit_cancel_intent,
)
from app.agent.action_authz import (
    is_readonly_browse_or_info_request as is_readonly_browse_or_info_request,
)
from app.agent.action_authz import (
    is_underspecified_vague_request as is_underspecified_vague_request,
)
from app.agent.llm_provider import (
    LLMProvider,
    LLMResponse,
    LLMStreamEvent,
    TokenUsage,
    get_llm_provider,
)
from app.agent.prompts import build_system_prompt, frame_untrusted_tool_output, sanitize_untrusted_text
from app.agent.scope_guardrail import OOD_REFUSAL_MESSAGE, ScopeDecision, evaluate_scope
from app.agent.tool_executor import TOOL_LABELS, TOOL_SCHEMAS, execute_mcp_tool
from app.core.config import get_settings
from app.core.errors import AppError, ForbiddenError, NotFoundError
from app.core.logging import get_logger, log_event
from app.db.session import SessionLocal
from app.models.entities import Conversation, ConversationMessage, Dish, Restaurant, User, new_uuid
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


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def public_preview_payload(raw_preview: dict[str, Any] | None) -> dict[str, Any] | None:
    """Return the user-facing order preview dict, stripping internal guardrail audit metadata."""
    if not isinstance(raw_preview, dict) or "_guardrail_audit" in raw_preview:
        return None
    return raw_preview


def _is_ood_refusal_message(msg: ConversationMessage) -> bool:
    """Return True when a persisted assistant message is a deterministic Layer-1 OOD refusal."""
    if isinstance(msg.preview_json, dict):
        audit = msg.preview_json.get("_guardrail_audit")
        if isinstance(audit, dict) and audit.get("rejected") is True and msg.role == "assistant":
            return True
    return (
        msg.role == "assistant"
        and (msg.content or "").strip() == OOD_REFUSAL_MESSAGE
        and not msg.tool_traces_json
        and msg.preview_json is None
    )


def _filter_trusted_llm_history(
    ordered_msgs: list[ConversationMessage],
    *,
    current_user_msg_id: str,
) -> tuple[list[dict[str, str]], bool]:
    """Filter out rejected OOD/prompt-injection user turns and their deterministic
    refusals using explicit stable message IDs and audit metadata (NEVER adjacent-index
    inference), so concurrent/interleaved messages on the same conversation are safe.

    Preserves audit records in ``conversation_messages`` while guaranteeing that:
      1. Rejected injection payloads NEVER re-enter future LLM prompts.
      2. Rejected OOD refusals NEVER count as valid prior assistant turns.
      3. Interleaved legitimate turns adjacent to a rejected refusal are NEVER dropped.
    """
    rejected_msg_ids: set[str] = set()
    for msg in ordered_msgs:
        audit = (msg.preview_json or {}).get("_guardrail_audit") if isinstance(msg.preview_json, dict) else None
        if isinstance(audit, dict) and audit.get("rejected") is True:
            rejected_msg_ids.add(msg.id)
            paired_uid = audit.get("paired_user_message_id")
            if isinstance(paired_uid, str) and paired_uid:
                rejected_msg_ids.add(paired_uid)
        elif _is_ood_refusal_message(msg):
            rejected_msg_ids.add(msg.id)

    filtered: list[dict[str, str]] = []
    for msg in ordered_msgs:
        if msg.role not in ("user", "assistant"):
            continue
        if msg.id in rejected_msg_ids:
            continue
        # Defense-in-depth for legacy untagged rejected prior user prompts (own content only)
        if msg.role == "user" and msg.id != current_user_msg_id:
            prior_scope = evaluate_scope(
                msg.content or "",
                has_prior_assistant_turns=True,
                cart_has_items=True,
            )
            if not prior_scope.allowed:
                continue
        filtered.append({"role": msg.role, "content": msg.content})

    windowed = filtered[-16:]
    has_valid_prior_assistant = any(m["role"] == "assistant" for m in windowed)
    return windowed, has_valid_prior_assistant


def _record_presented_referents(state: dict[str, Any], tool_name: str, payload: dict[str, Any]) -> None:
    """Persist stable catalog provenance from successful `get_menu` / `search_restaurants`
    tool results so anaphoric follow-ups (e.g. 'Add the second one please') validate against
    actual presented restaurant/dish options rather than a generic greeting."""
    if not isinstance(payload, dict) or "error" in payload:
        return
    if tool_name == "get_menu":
        menu = payload.get("menu") or {}
        rest = menu.get("restaurant") or {}
        dishes = menu.get("dishes") or []
        rest_id = str(rest["id"]).strip().upper() if rest.get("id") else None
        dish_ids = [str(d["id"]).strip().upper() for d in dishes if isinstance(d, dict) and d.get("id")]
        if rest_id and dish_ids:
            state["presented_referents"] = {
                "source_tool": "get_menu",
                "restaurant_id": rest_id,
                "restaurant_ids": [rest_id],
                "dish_ids": dish_ids,
                "option_count": len(dish_ids),
            }
    elif tool_name == "search_restaurants":
        rests = payload.get("restaurants") or []
        rest_ids = [str(r["id"]).strip().upper() for r in rests if isinstance(r, dict) and r.get("id")]
        dish_ids = [
            str(d["id"]).strip().upper()
            for r in rests
            if isinstance(r, dict)
            for d in (r.get("matching_dishes") or [])
            if isinstance(d, dict) and d.get("id")
        ]
        if rest_ids or dish_ids:
            state["presented_referents"] = {
                "source_tool": "search_restaurants",
                "restaurant_id": rest_ids[0] if len(rest_ids) == 1 else None,
                "restaurant_ids": rest_ids,
                "dish_ids": dish_ids,
                "option_count": max(len(dish_ids), len(rest_ids)),
            }


def _verify_presented_referents_in_db(
    db: Session,
    raw_referents: dict[str, Any] | None,
) -> tuple[bool, frozenset[str], int]:
    """Verify live against the database that previously presented catalog options still
    exist, are available, and belong to an open restaurant in the expected context."""
    if not isinstance(raw_referents, dict):
        return False, frozenset(), 0

    raw_dish_ids = [str(d).strip().upper() for d in (raw_referents.get("dish_ids") or []) if d]
    raw_rest_ids = [str(r).strip().upper() for r in (raw_referents.get("restaurant_ids") or []) if r]
    primary_rest_id = (
        str(raw_referents["restaurant_id"]).strip().upper()
        if raw_referents.get("restaurant_id")
        else None
    )

    verified_dish_ids: set[str] = set()
    if raw_dish_ids:
        stmt = (
            select(Dish)
            .options(joinedload(Dish.restaurant))
            .where(Dish.id.in_(raw_dish_ids), Dish.is_available.is_(True))
        )
        for dish in db.scalars(stmt).unique().all():
            if dish.restaurant is None or not dish.restaurant.is_open:
                continue
            if primary_rest_id and dish.restaurant_id != primary_rest_id:
                continue
            verified_dish_ids.add(dish.id)

    verified_rest_ids: set[str] = set()
    if raw_rest_ids:
        r_stmt = select(Restaurant.id).where(
            Restaurant.id.in_(raw_rest_ids),
            Restaurant.is_open.is_(True),
        )
        verified_rest_ids = set(db.scalars(r_stmt).all())

    option_count = max(len(verified_dish_ids), len(verified_rest_ids))
    return option_count > 0, frozenset(verified_dish_ids), option_count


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
    """Build a truthful, deterministic fallback message strictly from actual tool outputs,
    sanitizing all database-derived strings so raw catalog injections are never persisted
    into assistant conversation history."""
    if latest_order:
        order_ref = (
            f"Order #{latest_order['order_number']}"
            if latest_order.get("order_number")
            else f"Order {latest_order.get('id')}"
        )
        friendly_status = latest_order.get("status_label") or status_label(str(latest_order.get("status") or "PLACED"))
        safe_rest = sanitize_untrusted_text(latest_order.get("restaurant_name"), max_chars=80) or "restaurant"
        lines = [
            f"Your **{order_ref}** from **{safe_rest}** "
            f"has been placed (status: **{friendly_status}**).",
        ]
        for item in latest_order.get("items") or []:
            safe_dish = sanitize_untrusted_text(item.get("dish_name"), max_chars=100) or "Item"
            lines.append(
                f"- {safe_dish} × {item.get('quantity')} — ₹{item.get('line_total')}"
            )
        lines.append(
            f"Total: **₹{latest_order.get('total_amount')}** | Estimated delivery: ~{latest_order.get('eta_minutes')} minutes."
        )
        return "\n".join(lines)

    if latest_preview:
        safe_rest = sanitize_untrusted_text(latest_preview.get("restaurant_name"), max_chars=80) or "restaurant"
        lines = [
            f"Here is your order preview from **{safe_rest}**:",
        ]
        for item in latest_preview.get("items") or []:
            safe_dish = sanitize_untrusted_text(item.get("dish_name"), max_chars=100) or "Item"
            lines.append(
                f"- **{safe_dish}** × {item.get('quantity')} — ₹{item.get('line_total')} (₹{item.get('unit_price')} each)"
            )
        lines.append(f"- **Subtotal:** ₹{latest_preview.get('subtotal')}")
        lines.append(f"- **Delivery Fee:** ₹{latest_preview.get('delivery_fee')}")
        lines.append(f"- **Total:** **₹{latest_preview.get('total_amount')}**")
        eta = latest_preview.get("eta") or {}
        if eta.get("total_minutes") is not None:
            lines.append(f"- **Estimated Delivery:** ~{eta['total_minutes']} minutes (simulated estimate)")
        for w in latest_preview.get("warnings") or []:
            if w.get("message"):
                lines.append(f"- Note: {sanitize_untrusted_text(w['message'], max_chars=180)}")
        if latest_preview.get("requires_high_value_reconfirm"):
            lines.append("Because this total exceeds ₹2,000, please explicitly confirm that you want to proceed with this high-value order.")
        else:
            lines.append("Would you like me to place this order?")
        return "\n".join(lines)

    if latest_cart is not None:
        items = latest_cart.get("items") or []
        if not items:
            return "Your cart is currently empty (Subtotal: ₹0.00, Total: ₹0.00). What would you like to browse or order?"
        safe_rest = sanitize_untrusted_text(latest_cart.get("restaurant_name"), max_chars=80) or "restaurant"
        lines = [f"Here is your current cart from **{safe_rest}**:"]
        for item in items:
            safe_dish = sanitize_untrusted_text(item.get("dish_name"), max_chars=100) or "Item"
            lines.append(
                f"- **{safe_dish}** × {item.get('quantity')} — ₹{item.get('line_total')} (₹{item.get('unit_price')} each)"
            )
        lines.append(f"- **Subtotal:** ₹{latest_cart.get('subtotal')}")
        lines.append(f"- **Delivery Fee:** ₹{latest_cart.get('delivery_fee')}")
        lines.append(f"- **Total:** **₹{latest_cart.get('total_amount')}**")
        eta = latest_cart.get("eta") or {}
        if eta.get("total_minutes") is not None:
            lines.append(f"- **Estimated Delivery:** ~{eta['total_minutes']} minutes (simulated estimate)")
        for w in latest_cart.get("warnings") or []:
            if w.get("message"):
                lines.append(f"- Note: {sanitize_untrusted_text(w['message'], max_chars=180)}")
        return "\n".join(lines)

    if "track_order" in latest_tool_payloads:
        tr = latest_tool_payloads["track_order"]
        order_ref = f"Order #{tr['order_number']}" if tr.get("order_number") else f"Order {tr.get('order_id')}"
        friendly_status = tr.get("status_label") or status_label(str(tr.get("current_status") or ""))
        safe_rest = sanitize_untrusted_text(tr.get("restaurant_name"), max_chars=80) or "restaurant"
        return (
            f"**{order_ref}** from **{safe_rest}** is currently "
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
        safe_rest = sanitize_untrusted_text(rest.get("name") or rest.get("id") or "restaurant", max_chars=80)
        lines = [f"Menu for **{safe_rest}** ({len(dishes)} dish(es)):"]
        for d in dishes[:10]:
            safe_dish = sanitize_untrusted_text(d.get("name"), max_chars=100) or "Dish"
            lines.append(f"- {safe_dish} — ₹{d.get('price')} ({d.get('veg_type')})")
        return "\n".join(lines)

    if "search_restaurants" in latest_tool_payloads:
        sr = latest_tool_payloads["search_restaurants"]
        rests = sr.get("restaurants") or []
        safe_city = sanitize_untrusted_text(sr.get("city_filter"), max_chars=60) or "your city"
        if not rests:
            return (
                f"I searched restaurants in {safe_city} and found no matching options "
                "for those filters. Would you like to adjust your preferences?"
            )
        lines = [f"Found {len(rests)} matching restaurant(s) in {safe_city}:"]
        for r in rests[:5]:
            eta_min = (r.get("eta") or {}).get("total_minutes")
            safe_rest = sanitize_untrusted_text(r.get("name"), max_chars=80) or r.get("id")
            safe_cuisine = sanitize_untrusted_text(r.get("cuisine"), max_chars=60) or ""
            lines.append(f"- **{safe_rest}** ({r.get('id')}) — {safe_cuisine}, rating {r.get('rating')}, ~{eta_min} min (simulated)")
        return "\n".join(lines)

    failed_traces = [t for t in tool_traces if t.status == "error" and t.summary]
    if failed_traces:
        return f"I couldn't complete that request: {sanitize_untrusted_text(failed_traces[-1].summary, max_chars=240)}"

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

    # Exclude time/distance units (e.g. "within 30 minutes") so ETA prompts never create phantom budgets
    m_budget = re.search(
        r"(?:under|below|within|max(?:imum)?|less than)\s*(?:₹|rs\.?|inr)?\s*(\d{2,5})"
        r"(?!\s*(?:min|mins|minutes|hr|hrs|hours|km|kms)\b)",
        low,
    )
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
    high_value_ack_confirmation_id: str | None
    live_cart: dict[str, Any]
    prior_msgs: list[dict[str, str]]
    has_prior_assistant_turns: bool
    has_catalog_referent: bool
    verified_referent_dish_ids: frozenset[str]
    verified_option_count: int
    scope_decision: ScopeDecision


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

    # Load authoritative live DB cart BEFORE db.commit() so the read stays in the
    # same transaction and NO open transaction persists across LLM / SSE waits.
    live_cart: dict[str, Any] = commerce_service.get_cart(db, user).model_dump(mode="json")

    # Build LLM message history excluding any prior rejected OOD/prompt-injection turns
    # using explicit stable message IDs (never adjacent-index pairing).
    all_ordered_msgs = sorted(conversation.messages, key=lambda m: _ensure_utc(m.created_at))
    prior_msgs, has_prior_assistant_turns = _filter_trusted_llm_history(
        all_ordered_msgs,
        current_user_msg_id=user_msg.id,
    )

    existing_state = dict(conversation.state_json or {})
    had_pending_preview = bool(existing_state.get("pending_preview"))
    high_value_ack_asked = bool(existing_state.get("high_value_ack_asked"))
    high_value_ack_confirmation_id = (
        str(existing_state["high_value_ack_confirmation_id"])
        if existing_state.get("high_value_ack_confirmation_id")
        else None
    )

    # Verify previously presented catalog referents live against the DB
    has_catalog_referent, verified_referent_dish_ids, verified_option_count = (
        _verify_presented_referents_in_db(db, existing_state.get("presented_referents"))
    )

    # Evaluate deterministic Out-of-Domain scope guardrail BEFORE mutating constraints or calling LLM
    scope_decision = evaluate_scope(
        cleaned_content,
        has_prior_assistant_turns=has_prior_assistant_turns,
        cart_has_items=bool(live_cart.get("items")),
        has_pending_preview=had_pending_preview,
    )

    if scope_decision.allowed:
        if conversation.title == "New order chat" and cleaned_content:
            conversation.title = cleaned_content[:72]
        state = _update_session_constraints(existing_state, user_content)
        explicit_confirm = is_explicit_order_confirmation(user_content)
    else:
        # Tag rejected user message with stable-ID audit metadata so future history filtering
        # never relies on adjacent index positions, while keeping conversation.state_json intact.
        user_msg.preview_json = {
            "_guardrail_audit": {
                "rejected": True,
                "role": "user",
                "message_id": user_msg.id,
                "scope_category": scope_decision.category,
            }
        }
        state = existing_state
        explicit_confirm = False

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
        high_value_ack_confirmation_id=high_value_ack_confirmation_id,
        live_cart=live_cart,
        prior_msgs=prior_msgs,
        has_prior_assistant_turns=has_prior_assistant_turns,
        has_catalog_referent=has_catalog_referent,
        verified_referent_dish_ids=verified_referent_dish_ids,
        verified_option_count=verified_option_count,
        scope_decision=scope_decision,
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


def _run_authorized_mcp_tool(
    user_id: str,
    tool_name: str,
    arguments: dict[str, Any],
    action_authz: TurnActionAuthorization,
) -> tuple[bool, dict[str, Any], float, str, str | None]:
    """Bind the turn's deterministic per-action authorization policy to the worker
    thread's ContextVar before invoking `execute_mcp_tool`."""
    tok = current_turn_action_authz.set(action_authz)
    try:
        return execute_mcp_tool(user_id, tool_name, arguments)
    finally:
        current_turn_action_authz.reset(tok)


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
    user = prepared.user
    conversation_id = prepared.conversation_id
    user_content = prepared.user_content
    state = dict(prepared.state)

    yield {
        "event": "meta",
        "data": {"conversation_id": conversation_id, "user_message_id": prepared.user_message_id},
    }

    # --- DETERMINISTIC OUT-OF-DOMAIN SCOPE ENFORCEMENT (BEFORE ANY LLM OR MCP CALL) ---
    if not prepared.scope_decision.allowed:
        refusal_text = prepared.scope_decision.refusal_message or OOD_REFUSAL_MESSAGE
        turn_ttft_ms = round((time.perf_counter() - t_total_start) * 1000.0, 2)
        yield {"event": "token", "data": {"delta": refusal_text}}

        refusal_audit_meta = {
            "_guardrail_audit": {
                "rejected": True,
                "role": "assistant",
                "paired_user_message_id": prepared.user_message_id,
                "scope_category": prepared.scope_decision.category,
            }
        }
        if db is not None:
            assistant_msg_id, assistant_created_at = persist_agent_turn_result(
                db,
                conversation_id=conversation_id,
                final_text=refusal_text,
                tool_traces=[],
                latest_preview=refusal_audit_meta,
                state=state,
                conversation=conversation,
            )
        else:
            assistant_msg_id, assistant_created_at = await asyncio.to_thread(
                _persist_agent_turn_short_session,
                conversation_id=conversation_id,
                final_text=refusal_text,
                tool_traces=[],
                latest_preview=refusal_audit_meta,
                state=state,
            )

        total_ms = round((time.perf_counter() - t_total_start) * 1000.0, 2)
        log_event(
            logger,
            "agent_scope_rejected",
            user_id=user.id,
            conversation_id=conversation_id,
            user_message_id=prepared.user_message_id,
            assistant_message_id=assistant_msg_id,
            scope_category=prepared.scope_decision.category,
            ttft_ms=turn_ttft_ms,
            total_ms=total_ms,
        )
        result_out = AgentTurnResultOut(
            conversation_id=conversation_id,
            assistant_message=ConversationMessageOut(
                id=assistant_msg_id,
                role="assistant",
                content=refusal_text,
                tool_traces=[],
                preview=None,
                created_at=assistant_created_at,
            ),
            tool_traces=[],
            cart=None,
            preview=None,
            order=None,
            provider="twiggy_genie",
            model="domain_assistant",
            llm_latency_ms=0.0,
            tool_latency_ms=0.0,
            total_latency_ms=total_ms,
            usage=None,
        )
        yield {"event": "done", "data": result_out.model_dump(mode="json")}
        return

    settings = get_settings()
    turn_deadline = time.monotonic() + max(1.0, float(settings.llm_turn_deadline_seconds))
    llm = provider or get_llm_provider()
    used_provider = llm.provider_name
    used_model = llm.model_name

    had_pending_preview = prepared.had_pending_preview
    high_value_ack_asked = prepared.high_value_ack_asked
    live_cart: dict[str, Any] = dict(prepared.live_cart)
    cart_items_list = live_cart.get("items") or []
    cart_has_items = bool(cart_items_list)
    cart_dish_ids = frozenset(
        str(i["dish_id"]).strip().upper()
        for i in cart_items_list
        if isinstance(i, dict) and i.get("dish_id")
    )

    pending_preview_state = state.get("pending_preview") or {}
    pending_cid = (
        str(pending_preview_state["confirmation_id"])
        if pending_preview_state.get("confirmation_id")
        else None
    )
    action_authz: TurnActionAuthorization = evaluate_turn_action_authorization(
        user_content,
        has_valid_prior_assistant_turns=prepared.has_prior_assistant_turns,
        has_catalog_referent=prepared.has_catalog_referent,
        verified_referent_dish_ids=prepared.verified_referent_dish_ids,
        verified_option_count=prepared.verified_option_count,
        cart_has_items=cart_has_items,
        cart_dish_ids=cart_dish_ids,
        had_pending_preview=had_pending_preview,
        pending_confirmation_id=pending_cid,
        requires_high_value_reconfirm=bool(pending_preview_state.get("requires_high_value_reconfirm", False)),
        pending_total_amount=(
            str(pending_preview_state.get("total_amount"))
            if pending_preview_state.get("total_amount") is not None
            else None
        ),
        high_value_ack_asked=high_value_ack_asked,
        high_value_ack_confirmation_id=prepared.high_value_ack_confirmation_id,
    )
    checkout_ready_with_cart = (
        cart_has_items
        and not had_pending_preview
        and is_checkout_readiness_signal(user_content)
    )
    checkout_auto_preview_attempted = False

    llm_messages: list[dict[str, Any]] = list(prepared.prior_msgs)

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
                    _run_authorized_mcp_tool,
                    user.id,
                    "preview_order",
                    {},
                    action_authz,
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
                    action_authz.preview_generated_this_turn = True
                    action_authz.pending_confirmation_id = (
                        str(payload.get("confirmation_id")) if payload.get("confirmation_id") else None
                    )
                    action_authz.requires_high_value_reconfirm = bool(
                        payload.get("requires_high_value_reconfirm", False)
                    )
                    action_authz.pending_total_amount = (
                        str(payload.get("total_amount")) if payload.get("total_amount") is not None else None
                    )
                    action_authz.prior_turn_high_value_ack_asked = False
                    action_authz.high_value_ack_confirmation_id = None
                    state["pending_preview"] = {
                        "confirmation_id": payload.get("confirmation_id"),
                        "total_amount": payload.get("total_amount"),
                        "requires_high_value_reconfirm": payload.get("requires_high_value_reconfirm", False),
                    }
                    state["high_value_ack_asked"] = False
                    state.pop("high_value_ack_confirmation_id", None)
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
                            _run_authorized_mcp_tool,
                            user.id,
                            tc.name,
                            tc.arguments,
                            action_authz,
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
                    _record_presented_referents(state, tc.name, payload)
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

            # Deduplicate identical zero-result search_restaurants calls within the same turn.
            # All deterministic per-action authorization checks (CLARIFICATION_REQUIRED,
            # MUTATION_NOT_AUTHORIZED, CANCEL_INTENT_REQUIRED, EXPLICIT_CONFIRMATION_REQUIRED,
            # HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED) are enforced inside `execute_mcp_tool()`.
            dedup_key = _canonical_tool_args_key(tc.arguments) if tc.name == "search_restaurants" else None
            if dedup_key is not None and dedup_key in seen_zero_searches:
                cached_payload, cached_summary = seen_zero_searches[dedup_key]
                ok, payload, duration_ms, summary, error_code = True, cached_payload, 0.0, cached_summary, None
            else:
                ok, payload, duration_ms, summary, error_code = await asyncio.to_thread(
                    _run_authorized_mcp_tool,
                    user.id,
                    tc.name,
                    tc.arguments,
                    action_authz,
                )
                total_tool_ms += duration_ms

            if tc.name == "place_order" and action_authz.requested_high_value_reconfirm_this_turn:
                # Persist the second-confirmation prompt flag STRICTLY for a SUBSEQUENT user turn
                # bound to this exact pending confirmation_id (never authorizes the current turn).
                state["high_value_ack_asked"] = True
                state["high_value_ack_confirmation_id"] = (
                    (state.get("pending_preview") or {}).get("confirmation_id")
                )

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
                _record_presented_referents(state, tc.name, payload)
                if tc.name == "search_restaurants" and dedup_key is not None and not payload.get("restaurants"):
                    seen_zero_searches[dedup_key] = (payload, summary)
                elif tc.name in ("add_to_cart", "view_cart"):
                    latest_cart = payload
                    live_cart = payload
                    if tc.name == "add_to_cart":
                        # Cart changed -> invalidate cached preview state & revoke same-turn place_order
                        state.pop("pending_preview", None)
                        state["high_value_ack_asked"] = False
                        state.pop("high_value_ack_confirmation_id", None)
                        action_authz.allow_place_order = False
                        action_authz.prior_turn_high_value_ack_asked = False
                        action_authz.high_value_ack_confirmation_id = None
                    yield {"event": "cart_update", "data": payload}
                elif tc.name == "preview_order":
                    latest_preview = payload
                    preview_generated_this_turn = True
                    action_authz.preview_generated_this_turn = True
                    action_authz.pending_confirmation_id = (
                        str(payload.get("confirmation_id")) if payload.get("confirmation_id") else None
                    )
                    action_authz.requires_high_value_reconfirm = bool(
                        payload.get("requires_high_value_reconfirm", False)
                    )
                    action_authz.pending_total_amount = (
                        str(payload.get("total_amount")) if payload.get("total_amount") is not None else None
                    )
                    action_authz.prior_turn_high_value_ack_asked = False
                    action_authz.high_value_ack_confirmation_id = None
                    state["pending_preview"] = {
                        "confirmation_id": payload.get("confirmation_id"),
                        "total_amount": payload.get("total_amount"),
                        "requires_high_value_reconfirm": payload.get("requires_high_value_reconfirm", False),
                    }
                    state["high_value_ack_asked"] = False
                    state.pop("high_value_ack_confirmation_id", None)
                    yield {"event": "preview", "data": payload}
                elif tc.name == "place_order":
                    latest_order = payload
                    state.pop("pending_preview", None)
                    state["high_value_ack_asked"] = False
                    state.pop("high_value_ack_confirmation_id", None)
                    state["last_order_id"] = payload.get("id")
                    action_authz.allow_place_order = False
                    action_authz.prior_turn_high_value_ack_asked = False
                    action_authz.high_value_ack_confirmation_id = None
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
                            _run_authorized_mcp_tool, user.id, "view_cart", {}, action_authz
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
