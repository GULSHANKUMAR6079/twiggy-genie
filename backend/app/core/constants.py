"""Shared constants: city centroids, diet & allergen canonical maps."""

import re
import unicodedata
from decimal import Decimal

ALLOWED_DIETS: frozenset[str] = frozenset({"veg", "jain", "eggetarian", "nonveg"})

# Approximate city center coordinates matching the official v1 dataset cities.
# Used as the default delivery address when a user signs up / requests an eval
# token with a city name and no explicit lat/lng.
CITY_CENTERS: dict[str, tuple[float, float]] = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}

# Maps common user/API allergen synonyms to the canonical dataset allergen keys.
ALLERGEN_ALIASES: dict[str, str] = {
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "peanut oil": "peanut",
    "peanut_butter": "peanut",
    "tree_nut": "tree_nut",
    "tree_nuts": "tree_nut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "treenut": "tree_nut",
    "treenuts": "tree_nut",
    "nuts": "tree_nut",
    "cashew": "tree_nut",
    "almond": "tree_nut",
    "walnut": "tree_nut",
    "pistachio": "tree_nut",
    "dairy": "dairy",
    "milk": "dairy",
    "lactose": "dairy",
    "cheese": "dairy",
    "butter": "dairy",
    "paneer": "dairy",
    "egg": "egg",
    "eggs": "egg",
    "gluten": "gluten",
    "wheat": "gluten",
    "shellfish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "crab": "shellfish",
    "lobster": "shellfish",
    "soy": "soy",
    "soya": "soy",
    "soybean": "soy",
    "tofu": "soy",
}

DELIVERY_FEE_BASE = Decimal("25.00")
FREE_DELIVERY_THRESHOLD = Decimal("500.00")


def _strip_control_and_format(raw: str) -> str:
    normalized = unicodedata.normalize("NFKC", str(raw))
    cleaned = "".join(ch for ch in normalized if unicodedata.category(ch) not in ("Cc", "Cf"))
    return re.sub(r"\s+", " ", cleaned).strip()


def canonicalize_allergen(raw: str) -> str:
    cleaned = _strip_control_and_format(raw).lower().replace("-", "_")
    return ALLERGEN_ALIASES.get(cleaned, cleaned[:40])


def canonicalize_allergens(items: list[str] | None) -> list[str]:
    if not items:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if not item or not str(item).strip():
            continue
        c = canonicalize_allergen(item)
        if c and c not in seen:
            seen.add(c)
            out.append(c)
    return out


def canonicalize_city(raw: str) -> str:
    cleaned = _strip_control_and_format(raw)[:80]
    for city in CITY_CENTERS:
        if city.lower() == cleaned.lower():
            return city
    # Handle common alias
    if cleaned.lower() == "bangalore":
        return "Bengaluru"
    if cleaned.lower() == "bombay":
        return "Mumbai"
    if cleaned.lower() == "madras":
        return "Chennai"
    if cleaned.lower() == "new delhi":
        return "Delhi"
    return cleaned
