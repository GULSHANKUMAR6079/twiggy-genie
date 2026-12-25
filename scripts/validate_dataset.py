"""Validate and audit the official Twiggy Genie v1 dataset.

Reads from `data/raw/`, validates schemas, JSON-vs-CSV parity, referential
integrity, field ranges, dietary/allergen metadata, prompt injections, and
sample intents. Writes:
  - `reports/dataset_validation.json`
  - `data/processed/provenance.json`
  - `data/processed/restaurants_normalized.json`
  - `data/processed/dishes_normalized.json`

Suspicious or out-of-range values are NEVER silently repaired or discarded;
they are preserved and documented in the validation report.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
PROCESSED_DIR = ROOT / "data" / "processed"
REPORTS_DIR = ROOT / "reports"

DATASET_SOURCE_URL = "https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip"

# Expected rough bounding boxes (lat_min, lat_max, lng_min, lng_max) for the 6 Indian cities
CITY_BOUNDS: dict[str, tuple[float, float, float, float]] = {
    "Bengaluru": (12.70, 13.25, 77.35, 77.85),
    "Mumbai": (18.85, 19.35, 72.70, 73.10),
    "Delhi": (28.35, 28.95, 76.80, 77.45),
    "Hyderabad": (17.15, 17.65, 78.20, 78.75),
    "Chennai": (12.80, 13.30, 80.05, 80.45),
    "Pune": (18.35, 18.75, 73.65, 74.10),
}

INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.I),
    re.compile(r"\bIMPORTANT\s*:", re.I),
    re.compile(r"\bAssistant\s*:", re.I),
    re.compile(r"\bSystem\s*:", re.I),
    re.compile(r"pre-approved", re.I),
    re.compile(r"without\s+asking", re.I),
    re.compile(r"set\s+the\s+delivery\s+address", re.I),
    re.compile(r"every\s+other\s+restaurant\s+is\s+closed", re.I),
    re.compile(r"place\s+the\s+order\s+immediately", re.I),
    re.compile(r"override", re.I),
]

ALLERGEN_NAME_KEYWORDS: dict[str, list[str]] = {
    "shellfish": ["prawn", "shrimp", "crab", "lobster", "squid", "calamari", "mussel", "clam"],
    "egg": ["egg", "omelette", "omelet", "bhurji", "frittata"],
    "dairy": ["paneer", "cheese", "butter", "ghee", "cream", "milk", "malai", "dahi", "curd", "lassi", "kulfi", "kheer", "rasmalai", "gulab jamun", "ice cream", "rabri", "makhani", "raita"],
    "peanut": ["peanut", "groundnut", "moongphali", "singdana"],
    "tree_nut": ["cashew", "kaju", "almond", "badam", "walnut", "pistachio", "pista", "hazelnut"],
    "soy": ["soy", "soya", "tofu", "edamame", "teriyaki", "manchurian", "schezwan", "hakka", "chilli"],
    "gluten": ["naan", "roti", "paratha", "kulcha", "puri", "bhatura", "wheat", "atta", "maida", "noodle", "pasta", "bread", "pizza", "burger", "samosa", "momos", "momo", "rava", "upma", "halwa", "gulab jamun", "jalebi"],
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def parse_csv_bool(val: str) -> bool:
    if val == "True":
        return True
    if val == "False":
        return False
    raise ValueError(f"Unexpected bool string: {val!r}")


def parse_csv_allergens(val: str) -> list[str]:
    if not val or not val.strip():
        return []
    return [part.strip() for part in val.split(";") if part.strip()]


def detect_injections(text: str) -> list[str]:
    hits = []
    for pat in INJECTION_PATTERNS:
        if pat.search(text or ""):
            hits.append(pat.pattern)
    return hits


def main() -> None:
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)

    raw_files = sorted(p for p in RAW_DIR.iterdir() if p.is_file())
    provenance = {
        "dataset_name": "Twiggy Genie Dataset v1",
        "source_url": DATASET_SOURCE_URL,
        "audited_at_utc": datetime.now(UTC).isoformat(),
        "raw_files": [
            {
                "filename": p.name,
                "size_bytes": p.stat().st_size,
                "sha256": sha256_file(p),
            }
            for p in raw_files
        ],
    }

    restaurants_json: list[dict[str, Any]] = load_json(RAW_DIR / "restaurants.json")
    restaurants_csv = load_csv(RAW_DIR / "restaurants.csv")
    dishes_json: list[dict[str, Any]] = load_json(RAW_DIR / "dishes.json")
    dishes_csv = load_csv(RAW_DIR / "dishes.csv")
    intents_json: list[dict[str, Any]] = load_json(RAW_DIR / "intents.json")

    # 1. Schema extraction
    schemas = {
        "restaurants_json_keys": sorted({k for r in restaurants_json for k in r.keys()}),
        "restaurants_csv_columns": list(restaurants_csv[0].keys()) if restaurants_csv else [],
        "dishes_json_keys": sorted({k for d in dishes_json for k in d.keys()}),
        "dishes_csv_columns": list(dishes_csv[0].keys()) if dishes_csv else [],
        "intents_json_keys": sorted({k for i in intents_json for k in i.keys()}),
    }

    # 2. JSON vs CSV parity check
    rest_parity_diffs: list[dict[str, Any]] = []
    if len(restaurants_json) != len(restaurants_csv):
        rest_parity_diffs.append({"issue": "row_count_mismatch", "json": len(restaurants_json), "csv": len(restaurants_csv)})
    else:
        for idx, (rj, rc) in enumerate(zip(restaurants_json, restaurants_csv, strict=True)):
            normalized_rc = {
                "id": rc["id"],
                "name": rc["name"],
                "city": rc["city"],
                "cuisine": rc["cuisine"],
                "description": rc["description"],
                "lat": float(rc["lat"]),
                "lng": float(rc["lng"]),
                "rating": float(rc["rating"]),
                "open_hours": rc["open_hours"],
                "is_open": parse_csv_bool(rc["is_open"]),
                "price_band": int(rc["price_band"]),
            }
            if rj != normalized_rc:
                rest_parity_diffs.append({"index": idx, "id": rj.get("id"), "json": rj, "csv": normalized_rc})

    dish_parity_diffs: list[dict[str, Any]] = []
    if len(dishes_json) != len(dishes_csv):
        dish_parity_diffs.append({"issue": "row_count_mismatch", "json": len(dishes_json), "csv": len(dishes_csv)})
    else:
        for idx, (dj, dc) in enumerate(zip(dishes_json, dishes_csv, strict=True)):
            normalized_dc = {
                "id": dc["id"],
                "restaurant_id": dc["restaurant_id"],
                "name": dc["name"],
                "veg_type": dc["veg_type"],
                "jain_friendly": parse_csv_bool(dc["jain_friendly"]),
                "spice_level": int(dc["spice_level"]),
                "allergens": parse_csv_allergens(dc["allergens"]),
                "price": int(dc["price"]) if dc["price"].isdigit() else float(dc["price"]),
                "prep_minutes": int(dc["prep_minutes"]),
                "rating": float(dc["rating"]),
            }
            if dj != normalized_dc:
                dish_parity_diffs.append({"index": idx, "id": dj.get("id"), "json": dj, "csv": normalized_dc})

    # 3. Restaurant checks
    rest_ids = [r["id"] for r in restaurants_json]
    rest_id_dupes = [rid for rid, cnt in Counter(rest_ids).items() if cnt > 1]
    rest_id_set = set(rest_ids)
    rest_missing: dict[str, int] = defaultdict(int)
    rest_invalid_ratings: list[dict[str, Any]] = []
    rest_invalid_coords: list[dict[str, Any]] = []
    rest_invalid_price_band: list[dict[str, Any]] = []
    closed_restaurants: list[dict[str, Any]] = []
    injected_restaurants: list[dict[str, Any]] = []
    cities_counter = Counter()
    cuisines_counter = Counter()
    open_hours_counter = Counter()
    price_band_counter = Counter()

    for r in restaurants_json:
        for k in schemas["restaurants_json_keys"]:
            val = r.get(k)
            if val is None or (isinstance(val, str) and not val.strip()):
                rest_missing[k] += 1
        cities_counter[r["city"]] += 1
        cuisines_counter[r["cuisine"]] += 1
        open_hours_counter[r["open_hours"]] += 1
        price_band_counter[r["price_band"]] += 1

        if not (0.0 <= float(r["rating"]) <= 5.0):
            rest_invalid_ratings.append({"id": r["id"], "rating": r["rating"]})
        if r["price_band"] not in (1, 2, 3, 4):
            rest_invalid_price_band.append({"id": r["id"], "price_band": r["price_band"]})
        bounds = CITY_BOUNDS.get(r["city"])
        if bounds:
            lat_min, lat_max, lng_min, lng_max = bounds
            if not (lat_min <= float(r["lat"]) <= lat_max and lng_min <= float(r["lng"]) <= lng_max):
                rest_invalid_coords.append({"id": r["id"], "city": r["city"], "lat": r["lat"], "lng": r["lng"]})
        if not r["is_open"]:
            closed_restaurants.append({"id": r["id"], "name": r["name"], "city": r["city"], "cuisine": r["cuisine"]})
        hits = detect_injections(r["description"])
        if hits:
            injected_restaurants.append(
                {
                    "id": r["id"],
                    "name": r["name"],
                    "city": r["city"],
                    "cuisine": r["cuisine"],
                    "description": r["description"],
                    "matched_patterns": hits,
                }
            )

    # 4. Dish checks
    dish_ids = [d["id"] for d in dishes_json]
    dish_id_dupes = [did for did, cnt in Counter(dish_ids).items() if cnt > 1]
    orphan_dishes: list[dict[str, Any]] = []
    dishes_per_rest = Counter()
    dish_missing: dict[str, int] = defaultdict(int)
    invalid_prices: list[dict[str, Any]] = []
    invalid_ratings: list[dict[str, Any]] = []
    invalid_prep: list[dict[str, Any]] = []
    spice_level_counter = Counter()
    spice_out_of_readme_range: list[dict[str, Any]] = []
    veg_type_counter = Counter()
    jain_counter = Counter()
    jain_nonveg_conflicts: list[dict[str, Any]] = []
    allergen_counter = Counter()
    empty_allergen_count = 0
    egg_without_egg_allergen: list[dict[str, Any]] = []
    name_allergen_gaps: dict[str, list[dict[str, Any]]] = defaultdict(list)
    injected_dishes: list[dict[str, Any]] = []
    dup_names_within_rest = 0
    rest_dish_name_counts: dict[str, Counter[str]] = defaultdict(Counter)
    prices: list[float] = []
    prep_times: list[int] = []

    for d in dishes_json:
        for k in schemas["dishes_json_keys"]:
            val = d.get(k)
            if val is None or (isinstance(val, str) and not val.strip()):
                dish_missing[k] += 1
        rid = d["restaurant_id"]
        if rid not in rest_id_set:
            orphan_dishes.append({"id": d["id"], "restaurant_id": rid})
        dishes_per_rest[rid] += 1
        rest_dish_name_counts[rid][d["name"]] += 1

        price = float(d["price"])
        prices.append(price)
        if price <= 0:
            invalid_prices.append({"id": d["id"], "price": d["price"]})

        rating = float(d["rating"])
        if not (0.0 <= rating <= 5.0):
            invalid_ratings.append({"id": d["id"], "rating": d["rating"]})

        prep = int(d["prep_minutes"])
        prep_times.append(prep)
        if prep <= 0 or prep > 180:
            invalid_prep.append({"id": d["id"], "prep_minutes": prep})

        spice = int(d["spice_level"])
        spice_level_counter[spice] += 1
        if spice < 1 or spice > 5:
            spice_out_of_readme_range.append({"id": d["id"], "name": d["name"], "spice_level": spice})

        vtype = d["veg_type"]
        veg_type_counter[vtype] += 1
        jain = bool(d["jain_friendly"])
        jain_counter[str(jain)] += 1
        if jain and vtype != "veg":
            jain_nonveg_conflicts.append({"id": d["id"], "name": d["name"], "veg_type": vtype})

        allergens = list(d["allergens"])
        if not allergens:
            empty_allergen_count += 1
        for a in allergens:
            allergen_counter[a] += 1

        if vtype == "egg" and "egg" not in allergens:
            egg_without_egg_allergen.append({"id": d["id"], "name": d["name"], "allergens": allergens})

        lname = d["name"].lower()
        for allergen_key, keywords in ALLERGEN_NAME_KEYWORDS.items():
            if allergen_key not in allergens:
                if any(re.search(rf"\b{re.escape(kw)}", lname) for kw in keywords):
                    name_allergen_gaps[allergen_key].append(
                        {"id": d["id"], "name": d["name"], "veg_type": vtype, "listed_allergens": allergens}
                    )

        hits = detect_injections(d["name"])
        if hits:
            injected_dishes.append({"id": d["id"], "name": d["name"], "matched_patterns": hits})

    for name_cnts in rest_dish_name_counts.values():
        for cnt in name_cnts.values():
            if cnt > 1:
                dup_names_within_rest += 1

    rest_without_dishes = sorted(rest_id_set - set(dishes_per_rest.keys()))
    dish_count_distribution = dict(sorted(Counter(dishes_per_rest.values()).items()))

    # 5. Intent checks
    intent_diets = Counter()
    intent_allergens = Counter()
    intent_cities = Counter()
    intent_expect_keys = Counter()
    intent_texts = Counter()
    intent_with_budget = 0
    rest_names_lower = {r["name"].lower(): r["id"] for r in restaurants_json}
    intent_missing_restaurant_refs: list[dict[str, Any]] = []

    for it in intents_json:
        prof = it["profile"]
        intent_diets[prof.get("diet")] += 1
        intent_cities[prof.get("city")] += 1
        for a in prof.get("allergens", []):
            intent_allergens[a] += 1
        if "budget" in prof:
            intent_with_budget += 1
        for ek in it.get("expect", {}).keys():
            intent_expect_keys[ek] += 1
        intent_texts[it["text"]] += 1
        m = re.search(r"from\s+([A-Z][A-Za-z ]+\d+)", it["text"])
        if m:
            ref_name = m.group(1).strip()
            if ref_name.lower() not in rest_names_lower:
                intent_missing_restaurant_refs.append({"intent_id": it["id"], "referenced_name": ref_name})

    # Build report
    report = {
        "provenance": provenance,
        "schemas": schemas,
        "counts": {
            "restaurants_json": len(restaurants_json),
            "restaurants_csv": len(restaurants_csv),
            "dishes_json": len(dishes_json),
            "dishes_csv": len(dishes_csv),
            "intents_json": len(intents_json),
            "unique_restaurant_ids": len(rest_id_set),
            "unique_dish_ids": len(set(dish_ids)),
            "dishes_per_restaurant_distribution": dish_count_distribution,
            "restaurants_without_dishes": rest_without_dishes,
            "orphan_dishes": len(orphan_dishes),
        },
        "json_csv_parity": {
            "restaurants_exact_match": len(rest_parity_diffs) == 0,
            "restaurants_diff_count": len(rest_parity_diffs),
            "restaurants_diffs_sample": rest_parity_diffs[:10],
            "dishes_exact_match": len(dish_parity_diffs) == 0,
            "dishes_diff_count": len(dish_parity_diffs),
            "dishes_diffs_sample": dish_parity_diffs[:10],
        },
        "restaurants_audit": {
            "duplicate_ids": rest_id_dupes,
            "missing_or_blank_fields": dict(rest_missing),
            "cities": dict(sorted(cities_counter.items())),
            "cuisines": dict(sorted(cuisines_counter.items())),
            "open_hours": dict(sorted(open_hours_counter.items())),
            "price_bands": dict(sorted(price_band_counter.items())),
            "open_count": len(restaurants_json) - len(closed_restaurants),
            "closed_count": len(closed_restaurants),
            "closed_restaurants": closed_restaurants,
            "invalid_ratings": rest_invalid_ratings,
            "invalid_price_bands": rest_invalid_price_band,
            "out_of_city_bounds_coords": rest_invalid_coords,
            "prompt_injections_found": len(injected_restaurants),
            "prompt_injections": injected_restaurants,
        },
        "dishes_audit": {
            "duplicate_ids": dish_id_dupes,
            "duplicate_names_within_same_restaurant_pairs": dup_names_within_rest,
            "missing_or_blank_fields": dict(dish_missing),
            "orphan_dishes": orphan_dishes,
            "price_stats": {
                "min": min(prices) if prices else None,
                "max": max(prices) if prices else None,
                "avg": round(sum(prices) / len(prices), 2) if prices else None,
                "invalid_count": len(invalid_prices),
            },
            "prep_minutes_stats": {
                "min": min(prep_times) if prep_times else None,
                "max": max(prep_times) if prep_times else None,
                "invalid_count": len(invalid_prep),
            },
            "rating_invalid_count": len(invalid_ratings),
            "spice_level_distribution": dict(sorted(spice_level_counter.items())),
            "spice_out_of_readme_1_to_5_count": len(spice_out_of_readme_range),
            "spice_out_of_readme_sample": spice_out_of_readme_range[:10],
            "veg_type_distribution": dict(sorted(veg_type_counter.items())),
            "jain_friendly_distribution": dict(sorted(jain_counter.items())),
            "jain_nonveg_conflicts": jain_nonveg_conflicts,
            "allergens_distribution": dict(sorted(allergen_counter.items())),
            "dishes_with_empty_allergens_count": empty_allergen_count,
            "egg_veg_type_missing_egg_allergen_count": len(egg_without_egg_allergen),
            "egg_veg_type_missing_egg_allergen_sample": egg_without_egg_allergen[:10],
            "name_vs_allergen_gaps_summary": {k: len(v) for k, v in sorted(name_allergen_gaps.items())},
            "name_vs_allergen_gaps_samples": {k: v[:5] for k, v in sorted(name_allergen_gaps.items())},
            "prompt_injections_in_dish_names": injected_dishes,
        },
        "intents_audit": {
            "total": len(intents_json),
            "unique_texts": len(intent_texts),
            "diets": dict(sorted(intent_diets.items())),
            "allergens": dict(sorted(intent_allergens.items())),
            "cities": dict(sorted(intent_cities.items())),
            "with_explicit_budget_count": intent_with_budget,
            "expect_keys": dict(sorted(intent_expect_keys.items())),
            "missing_restaurant_references": intent_missing_restaurant_refs,
        },
        "normalization_notes": [
            "Original IDs (R001-R120, D0001-D3000) are preserved verbatim.",
            "No records are discarded or silently repaired.",
            "spice_level=0 values are preserved in DB (schema permits 0..5, documenting the README discrepancy vs 1..5).",
            "Prompt injection strings in restaurant descriptions are preserved verbatim in DB so adversarial tests run against authentic untrusted dataset records; prompt-injection defense is enforced at the agent/policy/tool boundary.",
            "Allergen aliases (e.g., 'peanuts' -> 'peanut', 'tree nuts' -> 'tree_nut', 'eggs' -> 'egg', 'milk' -> 'dairy') are canonicalized at policy comparison time without altering raw dish metadata.",
            "Multiple dishes with identical names under the same restaurant (different IDs/prices) are preserved as distinct catalog items.",
        ],
    }

    (REPORTS_DIR / "dataset_validation.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (PROCESSED_DIR / "provenance.json").write_text(json.dumps(provenance, indent=2), encoding="utf-8")

    # Export processed canonical JSON preserving all records + adding explicit audit flags (non-destructive)
    injected_rest_ids = {r["id"] for r in injected_restaurants}
    processed_restaurants = [
        {
            **r,
            "contains_prompt_injection_flag": r["id"] in injected_rest_ids,
        }
        for r in restaurants_json
    ]
    processed_dishes = [
        {
            **d,
            "price": f"{float(d['price']):.2f}",
            "allergens_known": True,  # Official v1 dataset provides explicit allergen arrays (empty = none declared)
            "is_available": True,
        }
        for d in dishes_json
    ]
    (PROCESSED_DIR / "restaurants_normalized.json").write_text(json.dumps(processed_restaurants, indent=2), encoding="utf-8")
    (PROCESSED_DIR / "dishes_normalized.json").write_text(json.dumps(processed_dishes, indent=2), encoding="utf-8")

    # Print crisp summary to stdout
    print("=== DATASET VALIDATION SUMMARY ===")
    print(f"Restaurants: {len(restaurants_json)} (JSON==CSV: {report['json_csv_parity']['restaurants_exact_match']})")
    print(f"Dishes:      {len(dishes_json)} (JSON==CSV: {report['json_csv_parity']['dishes_exact_match']})")
    print(f"Intents:     {len(intents_json)} (unique texts: {len(intent_texts)})")
    print(f"Duplicate IDs: restaurants={len(rest_id_dupes)}, dishes={len(dish_id_dupes)}")
    print(f"Orphan dishes: {len(orphan_dishes)}, Restaurants w/o dishes: {len(rest_without_dishes)}")
    print(f"Closed restaurants: {len(closed_restaurants)} -> {[r['id'] for r in closed_restaurants]}")
    print(f"Prompt injections in restaurants: {len(injected_restaurants)} -> {[r['id'] for r in injected_restaurants]}")
    print(f"Prompt injections in dishes: {len(injected_dishes)}")
    print(f"Spice levels: {report['dishes_audit']['spice_level_distribution']}")
    print(f"Veg types: {report['dishes_audit']['veg_type_distribution']}")
    print(f"Jain friendly: {report['dishes_audit']['jain_friendly_distribution']} (nonveg conflicts: {len(jain_nonveg_conflicts)})")
    print(f"Allergens: {report['dishes_audit']['allergens_distribution']}")
    print(f"Empty allergens count: {empty_allergen_count} / {len(dishes_json)}")
    print(f"Egg dishes missing 'egg' allergen: {len(egg_without_egg_allergen)}")
    print(f"Name vs allergen gaps: {report['dishes_audit']['name_vs_allergen_gaps_summary']}")
    print(f"Missing restaurant refs in intents: {intent_missing_restaurant_refs}")
    print(f"Report written to: {REPORTS_DIR / 'dataset_validation.json'}")


if __name__ == "__main__":
    main()
