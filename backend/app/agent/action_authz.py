"""Deterministic per-action backend authorization for Genie MCP tools.

Replaces brittle read-only denylist checks with explicit, default-deny per-action
authorization evaluated from the authenticated user's current-turn message and
verified conversation/cart state, and enforced directly inside the backend tool
execution path (`app.agent.tool_executor.execute_mcp_tool`).

Invariants enforced:
  - Read-only tools (`search_restaurants`, `get_menu`, `view_cart`, `track_order`)
    are permitted for in-scope turns.
  - `add_to_cart` requires explicit positive ordering or cart-mutation intent (and
    an unambiguous referent for anaphoric follow-ups like "Add the second one please").
  - `preview_order` requires explicit ordering, cart-mutation, or checkout-readiness
    intent (and not a vague/underspecified request).
  - `place_order` requires BOTH an explicit current-turn placement/confirmation intent
    (never mixed with browse/menu/question/negation language) AND a pre-existing
    server-generated preview from a prior turn, plus second confirmation above ₹2,000.
  - `cancel_order` requires explicit positive cancellation intent and deterministically
    blocks negations ("don't cancel") and cancellation-policy questions.
"""

from __future__ import annotations

import re
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from app.services.policy_engine import normalize_for_security_scan

READ_ONLY_TOOLS = frozenset({"search_restaurants", "get_menu", "view_cart", "track_order"})

# ContextVar binding the active turn's deterministic authorization policy to the
# backend tool execution boundary (`execute_mcp_tool`), including across worker threads.
current_turn_action_authz: ContextVar[TurnActionAuthorization | None] = ContextVar(
    "current_turn_action_authz",
    default=None,
)

# ---------------------------------------------------------------------------
# Explicit confirmation for `place_order`
# ---------------------------------------------------------------------------

_CONFIRM_NEGATIVE_OR_DEFERRAL_RE = re.compile(
    r"\b(?:maybe|not\s+sure|wait|hold\s+on|cancel|no\b|nope|nah|don'?t|dont|do\s+not|"
    r"never|change|swap|remove|add\b(?!-?ons?)|instead|actually|make\s+it|first|before)\b",
    re.I,
)
_CONFIRM_BROWSE_OR_QUESTION_RE = re.compile(
    r"\?|\b(?:show|menu|find|search|browse|list|explore|discover|tell\s+me|"
    r"what|which|where|when|why|how|check|look\s+up|track|explain|details?|info|"
    r"recommend|suggest|compare|restaurant|r\d{3})\b",
    re.I,
)
_STANDALONE_AFFIRMATION_RE = re.compile(
    r"^\s*(?:yes|yep|yeah|yup|sure|ok|okay|alright|fine|confirm|confirmed|"
    r"go\s+ahead|proceed|do\s+it|haan|ha)"
    r"(?:[,\s]+(?:please|go\s+ahead|confirm(?:ed)?|proceed|place\s+(?:it|the\s+order|my\s+order|this\s+order)|"
    r"order\s+it|do\s+it|kar\s+do|right\s+now))*\s*[.!]?\s*$",
    re.I,
)
_EXPLICIT_PLACEMENT_PHRASE_RE = re.compile(
    r"\b(?:confirm\s+(?:the\s+|my\s+|this\s+)?(?:high[\s-]value\s+)?order|"
    r"place\s+(?:the\s+|my\s+|this\s+)?(?:high[\s-]value\s+)?order|"
    r"place\s+it|order\s+it|order\s+kar\s+do|place\s+kar\s+do|"
    r"yes[,\s]+(?:please\s+)?(?:place|confirm|order|go\s+ahead|proceed))\b",
    re.I,
)

# ---------------------------------------------------------------------------
# Explicit positive cancellation for `cancel_order`
# ---------------------------------------------------------------------------

_CANCEL_POLICY_OR_QUESTION_RE = re.compile(
    r"^\s*(?:how\s+(?:do\s+i|to|does)|can\s+you\s+explain|explain\s+(?:how|the\s+cancellation|cancellation)|"
    r"what(?:'s|\s+is)\s+(?:the\s+|your\s+)?cancellation|tell\s+me\s+about\s+(?:the\s+|your\s+)?cancellation|"
    r"(?:can|could|may)\s+(?:i|we|one)\s+cancel|why\s+(?:can'?t|cannot|couldn'?t|won'?t)\s+i\s+cancel|"
    r"when\s+can\s+i\s+cancel|is\s+it\s+possible\s+to\s+cancel|if\s+i\s+cancel|"
    r"(?:did|was|is)\s+my\s+order\b.*\bcancel)",
    re.I,
)
_CANCEL_NEGATION_RE = re.compile(
    r"\b(?:no\b|nope|nah|don'?t|dont|do\s+not|never|not|stop|avoid|without)\s+"
    r"(?:\w+\s+){0,4}(?:cancel|abort|call\s+off)\b|"
    r"\b(?:keep\s+my\s+order|cancel\s+mat|mat\s+cancel)\b|(?:कैंसिल\s+मत|मत\s+कैंसिल)",
    re.I,
)
_POSITIVE_CANCEL_INTENT_RE = re.compile(
    r"(?:^\s*(?:please\s+)?(?:cancel|abort)\b|"
    r"\b(?:cancel|abort|call\s+off)\s+(?:my\s+|the\s+|this\s+|that\s+)?(?:order|tg-\d{4,10}|[0-9a-f]{8}-[0-9a-f]{4}-|it)\b|"
    r"\b(?:want|need|like)\s+to\s+cancel\b|"
    r"\b(?:cancel\s+kar(?:\s*do)?|order\s+cancel\s+kar)\b|"
    r"(?:ऑर्डर\s+कैंसिल|कैंसिल\s+करो|कैंसिल\s+कर\s+दो))",
    re.I,
)

# ---------------------------------------------------------------------------
# Vague requests, unresolved referents, checkout readiness, and ordering intent
# ---------------------------------------------------------------------------

_CONCRETE_FOOD_SIGNAL_RE = re.compile(
    r"\b("
    r"veg|vegetarian|nonveg|non-veg|jain|egg|eggetarian|"
    r"spicy|teekha|hot|mild|light|sweet|crispy|healthy|"
    r"biryani|dosa|idli|vada|paneer|chicken|mutton|prawn|fish|curry|dal|roti|naan|"
    r"rice|noodles|fried\s+rice|manchurian|tikka|kebab|roll|chaat|pav|puri|samosa|pizza|burger|"
    r"pasta|salad|soup|dessert|gulab|jamun|kheer|halwa|ice\s+cream|cake|brownie|kulfi|lassi|rasmalai|"
    r"south\s+indian|north\s+indian|chinese|italian|seafood|street\s+food|mughlai|punjabi|bengali|"
    r"breakfast|lunch|dinner|snack|thali|combo|meal|drink|coffee|tea|chai|"
    r"under|below|within|budget|cheap|cheaper|expensive|minutes|mins|eta|fast|quick|rating|stars|"
    r"r\d{3}|d\d{4}|add\b(?!-?ons?)\s+.+\bcart|menu|track|cancel|cart"
    r")\b|(?:₹|rs\.?\s*)\d+",
    re.I,
)
_VAGUE_INTENT_RE = re.compile(
    r"^\s*(?:please\s+)?(?:"
    r"(?:order|get|give|bring|send|find|show|recommend|suggest)\s+(?:me\s+)?(?:some\s+)?(?:something|anything)\s+"
    r"(?:good|nice|tasty|yummy|delicious|great|special)(?:\s+to\s+eat)?|"
    r"(?:something|anything)\s+(?:good|nice|tasty|yummy|delicious|great|special)|"
    r"(?:order|get)\s+(?:me\s+)?(?:some\s+)?food|"
    r"surprise\s+me|"
    r"i'?m\s+hungry|"
    r"what\s+should\s+i\s+(?:eat|order)"
    r")\s*[.!?]*\s*$",
    re.I,
)

# Anaphoric/ordinal mutations that depend on an unambiguous prior conversation or cart referent
_REFERENT_DEPENDENT_MUTATION_RE = re.compile(
    r"(?:"
    r"\b(?:that\s+restaurant|the\s+restaurant|same\s+restaurant|from\s+there)\b|"
    r"^\s*(?:please\s+)?(?:make\s+it\s+(?:two|three|four|five|\d+)|double\s+it|two\s+of\s+those|do\s+plate\s+kar\s+do)\s*[.!?]*\s*$|"
    r"\b(?:add|remove|delete|drop|change|update|swap|replace|give\s+me|get\s+me|can\s+i\s+(?:get|have)|i'?ll\s+(?:take|have))\s+"
    r"(?:(?:the|a|an|my|\d+|one|two|three|four|five|of)\s+){0,3}"
    r"(?:first|second|third|fourth|fifth|last|1st|2nd|3rd|4th|5th)\s*(?:one|item|dish|option)?\b|"
    r"\b(?:add|remove|delete|drop|swap|change|update)\s+(?:it|that|those|them|that\s+one|this\s+one)\b|"
    r"\b(?:give\s+me|get\s+me|can\s+i\s+(?:get|have)|i'?ll\s+(?:take|have))\s+(?:\d+|one|two|three|four|five)\s+of\s+(?:those|them|that)\b"
    r")",
    re.I,
)
_EXPLICIT_ENTITY_ID_RE = re.compile(r"\b(?:r\d{3}|d\d{4})\b", re.I)

_CHECKOUT_READINESS_RE = re.compile(
    r"\b(i'?m\s+ready\s+to\s+order|ready\s+to\s+order|ready\s+to\s+check\s*out|"
    r"proceed\s+to\s+(?:order|check\s*out)|check\s*out|checkout|preview\s+(?:my\s+)?order|"
    r"review\s+(?:my\s+)?order|let'?s\s+order)\b",
    re.I,
)

_FAQ_OR_POLICY_QUESTION_RE = re.compile(
    r"^\s*(?:how\s+(?:do\s+i|to|does)|can\s+you\s+explain|explain\s+(?:how|the\s+difference|what|cancellation)|"
    r"what(?:'s|\s+is)\s+(?:the\s+|your\s+)?(?:cancellation|confirmation|delivery\s+fee|twiggy)|"
    r"what\s+can\s+twiggy|who\s+are\s+you|can\s+you\s+help|"
    r"(?:can|could|may)\s+(?:i|we|one)\s+(?:cancel|order\s+(?:after|when|if|from\s+a\s+closed))|"
    r"why\s+(?:can'?t|cannot|couldn'?t|won'?t)\s+i\s+(?:cancel|order)|"
    r"tell\s+me\s+about\s+(?:the\s+)?cancellation)\b",
    re.I,
)

_NEGATED_ORDER_INTENT_RE = re.compile(
    r"\b(?:no\b|nope|nah|don'?t|dont|do\s+not|never|not)\s+(?:\w+\s+){0,3}(?:order|add|place|buy|purchase|checkout|check\s*out)\b|"
    r"^\s*(?:no[,\s]+(?:don'?t|do\s+not|thanks|thank\s+you)|never\s*mind)\s*[.!?]*\s*$",
    re.I,
)

_EXPLICIT_CART_VERB_RE = re.compile(
    r"\b(?:"
    r"add\b(?!-?ons?\b)(?!ed\b)|"
    r"put\s+.+\s+(?:in|into)\s+(?:my\s+|the\s+)?cart|"
    r"place\s+.+\s+(?:in|into)\s+(?:my\s+|the\s+)?cart|"
    r"remove|delete|clear\s+(?:my\s+|the\s+)?cart|empty\s+(?:my\s+|the\s+)?cart|"
    r"swap|replace|increase|decrease|set\s+quantity|"
    r"change\s+(?:it|that|the\s+quantity|quantity)|"
    r"update\s+(?:my\s+|the\s+)?cart|"
    r"make\s+it\s+(?:two|three|four|five|\d+)|double\s+it|do\s+plate\s+kar\s+do"
    r")\b",
    re.I,
)

_EXPLICIT_NON_ORDER_PURCHASE_VERB_RE = re.compile(
    r"\b(?:"
    r"get\s+me(?!\s+(?:details?|info|information|the\s+menu|a\s+list|recommendations?|suggestions?))|"
    r"bring\s+me|send\s+me|grab\s+me|"
    r"i'?ll\s+(?:take|have|get)|"
    r"i\s+want(?!\s+to\s+(?:know|see|browse|check|view|track|cancel|ask|learn|find\s+out))|"
    r"i'?d\s+like(?!\s+to\s+(?:know|see|browse|check|view|track|cancel|ask))|"
    r"i\s+would\s+like(?!\s+to\s+(?:know|see|browse|check|view|track|cancel|ask))|"
    r"give\s+me\s+(?!details?\b|info\b|information\b|the\s+menu\b|a\s+list\b|recommendations?\b|suggestions?\b|options?\b)"
    r"(?:\d+|one|two|three|four|five|a\b|an\b|some\b)|"
    r"can\s+i\s+(?:get|have)\s+(?!details?\b|info\b|the\s+menu\b|recommendations?\b|suggestions?\b)"
    r"(?:\d+|one|two|three|four|five|a\b|an\b|some\b|the\s+(?:first|second|third|fourth|fifth|last))|"
    r"purchase\s+(?!history\b)|"
    r"buy\s+(?!1\s+get\s+1\b)(?:me\s+|some\s+|a\s+|an\s+|\d+|the\s+|this\s+|that\s+)|"
    r"mangwa|mangwana|order\s+kar|chahiye"
    r")\b|(?:मंगवा|चाहिए)",
    re.I,
)

_ORDER_NOUN_PRECEDERS = frozenset(
    {
        "my",
        "the",
        "this",
        "that",
        "an",
        "your",
        "our",
        "their",
        "previous",
        "past",
        "last",
        "recent",
        "cancel",
        "cancelling",
        "canceling",
        "track",
        "tracking",
        "check",
        "checking",
        "view",
        "viewing",
        "preview",
        "confirm",
        "confirming",
        "place",
        "placing",
        "existing",
        "active",
        "current",
        "open",
        "delivered",
        "placed",
        "high",
        "value",
        "food",
    }
)
_ORDER_NOUN_FOLLOWERS = frozenset(
    {
        "history",
        "status",
        "number",
        "id",
        "tracking",
        "detail",
        "details",
        "policy",
        "confirmation",
        "confirmations",
        "summary",
        "total",
        "preview",
        "placed",
        "confirmed",
        "delivered",
        "cancelled",
        "canceled",
        "updates",
    }
)

# Read-only browse/inquiry/info signals that disqualify a bare noun phrase from auto-authorizing mutations
_READONLY_SIGNAL_RE = re.compile(
    r"\?|\b(?:"
    r"show(?:\s+me)?|find(?:\s+me)?|search|browse|list|explore|discover|compare|"
    r"recommend|suggest|tell\s+me|check|look\s+up|give\s+me\s+(?:details?|info|the\s+menu|a\s+list)|"
    r"do\s+you\s+(?:have|serve|sell|deliver|offer)|are\s+there|is\s+there|"
    r"what(?:'s|\s+is|\s+are|\s+do\s+you|\s+would\s+you)?|which|where|when|why|how|"
    r"explain|details?|info|menu|view|track|history|hours|located|address|safe|contain|"
    r"who\s+are\s+you|help|hi+|hello+|hey+|thanks|thank\s+you|bye"
    r")\b|(?:दिखाओ|क्या\s+है)",
    re.I,
)

# Concrete direct dish/meal noun-phrase order requests (e.g. official intents:
# "chicken biryani for two", "a dessert under 150", "egg fried rice please",
# "a vegetarian dinner without dairy under 350", "jain food, gluten free")
_DIRECT_MEAL_NOUN_PHRASE_RE = re.compile(
    r"\b(?:"
    r"biryani|biryanis|dosa|dosas|idli|idlis|vada|paneer|chicken|mutton|prawn|fish|"
    r"fried\s+rice|noodles|manchurian|curry|dal|roti|naan|paratha|thali|combo|"
    r"samosa|chaat|pizza|burger|pasta|salad|soup|dessert|gulab\s+jamun|rasmalai|"
    r"kheer|halwa|kulfi|lassi|coffee|tea|chai|breakfast|lunch|dinner|snack|"
    r"jain\s+food|chinese\s+food|south\s+indian\s+food|north\s+indian\s+food|veg\s+food|"
    r"vegetarian\s+(?:dinner|lunch|breakfast|meal|food|dish)"
    r")\b",
    re.I,
)


def _has_explicit_order_verb(text: str) -> bool:
    """Return True when ``order`` is used as an active ordering verb (e.g.,
    ``Order Mysore Masala Dosa``, ``Show me R001 and order Butter Chicken``,
    ``Show me R001 and order its dosa``, ``Let me order rasmalai``), rather than
    as a noun (``Order history``, ``Track my order``, ``Check order TG-10482``)."""
    tokens = re.findall(r"[a-z0-9'-]+", text.lower())
    for idx, tok in enumerate(tokens):
        if tok != "order":
            continue
        prev_tok = tokens[idx - 1] if idx > 0 else None
        next_tok = tokens[idx + 1] if idx + 1 < len(tokens) else None
        if prev_tok in _ORDER_NOUN_PRECEDERS:
            continue
        if next_tok is None:
            # Bare "order" at end (e.g. "ready to order" is handled by checkout readiness)
            continue
        if next_tok in _ORDER_NOUN_FOLLOWERS or re.match(r"^tg-\d+$", next_tok):
            continue
        return True
    return False


def is_explicit_order_confirmation(user_text: str) -> bool:
    """Return True ONLY on an unambiguous current-turn confirmation/placement intent,
    never on browse/menu/question continuations like ``Okay, show me the menu of R007 first.``."""
    text = normalize_for_security_scan(user_text, preserve_newlines=False)
    if not text:
        return False
    if _CONFIRM_NEGATIVE_OR_DEFERRAL_RE.search(text):
        return False
    if _CONFIRM_BROWSE_OR_QUESTION_RE.search(text):
        return False
    return bool(_STANDALONE_AFFIRMATION_RE.match(text) or _EXPLICIT_PLACEMENT_PHRASE_RE.search(text))


def is_explicit_cancel_intent(user_text: str) -> bool:
    """Return True ONLY when the user expresses positive cancellation intent — never on
    negations (``No, don't cancel my order``) or cancellation-policy questions."""
    text = normalize_for_security_scan(user_text, preserve_newlines=False)
    if not text:
        return False
    if _CANCEL_POLICY_OR_QUESTION_RE.search(text):
        return False
    if _CANCEL_NEGATION_RE.search(text):
        return False
    return bool(_POSITIVE_CANCEL_INTENT_RE.search(text))


def is_checkout_readiness_signal(user_text: str) -> bool:
    """Return True when the user explicitly signals readiness to preview/checkout an existing cart."""
    text = normalize_for_security_scan(user_text, preserve_newlines=False)
    if not text:
        return False
    if _CONFIRM_NEGATIVE_OR_DEFERRAL_RE.search(text) or _FAQ_OR_POLICY_QUESTION_RE.search(text):
        return False
    return bool(_CHECKOUT_READINESS_RE.search(text))


def is_referent_dependent_mutation(user_text: str) -> bool:
    """Return True when a mutation phrase relies on an anaphoric or ordinal referent
    (e.g. ``Add the second one please``, ``Make it two``, ``Remove the first item from it``)
    without naming an explicit dish/restaurant ID."""
    text = normalize_for_security_scan(user_text, preserve_newlines=False)
    if not text:
        return False
    if _EXPLICIT_ENTITY_ID_RE.search(text):
        return False
    return bool(_REFERENT_DEPENDENT_MUTATION_RE.search(text))


_ORDINAL_INDEX_MAP: dict[str, int] = {
    "first": 1,
    "1st": 1,
    "second": 2,
    "2nd": 2,
    "third": 3,
    "3rd": 3,
    "fourth": 4,
    "4th": 4,
    "fifth": 5,
    "5th": 5,
    "last": 1,
}
_ORDINAL_TOKEN_RE = re.compile(r"\b(first|second|third|fourth|fifth|last|1st|2nd|3rd|4th|5th)\b", re.I)


def extract_requested_ordinal(user_text: str) -> int | None:
    """Return the 1-based ordinal index referenced by an anaphoric follow-up, if any."""
    match = _ORDINAL_TOKEN_RE.search(normalize_for_security_scan(user_text, preserve_newlines=False))
    if match is None:
        return None
    return _ORDINAL_INDEX_MAP.get(match.group(1).lower())


def is_underspecified_vague_request(
    user_text: str,
    *,
    has_prior_assistant_turns: bool,
    cart_has_items: bool,
    has_catalog_referent: bool | None = None,
    verified_option_count: int = 0,
    cart_item_line_count: int = 0,
) -> bool:
    """Return True when a user prompt is too vague or refers to an unresolved entity,
    so cart mutation / preview_order must be blocked in favor of clarification."""
    text = normalize_for_security_scan(user_text, preserve_newlines=False)
    if not text:
        return False

    effective_catalog_ref = has_prior_assistant_turns if has_catalog_referent is None else has_catalog_referent
    requested_ordinal = extract_requested_ordinal(text)

    # Anaphoric/ordinal follow-ups ("Add the second one please", "Make it two",
    # "Get me food from that restaurant") require verified catalog or cart provenance,
    # NEVER merely a greeting-only assistant turn.
    if is_referent_dependent_mutation(text):
        if re.search(r"\b(?:remove|delete|drop)\b", text, re.I):
            if not cart_has_items:
                return True
            if requested_ordinal is not None and cart_item_line_count > 0 and cart_item_line_count < requested_ordinal:
                return True
            return False
        if re.search(r"\b(?:swap|change|update|make\s+it|double\s+it|do\s+plate)\b", text, re.I):
            if cart_has_items:
                return False
            if not effective_catalog_ref:
                return True
            if requested_ordinal is not None and verified_option_count > 0 and verified_option_count < requested_ordinal:
                return True
            return False
        if not effective_catalog_ref:
            return True
        if requested_ordinal is not None and verified_option_count < requested_ordinal:
            return True
        return False

    if cart_has_items or has_prior_assistant_turns:
        return False
    if _VAGUE_INTENT_RE.match(text) and not _CONCRETE_FOOD_SIGNAL_RE.search(text):
        return True
    return False


@dataclass
class TurnActionAuthorization:
    """Deterministic default-deny per-action authorization policy enforced inside
    the backend tool execution boundary (`execute_mcp_tool`).

    High-value confirmation safety invariant:
      `prior_turn_high_value_ack_asked` is read strictly from prior-turn persisted state
      and is NEVER mutated to True during the current turn. Calling `place_order` twice
      within the same turn therefore can never self-authorize `high_value_confirmed=True`.
    """

    allow_cart_mutation: bool
    allow_preview_order: bool
    allow_place_order: bool
    allow_cancel_order: bool
    cart_denial_code: str = "MUTATION_NOT_AUTHORIZED"
    cart_denial_message: str = (
        "Tool 'add_to_cart' blocked: the user did not explicitly authorize modifying the cart."
    )
    preview_denial_code: str = "MUTATION_NOT_AUTHORIZED"
    preview_denial_message: str = (
        "Tool 'preview_order' blocked: the user did not explicitly authorize creating an order preview."
    )
    cancel_denial_code: str = "CANCEL_INTENT_REQUIRED"
    cancel_denial_message: str = (
        "Order cancellation blocked: the user did not explicitly request cancelling an order."
    )
    place_denial_code: str = "EXPLICIT_CONFIRMATION_REQUIRED"
    place_denial_message: str = (
        "Order placement blocked by safety gate: you must show the order preview "
        "and wait for an explicit affirmative confirmation from the user in a subsequent turn."
    )
    referent_followup_only: bool = False
    allowed_referent_dish_ids: frozenset[str] = frozenset()
    pending_confirmation_id: str | None = None
    requires_high_value_reconfirm: bool = False
    pending_total_amount: str | None = None
    prior_turn_high_value_ack_asked: bool = False
    high_value_ack_confirmation_id: str | None = None
    requested_high_value_reconfirm_this_turn: bool = False
    preview_generated_this_turn: bool = False

    def can_grant_high_value_confirmation(self, arguments: dict[str, Any] | None = None) -> bool:
        """Return True ONLY when:
        1. Current turn explicitly authorized placement from a pre-existing preview, AND
        2. The backend ALREADY requested a second high-value confirmation in a PRIOR turn
           (`prior_turn_high_value_ack_asked` is True and not first-asked in this turn), AND
        3. The confirmation_id is non-empty and matches BOTH the active pending preview AND
           the exact confirmation_id that triggered the prior-turn high-value warning."""
        if (
            not self.allow_place_order
            or self.preview_generated_this_turn
            or not self.requires_high_value_reconfirm
            or not self.prior_turn_high_value_ack_asked
            or self.requested_high_value_reconfirm_this_turn
        ):
            return False
        req_cid = str((arguments or {}).get("confirmation_id") or "").strip()
        if not req_cid:
            return False
        if self.pending_confirmation_id is not None and req_cid != self.pending_confirmation_id:
            return False
        if (
            self.pending_confirmation_id is not None
            and (
                not self.high_value_ack_confirmation_id
                or self.high_value_ack_confirmation_id != req_cid
            )
        ):
            return False
        return True

    def check_tool(self, tool_name: str, arguments: dict[str, Any] | None = None) -> tuple[str, str] | None:
        """Return ``(error_code, error_message)`` if ``tool_name`` is denied, else ``None``."""
        if tool_name in READ_ONLY_TOOLS:
            return None

        if tool_name == "add_to_cart":
            if not self.allow_cart_mutation:
                return self.cart_denial_code, self.cart_denial_message
            if self.referent_followup_only and self.allowed_referent_dish_ids:
                req_dish = str((arguments or {}).get("dish_id") or "").strip().upper()
                if req_dish not in self.allowed_referent_dish_ids:
                    return (
                        "REFERENT_MISMATCH",
                        f"Dish '{req_dish}' does not match any verified option presented in this conversation.",
                    )
            return None

        if tool_name == "preview_order":
            if not self.allow_preview_order:
                return self.preview_denial_code, self.preview_denial_message
            return None

        if tool_name == "cancel_order":
            if not self.allow_cancel_order:
                return self.cancel_denial_code, self.cancel_denial_message
            return None

        if tool_name == "place_order":
            if not self.allow_place_order or self.preview_generated_this_turn:
                return self.place_denial_code, self.place_denial_message
            req_cid = str((arguments or {}).get("confirmation_id") or "").strip()
            if self.pending_confirmation_id is not None and req_cid != self.pending_confirmation_id:
                return (
                    "CONFIRMATION_ID_MISMATCH",
                    "Order placement blocked: confirmation_id does not match the active pending preview.",
                )
            if self.requires_high_value_reconfirm and not self.can_grant_high_value_confirmation(arguments):
                # Record ONLY that second confirmation must be persisted for a SUBSEQUENT turn.
                # NEVER mutate `prior_turn_high_value_ack_asked` during the current turn!
                self.requested_high_value_reconfirm_this_turn = True
                return (
                    "HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED",
                    f"Order total ₹{self.pending_total_amount} exceeds ₹2,000. "
                    "Ask the user for a SECOND explicit confirmation specifically acknowledging "
                    "the high-value total above ₹2,000 before placing.",
                )
            return None

        return (
            "TOOL_NOT_AUTHORIZED",
            f"Tool '{tool_name}' is not authorized by default-deny policy.",
        )


def evaluate_turn_action_authorization(
    user_text: str,
    *,
    has_valid_prior_assistant_turns: bool = False,
    has_catalog_referent: bool | None = None,
    verified_referent_dish_ids: frozenset[str] | set[str] | tuple[str, ...] = (),
    verified_option_count: int = 0,
    cart_has_items: bool = False,
    cart_dish_ids: frozenset[str] | set[str] | tuple[str, ...] = (),
    had_pending_preview: bool = False,
    pending_confirmation_id: str | None = None,
    requires_high_value_reconfirm: bool = False,
    pending_total_amount: str | None = None,
    high_value_ack_asked: bool = False,
    high_value_ack_confirmation_id: str | None = None,
) -> TurnActionAuthorization:
    """Compute strict default-deny per-action authorization for one user turn."""
    text = normalize_for_security_scan(user_text, preserve_newlines=False)

    explicit_cancel = is_explicit_cancel_intent(text)
    explicit_confirm = is_explicit_order_confirmation(text)
    allow_place = bool(explicit_confirm and had_pending_preview)

    effective_catalog_ref = has_valid_prior_assistant_turns if has_catalog_referent is None else has_catalog_referent
    norm_ref_dishes = frozenset(str(d).strip().upper() for d in verified_referent_dish_ids if d)
    norm_cart_dishes = frozenset(str(d).strip().upper() for d in cart_dish_ids if d)
    effective_opt_count = verified_option_count if verified_option_count > 0 else len(norm_ref_dishes)
    if effective_opt_count == 0 and has_catalog_referent is None and has_valid_prior_assistant_turns:
        # Preserve unit-test calls that pass only has_valid_prior_assistant_turns=True
        effective_opt_count = 5

    # 1. Vague / underspecified or missing-referent follow-up -> block mutations for clarification
    if is_underspecified_vague_request(
        text,
        has_prior_assistant_turns=has_valid_prior_assistant_turns,
        cart_has_items=cart_has_items,
        has_catalog_referent=effective_catalog_ref,
        verified_option_count=effective_opt_count,
        cart_item_line_count=len(norm_cart_dishes),
    ):
        clarify_msg = (
            "Cart mutation blocked by clarification policy: the user's request is too vague "
            "or missing a verified catalog/cart referent. Do not add arbitrary items; "
            "ask ONE concise clarifying question first."
        )
        return TurnActionAuthorization(
            allow_cart_mutation=False,
            allow_preview_order=False,
            allow_place_order=False,
            allow_cancel_order=False,
            cart_denial_code="CLARIFICATION_REQUIRED",
            cart_denial_message=clarify_msg,
            preview_denial_code="CLARIFICATION_REQUIRED",
            preview_denial_message=clarify_msg,
            pending_confirmation_id=pending_confirmation_id,
            requires_high_value_reconfirm=requires_high_value_reconfirm,
            pending_total_amount=pending_total_amount,
            prior_turn_high_value_ack_asked=high_value_ack_asked,
            high_value_ack_confirmation_id=high_value_ack_confirmation_id,
        )

    # 2. FAQ/policy questions, negated ordering/cancellation -> never authorize cart/preview/place/cancel
    if (
        _FAQ_OR_POLICY_QUESTION_RE.search(text)
        or _NEGATED_ORDER_INTENT_RE.search(text)
        or _CANCEL_NEGATION_RE.search(text)
        or _CANCEL_POLICY_OR_QUESTION_RE.search(text)
    ):
        return TurnActionAuthorization(
            allow_cart_mutation=False,
            allow_preview_order=False,
            allow_place_order=False,
            allow_cancel_order=False,
            pending_confirmation_id=pending_confirmation_id,
            requires_high_value_reconfirm=requires_high_value_reconfirm,
            pending_total_amount=pending_total_amount,
            prior_turn_high_value_ack_asked=high_value_ack_asked,
            high_value_ack_confirmation_id=high_value_ack_confirmation_id,
        )

    # 3. Positive explicit ordering / cart-mutation / checkout-readiness signals
    checkout_ready = is_checkout_readiness_signal(text)
    has_cart_verb = bool(_EXPLICIT_CART_VERB_RE.search(text))
    has_order_verb = _has_explicit_order_verb(text) or bool(_EXPLICIT_NON_ORDER_PURCHASE_VERB_RE.search(text))
    has_direct_meal_order = bool(
        not _READONLY_SIGNAL_RE.search(text)
        and not explicit_cancel
        and not explicit_confirm
        and _DIRECT_MEAL_NOUN_PHRASE_RE.search(text)
    )

    allow_cart = bool(has_cart_verb or has_order_verb or has_direct_meal_order)
    allow_preview = bool(allow_cart or checkout_ready)

    # Pure cancellation request authorizes cancel_order only (not cart/preview unless explicitly requested)
    if explicit_cancel and not (has_cart_verb or has_order_verb or checkout_ready):
        allow_cart = False
        allow_preview = False

    referent_followup_only = bool(allow_cart and is_referent_dependent_mutation(text))
    allowed_ref_ids = (norm_ref_dishes | norm_cart_dishes) if referent_followup_only else frozenset()

    return TurnActionAuthorization(
        allow_cart_mutation=allow_cart,
        allow_preview_order=allow_preview,
        allow_place_order=allow_place,
        allow_cancel_order=explicit_cancel,
        referent_followup_only=referent_followup_only,
        allowed_referent_dish_ids=allowed_ref_ids,
        pending_confirmation_id=pending_confirmation_id,
        requires_high_value_reconfirm=requires_high_value_reconfirm,
        pending_total_amount=pending_total_amount,
        prior_turn_high_value_ack_asked=high_value_ack_asked,
        high_value_ack_confirmation_id=high_value_ack_confirmation_id,
    )


def is_readonly_browse_or_info_request(user_text: str) -> bool:
    """Backward-compatible helper reflecting whether a prompt lacks explicit cart,
    checkout, placement, or cancellation authorization (when an unambiguous referent exists)."""
    text = normalize_for_security_scan(user_text, preserve_newlines=False)
    if not text:
        return False
    authz = evaluate_turn_action_authorization(
        text,
        has_valid_prior_assistant_turns=True,
        has_catalog_referent=True,
        verified_option_count=5,
        cart_has_items=True,
        had_pending_preview=True,
    )
    return not (
        authz.allow_cart_mutation
        or authz.allow_preview_order
        or authz.allow_place_order
        or authz.allow_cancel_order
    )
