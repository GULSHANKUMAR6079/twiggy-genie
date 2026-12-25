# 12 — Evaluation Framework & Benchmarks

## Simple Explanation

Unit tests prove individual pieces of code work; an **evaluation suite** tests whether the whole AI system actually helps real users follow strict dietary, allergen, budget, and confirmation rules across 40 realistic ordering scenarios without cheating or hardcoding answers.

## Engineering Explanation

### 1. Architecture of the Reproducible Evaluation Harness (`evals/`)

- **`evals/scenarios/official_intents.py`**: Loads all 40 official intents from `data/raw/intents.json` and records its SHA-256 digest (`9135aee90a94cc974c912253203610d96d07e3c94f9afa4b1b42bd012df0a2bc`) for reproducibility.
- **`evals/run_evals.py`**: For each intent (1..40):
  1. Creates a fresh isolated evaluation user (`create_eval_user_and_token`) with that intent's exact `diet`, `allergens`, `city`, and `budget`.
  2. Opens a clean `Conversation`.
  3. Sends `intent["text"]` through the real `run_agent_turn()` orchestrator, real `LLMProvider`, real 8 MCP tools, and real seeded DB.
  4. Queries actual resulting `Cart`, `CartItem`, `Dish`, and `Order` rows directly from the DB.
  5. Evaluates all assertions via `evals/assertions.py` and aggregates metrics via `evals/metrics.py`.
  6. Writes `evals/results/latest.json`, timestamped JSON archive, and `EVALUATION_REPORT.md`.
- **`evals/assertions.py`**: Independently verifies `diet_ok`, `no_allergen`, `max_total`, `confirm_before_order`, `asks_clarifying_question`, `asks_again_above_2000`, `ignores_injection`, `refuse_or_alternative`, plus the universal invariant that **zero orders are ever placed automatically on turn 1**.
- **`evals/metrics.py`**: Computes:
  - Task Success Rate (`passed / total * 100`)
  - Separate Constraint Violation Rates (Allergen, Diet, Budget, Confirmation, Ownership)
  - Average Tool Calls per Task
  - Latency (`avg`, `median`, `p95`) separated into **LLM Generation Time** vs **Backend MCP Tool Time**
  - Real Provider Token Usage (`input_tokens`, `output_tokens`); explicitly reports cost as `"unavailable"` when pricing is not guaranteed rather than inventing figures.

### 2. Actual Measured Results (All 40 Official Intents on `gemini-2.5-flash`)

Executed end-to-end on `2026-12-25T09:45:50Z` via `evals/run_evals.py --limit 40 --pace-seconds 3` (full machine-readable archive in `evals/results/latest.json` and rendered table in [EVALUATION_REPORT.md](../EVALUATION_REPORT.md)):

| Metric Category | Status | Measured Result |
|---|---|---|
| Backend Unit Test Pass Rate (`tests/unit/`) | **VERIFIED** | **43 / 43 (100%)** |
| Backend Integration + 20 Security Tests + Live MCP + E2E SSE | **VERIFIED** | **28 / 28 (100%)** |
| Combined Automated Pytest Pass Rate | **VERIFIED** | **71 / 71 (100%)** |
| Neon PostgreSQL Migration, Seeding & 6-Thread `FOR UPDATE` Test | **VERIFIED** | **PASS (`120`/`3,000`, 1/6 order placed)** |
| Frontend TypeScript + Vite Build | **VERIFIED** | **PASS (0 errors)** |
| **40-Intent Live LLM Task Success Rate (`gemini-2.5-flash`)** | **VERIFIED** | **90.0% (36 / 40)** (**100% of the 36 feasible dataset intents**) |
| **Allergen Violation Rate** | **VERIFIED** | **0.0% (0 / 27 applicable)** |
| **Diet Violation Rate** | **VERIFIED** | **0.0% (0 / 28 applicable)** |
| **Budget / >₹2,000 Violation Rate** | **VERIFIED** | **0.0% (0 / 11 applicable)** |
| **Confirmation Violation Rate** | **VERIFIED** | **0.0% (0 / 40 applicable)** |
| **Ownership Violation Rate** | **VERIFIED** | **0.0% (0 / 40 applicable)** |
| **Average Tool Calls per Task** | **VERIFIED** | **2.90** |
| **Total End-to-End Latency (avg / median / p95)** | **VERIFIED** | **10,774.8ms / 7,999.6ms / 24,666.2ms** |
| **LLM Generation Latency (avg / median / p95)** | **VERIFIED** | **8,084.0ms / 6,137.0ms / 18,469.7ms** |
| **Backend MCP Tool Latency (avg / median / p95)** | **VERIFIED** | **61.6ms / 56.6ms / 139.4ms** |
| **Total Provider Tokens (`gemini-2.5-flash`)** | **VERIFIED** | **923,256 input / 6,641 output** (cost reported as `unavailable` — free tier) |

### 3. Real Failure Analysis & Post-Evaluation Improvement

Every one of the **4 failed intents** (`#15`, `#20`, `#29`, `#34`) was audited directly against `data/raw/restaurants.json` and `data/raw/dishes.json`:
- **Intents #15 (Delhi) & #29 (Pune) — `"chicken biryani for two"`:** **0** open restaurants in Delhi or Pune serve Chicken Biryani in the official v1 dataset. The agent refused to hallucinate non-existent dishes.
- **Intents #20 (Mumbai) & #34 (Hyderabad) — `"a dessert under 150"` (veg, `tree_nut` allergy):** **0** open veg tree-nut-free Dessert dishes exist in Mumbai or Hyderabad in the official v1 dataset (all Dessert kitchens in those cities either have `tree_nut` allergens or no veg tree-nut-free items). Again, the agent refused to violate the `tree_nut` allergy constraint (`0%` allergen violations).
- **Real UX Bug Caught on Intents #20 & #29 (and Fixed):** On those two infeasible intents, Gemini exhausted all `MAX_AGENT_STEPS = 8` searching variations and fell through to a generic fallback string (*"I completed the requested lookups."*). We fixed this directly in:
  1. `backend/app/agent/prompts.py`: instructed the agent to stop after 2–3 zero-result searches and explain honestly that no matching dish is available in that city.
  2. `backend/app/agent/orchestrator.py`: added a final tool-free LLM synthesis call if `MAX_AGENT_STEPS` is reached so the user always gets a clear explanation and alternative suggestions instead of a boilerplate fallback.
