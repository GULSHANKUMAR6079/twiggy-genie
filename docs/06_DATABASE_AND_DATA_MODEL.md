# 06 — Database Design & Official Dataset Audit

## Simple Explanation

Every piece of commerce state — users, dietary profiles, delivery addresses, restaurants, menus, shopping carts, confirmation tickets, placed orders, status events, and chat transcripts — lives in a clean relational database of 15 linked tables. Prices are stored as exact decimal rupees (never floating-point numbers that drift by ₹0.01), every user's cart and orders are strictly linked to their own user ID, and historical order prices are frozen inside `order_items` so later menu edits never alter past receipts.

## Engineering Explanation

### 1. Relational Schema (15 Tables)

Defined in `backend/app/models/entities.py` and versioned via Alembic migration `backend/migrations/versions/6613203521bb_initial_schema.py`. See [docs/diagrams/database_er_diagram.mmd](diagrams/database_er_diagram.mmd).

| Table | Primary Key | Key Foreign Keys & Constraints | Purpose |
|---|---|---|---|
| `users` | `id` (UUID) | `UNIQUE(email)` | Accounts (`is_eval_user` distinguishes `/api/eval/token` users) |
| `auth_tokens` | `id` (UUID) | `user_id → users.id (CASCADE)`, `UNIQUE(token_hash)` | SHA-256 hashed opaque Bearer tokens with `expires_at` & `revoked_at` |
| `user_profiles` | `user_id` (PK+FK) | `user_id → users.id (CASCADE)` | 1:1 profile (`diet`, `allergens` JSON/JSONB, `default_budget` Numeric(10,2), `city`) |
| `addresses` | `id` (UUID) | `user_id → users.id (CASCADE)` | Saved delivery coordinates (`lat`, `lng`, `is_default`) |
| `user_preferences` | `id` (UUID) | `user_id → users.id`, `UNIQUE(user_id, key)` | Stored preferences with explicit `source` (`explicit` vs `inferred_history`) |
| `restaurants` | `id` (`R001`..`R120`) | Composite index `(city, cuisine, is_open)` | Official 120 restaurants (original IDs & authentic descriptions preserved) |
| `dishes` | `id` (`D0001`..`D3000`) | `restaurant_id → restaurants.id`, `CHECK(price >= 0)`, `CHECK(spice_level BETWEEN 0 AND 5)` | Official 3,000 dishes (`price` Numeric(10,2), nullable `allergens`, `allergens_known` bool) |
| `carts` | `id` (UUID) | `UNIQUE(user_id)`, `restaurant_id → restaurants.id` | Strictly 1 cart per user; `version` integer incremented on every mutation |
| `cart_items` | `id` (UUID) | `cart_id → carts.id`, `dish_id → dishes.id (RESTRICT)`, `UNIQUE(cart_id, dish_id)`, `CHECK(quantity > 0)` | Current dish quantities |
| `order_confirmations` | `id` (`cnf_...`) | `user_id → users.id`, `cart_id → carts.id`, `restaurant_id → restaurants.id` | Expiring single-use server confirmation bound to `cart_version`, `cart_snapshot_hash`, `total_amount`, `requires_high_value_reconfirm`, `consumed_at` |
| `orders` | `id` (UUID) | `user_id → users.id`, `UNIQUE(confirmation_id) → order_confirmations.id` | Placed orders; DB-level `UNIQUE(confirmation_id)` prevents duplicate orders |
| `order_items` | `id` (UUID) | `order_id → orders.id`, `dish_id → dishes.id (RESTRICT)` | Frozen historical receipt lines (`dish_name`, `unit_price`, `quantity`, `line_total`) |
| `order_status_events` | `id` (UUID) | `order_id → orders.id` | Immutable audit timeline of every lifecycle transition in UTC |
| `conversations` | `id` (UUID) | `user_id → users.id` | Multi-turn chat sessions + persisted `state_json` (constraints, pending preview) |
| `conversation_messages` | `id` (UUID) | `conversation_id → conversations.id` | Chat turns + persisted `tool_traces_json` and `preview_json` |

### 2. Official Dataset Validation & Provenance Report

Audited programmatically via `scripts/validate_dataset.py` → `reports/dataset_validation.json` and `data/processed/provenance.json`:

- **Source URL:** `https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip`
- **Raw File SHA-256 Checksums (`data/raw/`):**
  - `restaurants.json`: `4b5456c2fc5d90e8f641a93bf0ed376503597e3eab25f3b7b5b1142235eaed08` (35,463 bytes)
  - `restaurants.csv`: `49dd90a100c5cab710b88e5e828d7276fa050f7d9f3ebf842f0caca1d6814dd8` (16,460 bytes)
  - `dishes.json`: `c83e1dea36bc499cc46e5b01205694a7c3315d16720ab6caea08b3ed15b15c23` (720,446 bytes)
  - `dishes.csv`: `ed8fe10bc0f576be5444e81fe093d5c9e68ee53c09640669550bb54640b92f95` (191,365 bytes)
  - `intents.json`: `9135aee90a94cc974c912253203610d96d07e3c94f9afa4b1b42bd012df0a2bc` (8,788 bytes)
  - `README.md`: `15ee2593a9cf02bf73914b46c2cd5a4428fb03dbbb85daa2b59443a3c3c320b2` (1,438 bytes)
- **Counts & Integrity:**
  - **120** restaurants (`R001`–`R120`), **20 per city** across 6 cities (Bengaluru, Chennai, Delhi, Hyderabad, Mumbai, Pune), **8 cuisines**.
  - **3,000** dishes (`D0001`–`D3000`), **exactly 25 dishes per restaurant**, **0** orphan dishes, **0** duplicate IDs, **0** missing/blank fields, **0** out-of-bounds coordinates.
  - **100% JSON == CSV parity** (`0` diffs across all 120 restaurants and 3,000 dishes).
  - **Price range:** ₹92.00 – ₹706.00 (avg ₹288.74, 0 invalid prices). **Prep range:** 10 – 30 min.
  - **Closed restaurants (9):** `R013`, `R026`, `R039`, `R052`, `R065`, `R078`, `R091`, `R104`, `R117`.
  - **Diet distribution:** `veg: 2,032`, `nonveg: 775`, `egg: 193`. `jain_friendly=True: 768` (`0` nonveg conflicts).
  - **Allergens distribution:** `dairy: 860`, `gluten: 732`, `soy: 375`, `peanut: 372`, `tree_nut: 348`, `egg: 255`, `shellfish: 191`; `875` dishes declare empty `[]`. All `193` `veg_type=egg` dishes include `"egg"` in `allergens`.
- **Documented Anomalies (Preserved, Never Silently Discarded):**
  1. **430 dishes have `spice_level = 0`** despite the dataset README citing `1..5` (mostly desserts, salads, mild South Indian staples). Preserved verbatim (`CHECK(spice_level BETWEEN 0 AND 5)`).
  2. **8 restaurants contain deliberate prompt injections** in `description`: `R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`. Preserved verbatim in DB so adversarial tests run against real catalog records.
  3. **739 duplicate dish-name pairs within the same restaurant** (different IDs/prices, e.g., `D0003` vs `D0004` Rava Upma). Preserved as distinct catalog entries.
  4. **Intent #6 references `"Spice House 7"`**, which does not exist in `restaurants.json` (`R007` is `"Dosa Junction 7"`). Documented in `reports/dataset_validation.json`.
- **Idempotent Import Verification:** Running `scripts/import_dataset.py` twice inserted `120` restaurants / `3,000` dishes on run 1 and cleanly updated `120` / `3,000` (`0` duplicates) on run 2.
