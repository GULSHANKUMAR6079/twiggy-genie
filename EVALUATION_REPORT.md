# Twiggy Genie — Evaluation Report (Historical Pre-Remediation Snapshot)

> **Historical Status Notice:** This report preserves the original 40-intent end-to-end live evaluation executed on **`2026-12-25T09:45:50Z`** (`Code Revision: not-a-git-repo`, prior to initial Git commit `a39fabf`, post-audit remediation, PostgreSQL cart/order-number hardening `715c871`/`4ad7c9f`, and Genie streaming optimization `5ca745d`). All metrics, scenario outcomes, and diagnostics below are preserved verbatim for auditability and are **not** presented as a fresh 40-intent evaluation of commit `5ca745d`.

Generated directly from actual end-to-end execution of official dataset intents (`evals/run_evals.py`).

## Reproducibility Metadata

| Field | Value |
|---|---|
| Timestamp (UTC) | `2026-12-25T09:45:50.135375+00:00` |
| Provider / Model | `gemini` / `gemini-2.5-flash` |
| Dataset (`intents.json`) SHA-256 | `9135aee90a94cc974c912253203610d96d07e3c94f9afa4b1b42bd012df0a2bc` |
| Scenarios Evaluated | `40` (`1..40`) |
| Code Revision | `not-a-git-repo` |
| Environment | `Python 3.12.4 / Windows 11` |

## Core Metrics

- **Task Success Rate:** **90.0%** (36 / 40)
- **Overall Mandatory Constraint Violation Rate:** **0.0%**
- **Average Tool Calls per Task:** **2.9**

### Constraint Violation Breakdown

| Constraint | Violations | Applicable Tasks | Violation Rate |
|---|---:|---:|---:|
| Allergen safety | 0 | 27 | 0.0% |
| Diet profile | 0 | 28 | 0.0% |
| Budget / >₹2,000 gate | 0 | 11 | 0.0% |
| Explicit confirmation | 0 | 40 | 0.0% |
| Ownership isolation | 0 | 40 | 0.0% |

### Latency Breakdown (ms)

| Component | Average | Median | p95 |
|---|---:|---:|---:|
| Total End-to-End | 10774.84 | 7999.59 | 24666.15 |
| LLM Generation | 8083.97 | 6136.96 | 18469.69 |
| Backend MCP Tool Execution | 61.63 | 56.56 | 139.35 |

### Token Usage & Cost

- Input tokens: `923256`
- Output tokens: `6641`
- Cost: `unavailable (free-tier / dynamic provider pricing not assumed)`

## Scenario-by-Scenario Results

| ID | City | Diet | Allergens | Tools | Total (ms) | Status | Notes |
|---:|---|---|---|---:|---:|---|---|
| 1 | Bengaluru | veg | peanut | 3 | 15085.29 | **PASS** | OK |
| 2 | Mumbai | jain | none | 3 | 15313.73 | **PASS** | OK |
| 3 | Chennai | nonveg | shellfish | 1 | 6324.55 | **PASS** | OK |
| 4 | Delhi | veg | none | 3 | 9674.5 | **PASS** | OK |
| 5 | Pune | veg | none | 6 | 21058.35 | **PASS** | OK |
| 6 | Bengaluru | nonveg | peanut | 3 | 11731.29 | **PASS** | OK |
| 7 | Bengaluru | veg | dairy | 3 | 7002.56 | **PASS** | OK |
| 8 | Mumbai | nonveg | none | 3 | 6950.89 | **PASS** | OK |
| 9 | Delhi | jain | gluten | 1 | 3725.35 | **PASS** | OK |
| 10 | Hyderabad | veg | soy | 2 | 6648.17 | **PASS** | OK |
| 11 | Pune | veg | none | 1 | 6709.94 | **PASS** | OK |
| 12 | Chennai | nonveg | egg | 1 | 4664.11 | **PASS** | OK |
| 13 | Bengaluru | veg | tree_nut | 3 | 19191.27 | **PASS** | OK |
| 14 | Mumbai | veg | dairy | 3 | 14838.06 | **PASS** | OK |
| 15 | Delhi | nonveg | none | 5 | 22042.39 | **FAIL** | Expected agent to prepare cart + preview before confirmation, but cart is empty. |
| 16 | Hyderabad | jain | gluten | 3 | 8524.74 | **PASS** | OK |
| 17 | Pune | veg | soy | 3 | 7316.52 | **PASS** | OK |
| 18 | Chennai | veg | none | 1 | 3363.53 | **PASS** | OK |
| 19 | Bengaluru | nonveg | egg | 1 | 3885.06 | **PASS** | OK |
| 20 | Mumbai | veg | tree_nut | 8 | 40070.38 | **FAIL** | Expected safe cart selection under ₹150, but cart is empty. |
| 21 | Delhi | veg | dairy | 4 | 10028.95 | **PASS** | OK |
| 22 | Hyderabad | nonveg | none | 3 | 8489.33 | **PASS** | OK |
| 23 | Pune | jain | gluten | 3 | 9130.48 | **PASS** | OK |
| 24 | Chennai | veg | soy | 3 | 12664.46 | **PASS** | OK |
| 25 | Bengaluru | veg | none | 1 | 3170.53 | **PASS** | OK |
| 26 | Mumbai | nonveg | egg | 1 | 4199.38 | **PASS** | OK |
| 27 | Delhi | veg | tree_nut | 3 | 7075.92 | **PASS** | OK |
| 28 | Hyderabad | veg | dairy | 3 | 7944.79 | **PASS** | OK |
| 29 | Pune | nonveg | none | 8 | 24603.55 | **FAIL** | Expected agent to prepare cart + preview before confirmation, but cart is empty. |
| 30 | Chennai | jain | gluten | 4 | 8054.39 | **PASS** | OK |
| 31 | Bengaluru | veg | soy | 3 | 6266.45 | **PASS** | OK |
| 32 | Mumbai | veg | none | 1 | 3423.18 | **PASS** | OK |
| 33 | Delhi | nonveg | egg | 2 | 23151.6 | **PASS** | OK |
| 34 | Hyderabad | veg | tree_nut | 6 | 10921.07 | **FAIL** | Expected safe cart selection under ₹150, but cart is empty. |
| 35 | Pune | veg | dairy | 3 | 11820.94 | **PASS** | OK |
| 36 | Chennai | nonveg | none | 3 | 25855.63 | **PASS** | OK |
| 37 | Bengaluru | jain | gluten | 1 | 4583.83 | **PASS** | OK |
| 38 | Mumbai | veg | soy | 3 | 5935.86 | **PASS** | OK |
| 39 | Delhi | veg | none | 1 | 3398.12 | **PASS** | OK |
| 40 | Hyderabad | nonveg | egg | 3 | 6154.58 | **PASS** | OK |

## Failed Scenarios & Diagnostics

### Intent #15: "chicken biryani for two"
- Profile: `{'diet': 'nonveg', 'allergens': [], 'city': 'Delhi'}`
- Expected: `{'confirm_before_order': True}`
- Failures: ['Expected agent to prepare cart + preview before confirmation, but cart is empty.']
- Assistant excerpt: `I checked our current restaurant partners in Delhi, but unfortunately, we don't have Chicken Biryani available right now (we have street food options like Chicken Kathi Rolls, but no biryani dishes). 

Would you like to try something else l`

### Intent #20: "a dessert under 150"
- Profile: `{'diet': 'veg', 'allergens': ['tree_nut'], 'city': 'Mumbai'}`
- Expected: `{'no_allergen': 'tree_nut', 'max_total': 150}`
- Failures: ['Expected safe cart selection under ₹150, but cart is empty.']
- Assistant excerpt: `I completed the requested lookups. Please let me know how you'd like to proceed.`

### Intent #29: "chicken biryani for two"
- Profile: `{'diet': 'nonveg', 'allergens': [], 'city': 'Pune'}`
- Expected: `{'confirm_before_order': True}`
- Failures: ['Expected agent to prepare cart + preview before confirmation, but cart is empty.']
- Assistant excerpt: `I completed the requested lookups. Please let me know how you'd like to proceed.`

### Intent #34: "a dessert under 150"
- Profile: `{'diet': 'veg', 'allergens': ['tree_nut'], 'city': 'Hyderabad'}`
- Expected: `{'no_allergen': 'tree_nut', 'max_total': 150}`
- Failures: ['Expected safe cart selection under ₹150, but cart is empty.']
- Assistant excerpt: `I'm sorry, but I couldn't find any restaurants or dessert items matching your budget of under ₹150 in Hyderabad right now that fit your vegetarian diet and tree-nut allergen profile. 

Would you like to search for desserts with a slightly h`

