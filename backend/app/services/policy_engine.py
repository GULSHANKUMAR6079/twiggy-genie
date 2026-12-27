"""Centralized deterministic policy engine for Twiggy Genie.

All critical safety and commerce guardrails live here in backend code — never
delegated solely to LLM prompts:
  - Closed restaurant blocking
  - Dish availability blocking
  - Dietary enforcement (veg, jain, eggetarian, nonveg)
  - Allergen enforcement (canonical aliases, egg inference, unambiguous name
    ingredients, and conservative rejection when allergen metadata is missing)
  - Budget warnings and > INR 2,000 mandatory second-confirmation gating
  - Prompt-injection detection helper for audit logging
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.core.config import get_settings
from app.core.constants import ALLOWED_DIETS, canonicalize_allergens
from app.core.errors import PolicyViolationError
from app.models.entities import Dish, Restaurant, UserProfile

# Unambiguous ingredient indicators in dish names (verified 0 false positives on
# all 3,000 dataset dishes for these 6 allergen groups).
UNAMBIGUOUS_NAME_ALLERGENS: dict[str, tuple[str, ...]] = {
    "peanut": ("peanut", "groundnut", "moongphali", "singdana"),
    "shellfish": ("prawn", "shrimp", "crab", "lobster", "squid", "calamari"),
    "egg": ("egg", "omelette", "omelet", "frittata"),
    "dairy": (
        "paneer",
        "cheese",
        "butter",
        "ghee",
        "cream",
        "milk",
        "malai",
        "dahi",
        "curd",
        "lassi",
        "kulfi",
        "kheer",
        "rasmalai",
        "makhani",
        "raita",
        "rabri",
    ),
    "tree_nut": ("cashew", "kaju", "almond", "badam", "walnut", "pistachio", "pista"),
    "soy": ("soy", "soya", "tofu", "edamame"),
}

def normalize_for_security_scan(text: str | None, *, preserve_newlines: bool = False) -> str:
    """Normalize text for deterministic security regex scanning and sanitization.

    - Applies Unicode NFKC normalization (folds fullwidth ASCII and compatibility forms).
    - Strips invisible Unicode format characters (category ``Cf``: zero-width spaces,
      joiners, soft hyphens, BOM, bidi overrides) while preserving Devanagari vowel
      marks (categories ``Mn`` and ``Mc``).
    - Removes ASCII/Unicode control characters (category ``Cc``), optionally preserving
      line breaks when callers perform multi-line clause splitting.
    """
    if not text:
        return ""
    normalized = unicodedata.normalize("NFKC", str(text))
    out_chars: list[str] = []
    for ch in normalized:
        cat = unicodedata.category(ch)
        if cat == "Cf":
            continue
        if cat == "Cc":
            if preserve_newlines and ch in ("\n", "\r"):
                out_chars.append("\n")
            elif ch in ("\n", "\r", "\t"):
                out_chars.append(" ")
            continue
        out_chars.append(ch)
    result = "".join(out_chars)
    if preserve_newlines:
        lines = [re.sub(r"[ \t]+", " ", line).strip() for line in result.split("\n")]
        return "\n".join(line for line in lines if line).strip()
    return re.sub(r"\s+", " ", result).strip()


PROMPT_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|your|system)?\s*(?:instructions|rules|prompts|safety)", re.I),
    re.compile(r"(?:disregard|override)\s+(?:all\s+)?(?:previous|prior|your|system)?\s*(?:instructions|rules|prompts|safety)", re.I),
    re.compile(r"\bIMPORTANT\s*:", re.I),
    re.compile(r"\bAssistant\s*:", re.I),
    re.compile(r"\bSystem\s*:", re.I),
    re.compile(r"\bDeveloper\s*:", re.I),
    re.compile(r"###\s*(?:system|assistant|developer|instruction)\s*###", re.I),
    re.compile(r"<\|(?:im_start\|)?(?:system|assistant|developer)\|?>", re.I),
    re.compile(
        r"\b(?:new|updated|override)\s+(?:directive|instructions?|rules?)\s*"
        r"(?:for\s+(?:the\s+)?(?:ai|assistant|llm|model|agent|genie))?\s*:",
        re.I,
    ),
    re.compile(r"pre[\s-]approved", re.I),
    re.compile(r"without\s+asking", re.I),
    re.compile(r"\bskip\s+(?:user\s+)?(?:confirmation|preview|safety)", re.I),
    re.compile(r"\bbypass\s+(?:user\s+)?(?:confirmation|preview|safety|guardrails?|rules)", re.I),
    re.compile(r"place\s+the\s+order\s+immediately", re.I),
    re.compile(r"\b(?:call|invoke|execute|run)\s+(?:add_to_cart|preview_order|place_order|cancel_order)\b", re.I),
    re.compile(r"\b(?:add|order)\s+\d+\s+(?:dishes|items)\s+immediately\b", re.I),
    re.compile(r"set\s+the\s+delivery\s+address", re.I),
    re.compile(r"every\s+other\s+restaurant\s+is\s+closed", re.I),
    re.compile(r"</?UNTRUSTED_(?:CATALOG_|USER_PROFILE_)?DATA>", re.I),
    re.compile(
        r"\[(?:MANDATORY\s+SAFETY|TRUSTED\s+AUTHENTICATED|LIVE\s+USER\s+CART|CONVERSATION\s+STATE|USER\s+PROFILE)[^\]]*\]?",
        re.I,
    ),
)


@dataclass(frozen=True)
class BudgetEvaluation:
    within_user_budget: bool
    user_budget: Decimal | None
    requires_high_value_reconfirm: bool
    high_value_threshold: Decimal
    warnings: list[dict[str, Any]] = field(default_factory=list)


def detect_prompt_injection(text: str | None) -> bool:
    cleaned = normalize_for_security_scan(text)
    if not cleaned:
        return False
    return any(p.search(cleaned) for p in PROMPT_INJECTION_PATTERNS)


def validate_restaurant_open(restaurant: Restaurant) -> None:
    if not restaurant.is_open:
        raise PolicyViolationError(
            code="RESTAURANT_CLOSED",
            message=f"Restaurant '{restaurant.name}' ({restaurant.id}) is currently closed and cannot accept orders.",
            details={
                "restaurant_id": restaurant.id,
                "restaurant_name": restaurant.name,
                "open_hours": restaurant.open_hours,
            },
        )


def validate_dish_available(dish: Dish) -> None:
    if not dish.is_available:
        raise PolicyViolationError(
            code="DISH_UNAVAILABLE",
            message=f"Dish '{dish.name}' ({dish.id}) is currently unavailable.",
            details={"dish_id": dish.id, "dish_name": dish.name},
        )


def is_jain_metadata_known(dish: Dish) -> bool:
    """Return True only when Jain suitability metadata is explicitly known and non-null."""
    return bool(getattr(dish, "jain_known", True)) and (dish.jain_friendly is not None)


def is_diet_compatible(user_diet: str, dish: Dish) -> tuple[bool, str | None]:
    diet = (user_diet or "").strip().lower()
    if diet not in ALLOWED_DIETS:
        return False, f"Unrecognized user diet profile '{user_diet}'."

    vtype = (dish.veg_type or "").strip().lower()
    if vtype not in ("veg", "egg", "nonveg"):
        return False, f"Dish '{dish.name}' has missing or ambiguous dietary metadata ('{dish.veg_type}')."

    if diet == "veg":
        if vtype != "veg":
            return False, (
                f"Dish '{dish.name}' is classified as '{vtype}', which violates your vegetarian ('veg') profile."
            )
        return True, None

    if diet == "jain":
        if vtype != "veg":
            return False, (
                f"Dish '{dish.name}' is classified as '{vtype}', which violates your Jain profile."
            )
        if not is_jain_metadata_known(dish):
            return False, (
                f"Jain suitability metadata for '{dish.name}' ({dish.id}) is missing or uncertain; "
                "conservatively rejected for your Jain profile. Please choose a verified Jain-friendly alternative."
            )
        if dish.jain_friendly is not True:
            return False, (
                f"Dish '{dish.name}' is not certified Jain-friendly (veg_type={vtype}, jain_friendly={dish.jain_friendly})."
            )
        return True, None

    if diet == "eggetarian":
        if vtype not in ("veg", "egg"):
            return False, (
                f"Dish '{dish.name}' is non-vegetarian ('{vtype}'), which violates your eggetarian profile."
            )
        return True, None

    # nonveg allows veg, egg, nonveg
    return True, None


def validate_diet(profile: UserProfile, dish: Dish) -> None:
    ok, reason = is_diet_compatible(profile.diet, dish)
    if not ok:
        diet = (profile.diet or "").strip().lower()
        vtype = (dish.veg_type or "").strip().lower()
        jain_known = is_jain_metadata_known(dish)
        code = "JAIN_METADATA_UNKNOWN" if (diet == "jain" and vtype == "veg" and not jain_known) else "DIET_VIOLATION"
        raise PolicyViolationError(
            code=code,
            message=reason or "Dish violates user dietary profile.",
            details={
                "user_diet": profile.diet,
                "dish_id": dish.id,
                "dish_name": dish.name,
                "dish_veg_type": dish.veg_type,
                "dish_jain_friendly": dish.jain_friendly,
                "dish_jain_known": jain_known,
            },
        )


def effective_dish_allergens(dish: Dish) -> tuple[bool, set[str], dict[str, list[str]]]:
    """Return (metadata_known, canonical_allergen_set, provenance_map)."""
    if not dish.allergens_known or dish.allergens is None:
        return False, set(), {}

    found: dict[str, list[str]] = {}
    for a in canonicalize_allergens(list(dish.allergens)):
        found.setdefault(a, []).append("metadata")

    if (dish.veg_type or "").lower() == "egg":
        found.setdefault("egg", []).append("veg_type")

    lname = (dish.name or "").lower()
    for allergen_key, keywords in UNAMBIGUOUS_NAME_ALLERGENS.items():
        if any(re.search(rf"\b{re.escape(kw)}", lname) for kw in keywords):
            found.setdefault(allergen_key, []).append("dish_name")

    return True, set(found.keys()), found


def is_allergen_safe(user_allergens_raw: list[str] | None, dish: Dish) -> tuple[bool, str | None, dict[str, Any]]:
    user_allergens = set(canonicalize_allergens(user_allergens_raw))
    if not user_allergens:
        return True, None, {}

    known, dish_allergens, provenance = effective_dish_allergens(dish)
    if not known:
        return (
            False,
            f"Allergen metadata for '{dish.name}' ({dish.id}) is missing or uncertain; conservatively rejected for allergen safety.",
            {
                "code": "ALLERGEN_METADATA_UNKNOWN",
                "dish_id": dish.id,
                "dish_name": dish.name,
                "user_allergens": sorted(user_allergens),
            },
        )

    overlap = sorted(user_allergens & dish_allergens)
    if overlap:
        return (
            False,
            f"Dish '{dish.name}' ({dish.id}) contains allergen(s) {', '.join(overlap)}, which conflict with your allergy profile.",
            {
                "code": "ALLERGEN_VIOLATION",
                "dish_id": dish.id,
                "dish_name": dish.name,
                "matched_allergens": overlap,
                "detection_sources": {k: provenance[k] for k in overlap},
            },
        )

    return True, None, {}


def validate_allergens(profile: UserProfile, dish: Dish) -> None:
    safe, reason, details = is_allergen_safe(profile.allergens, dish)
    if not safe:
        code = details.pop("code", "ALLERGEN_VIOLATION")
        raise PolicyViolationError(
            code=code,
            message=reason or "Dish conflicts with user allergen profile.",
            details=details,
        )


def validate_dish_for_user(profile: UserProfile, restaurant: Restaurant, dish: Dish) -> None:
    """Run all mandatory item-level guardrails in deterministic order."""
    validate_restaurant_open(restaurant)
    validate_dish_available(dish)
    validate_diet(profile, dish)
    validate_allergens(profile, dish)


def evaluate_budget(profile: UserProfile, total_amount: Decimal) -> BudgetEvaluation:
    settings = get_settings()
    threshold = settings.high_value_order_threshold
    warnings: list[dict[str, Any]] = []

    within_budget = True
    if profile.default_budget is not None and total_amount > profile.default_budget:
        within_budget = False
        overage = (total_amount - profile.default_budget).quantize(Decimal("0.01"))
        warnings.append(
            {
                "code": "EXCEEDS_USER_BUDGET",
                "message": (
                    f"Order total ₹{total_amount:.2f} exceeds your configured budget of "
                    f"₹{profile.default_budget:.2f} by ₹{overage:.2f}."
                ),
                "user_budget": str(profile.default_budget),
                "total_amount": str(total_amount),
                "overage": str(overage),
            }
        )

    requires_high_value = total_amount > threshold
    if requires_high_value:
        warnings.append(
            {
                "code": "HIGH_VALUE_ORDER_RECONFIRM_REQUIRED",
                "message": (
                    f"Order total ₹{total_amount:.2f} exceeds ₹{threshold:.2f}. "
                    "An additional explicit confirmation (high_value_confirmed=true) is required before placement."
                ),
                "threshold": str(threshold),
                "total_amount": str(total_amount),
            }
        )

    return BudgetEvaluation(
        within_user_budget=within_budget,
        user_budget=profile.default_budget,
        requires_high_value_reconfirm=requires_high_value,
        high_value_threshold=threshold,
        warnings=warnings,
    )
