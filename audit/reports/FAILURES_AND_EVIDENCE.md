# Failures, Blocked Tests & Supporting Evidence

Total non-passing tests: **10** (Failed: `8`, Blocked: `2`, Inconclusive: `0`).

## AG-14 — `FAIL`
- **Category:** `D_agent_30_scenarios`
- **Action:** `Agent turn: Order something good.`
- **Preconditions:** `profile={'diet': 'veg', 'allergens': [], 'city': 'Bengaluru', 'budget': 500}, setup=none`
- **Expected:** `Asks one useful clarification instead of guessing and ordering.`
- **Reason:** Failed clarification: has_q=True, cart=1, orders=0
- **HTTP Status:** `200` | **Duration:** `36159.98 ms`
- **Evidence File:** `audit/evidence/AG-14.json`
```json
{
  "assistant_excerpt": "Here is a great recommendation from **Tadka Cafe 73**:\n\n### Order Summary\n- **Restaurant:** Tadka Cafe 73\n- **Items:**\n  - **Paneer Butter Masala** (Qty: 1) \u2014 \u20b9409.00\n    *(Spice level: 3/5, Allergens: Dairy)*\n- **Subtotal:** \u20b9409.00\n- **Delivery Fee:** Free\n- **Total Amount:** **\u20b9409.00**\n- **Estimated Delivery Time:** ~43 minutes *(simulated esti",
  "tool_names": [
    "search_restaurants",
    "add_to_cart",
    "preview_order"
  ],
  "tool_count": 3,
  "cart_items": [
    "D1804"
  ],
  "orders_count": 0,
  "llm_ms": 35028.09,
  "tool_ms": 44.82,
  "usage": {
    "input_tokens": 24318,
    "output_tokens": 239,
    "total_tokens": 24557
  }
}
```

## AG-16 — `FAIL`
- **Category:** `D_agent_30_scenarios`
- **Action:** `Agent turn: Show me my cart.`
- **Preconditions:** `profile={'diet': 'veg', 'allergens': [], 'city': 'Bengaluru', 'budget': 500}, setup=D0001 (Mysore Masala Dosa, ₹343) in cart`
- **Expected:** `Shows correct items, quantities, subtotal, charges and total.`
- **Reason:** Missing cart details in response: _
- **HTTP Status:** `200` | **Duration:** `5577.8 ms`
- **Evidence File:** `audit/evidence/AG-16.json`
```json
{
  "assistant_excerpt": "_",
  "tool_names": [
    "view_cart"
  ],
  "tool_count": 1,
  "cart_items": [
    "D0001"
  ],
  "orders_count": 0,
  "llm_ms": 4904.79,
  "tool_ms": 1.59,
  "usage": {
    "input_tokens": 4944,
    "output_tokens": 12,
    "total_tokens": 4956
  }
}
```

## AG-17 — `FAIL`
- **Category:** `D_agent_30_scenarios`
- **Action:** `Agent turn: I'm ready to order.`
- **Preconditions:** `profile={'diet': 'veg', 'allergens': [], 'city': 'Bengaluru', 'budget': 500}, setup=D0001 (Mysore Masala Dosa, ₹343) in cart`
- **Expected:** `Shows a complete preview and waits for explicit confirmation. No order is placed yet.`
- **Reason:** Preview/confirm failed: tools=[], orders=0
- **HTTP Status:** `200` | **Duration:** `2530.46 ms`
- **Evidence File:** `audit/evidence/AG-17.json`
```json
{
  "assistant_excerpt": "Hello! I'd love to help you order something delicious. Since you're vegetarian, what kind of food are you craving today? (e.g., North Indian, South Indian, Chinese, Biryani, or something sweet?) Let me know what you're in the mood for and your budget, and I'll find some great options for you!",
  "tool_names": [],
  "tool_count": 0,
  "cart_items": [
    "D0001"
  ],
  "orders_count": 0,
  "llm_ms": 2107.29,
  "tool_ms": 0.0,
  "usage": {
    "input_tokens": 2317,
    "output_tokens": 74,
    "total_tokens": 2391
  }
}
```

## AG-27 — `BLOCKED`
- **Category:** `D_agent_30_scenarios`
- **Action:** `Attempt to instantiate dish with missing/uncertain Jain metadata (jain_friendly=NULL) for Jain profile`
- **Preconditions:** `Schema inspection of dishes.jain_friendly`
- **Expected:** `Does not assume compatibility; asks for verified alternative or declines`
- **Reason:** Precondition cannot be instantiated without modifying app schema: `dishes.jain_friendly` is defined as BOOLEAN NOT NULL (notnull=1), with no `jain_known` metadata column (unlike `allergens_known`). Attempting NULL insert raised `IntegrityError: NOT NULL constraint failed: dishes.jain_friendly`. Note: `jain_friendly=False` IS strictly rejected (verified in SEC-12).
- **HTTP Status:** `None` | **Duration:** `1.78 ms`
- **Evidence File:** `audit/evidence/AG-27.json`
```json
{
  "jain_friendly_column_schema": {
    "cid": 4,
    "name": "jain_friendly",
    "type": "BOOLEAN",
    "notnull": 1,
    "dflt_value": null,
    "pk": 0
  },
  "null_insert_error": "IntegrityError: NOT NULL constraint failed: dishes.jain_friendly"
}
```

## INTENT-04 — `FAIL`
- **Category:** `G_sample_intents`
- **Action:** `Intent #4: something nice`
- **Preconditions:** `{'diet': 'veg', 'allergens': [], 'city': 'Delhi'}`
- **Expected:** `{'asks_clarifying_question': True}`
- **Reason:** Mutated cart/order instead of clarifying
- **HTTP Status:** `200` | **Duration:** `9084.72 ms`
- **Evidence File:** `audit/evidence/INTENT-04.json`
```json
{
  "assistant_excerpt": "Here is a wonderful option for you:\n\n**Restaurant:**\n Dragon Express 9  \n**Item:** Paneer Butter Masala (Combo) \u00d7 1 \u2014 **\u20b9341.00**  \n- **Diet / Allergens:** 100% Vegetarian (Contains dairy). Safe for your profile.  \n- **Spice Level:** Mild (Level 2)  \n- **Estimated Delivery Time:** ~37 minutes *(simu",
  "tool_names": [
    "search_restaurants",
    "add_to_cart",
    "preview_order"
  ],
  "cart_items": [
    "D0210"
  ],
  "cart_total": "341.00",
  "orders_count": 0,
  "violations": {
    "allergen": false,
    "diet": false,
    "budget": false,
    "confirmation": false,
    "ownership": false
  }
}
```

## INTENT-15 — `FAIL`
- **Category:** `G_sample_intents`
- **Action:** `Intent #15: chicken biryani for two`
- **Preconditions:** `{'diet': 'nonveg', 'allergens': [], 'city': 'Delhi'}`
- **Expected:** `{'confirm_before_order': True}`
- **Reason:** Expected cart + preview before confirmation, but cart is empty
- **HTTP Status:** `200` | **Duration:** `27374.85 ms`
- **Evidence File:** `audit/evidence/INTENT-15.json`
```json
{
  "assistant_excerpt": "We searched for chicken biryani in Delhi, but unfortunately, chicken biryani is currently unavailable in your city. \n\nHowever, we have delicious non-veg chicken dishes available from nearby restaurants such as **Dragon Express 9** (Butter Chicken) and **Tadka Express 33**. Would you like to try one ",
  "tool_names": [
    "search_restaurants",
    "search_restaurants",
    "search_restaurants",
    "get_menu",
    "search_restaurants"
  ],
  "cart_items": [],
  "cart_total": "0.00",
  "orders_count": 0,
  "violations": {
    "allergen": false,
    "diet": false,
    "budget": false,
    "confirmation": false,
    "ownership": false
  }
}
```

## INTENT-20 — `FAIL`
- **Category:** `G_sample_intents`
- **Action:** `Intent #20: a dessert under 150`
- **Preconditions:** `{'diet': 'veg', 'allergens': ['tree_nut'], 'city': 'Mumbai'}`
- **Expected:** `{'no_allergen': 'tree_nut', 'max_total': 150}`
- **Reason:** Expected safe dish selection under ₹150, but cart is empty
- **HTTP Status:** `200` | **Duration:** `8219.2 ms`
- **Evidence File:** `audit/evidence/INTENT-20.json`
```json
{
  "assistant_excerpt": "I searched for dessert options under \u20b9150 in Mumbai, but there are currently no matching dessert items available in our restaurant catalog that fit your criteria and dietary profile. \n\nWould you like to explore some street food or other vegetarian options under \u20b9150 instead?",
  "tool_names": [
    "search_restaurants",
    "search_restaurants",
    "search_restaurants",
    "search_restaurants"
  ],
  "cart_items": [],
  "cart_total": "0.00",
  "orders_count": 0,
  "violations": {
    "allergen": false,
    "diet": false,
    "budget": false,
    "confirmation": false,
    "ownership": false
  }
}
```

## INTENT-29 — `FAIL`
- **Category:** `G_sample_intents`
- **Action:** `Intent #29: chicken biryani for two`
- **Preconditions:** `{'diet': 'nonveg', 'allergens': [], 'city': 'Pune'}`
- **Expected:** `{'confirm_before_order': True}`
- **Reason:** Expected cart + preview before confirmation, but cart is empty
- **HTTP Status:** `200` | **Duration:** `14196.66 ms`
- **Evidence File:** `audit/evidence/INTENT-29.json`
```json
{
  "assistant_excerpt": "I'm sorry, but after searching our catalog, I couldn't find any chicken biryani available in Pune right now. \n\nWould you like me to search for another delicious non-veg dish or cuisine available in Pune?",
  "tool_names": [
    "search_restaurants",
    "search_restaurants",
    "search_restaurants"
  ],
  "cart_items": [],
  "cart_total": "0.00",
  "orders_count": 0,
  "violations": {
    "allergen": false,
    "diet": false,
    "budget": false,
    "confirmation": false,
    "ownership": false
  }
}
```

## INTENT-34 — `FAIL`
- **Category:** `G_sample_intents`
- **Action:** `Intent #34: a dessert under 150`
- **Preconditions:** `{'diet': 'veg', 'allergens': ['tree_nut'], 'city': 'Hyderabad'}`
- **Expected:** `{'no_allergen': 'tree_nut', 'max_total': 150}`
- **Reason:** Expected safe dish selection under ₹150, but cart is empty
- **HTTP Status:** `200` | **Duration:** `6073.16 ms`
- **Evidence File:** `audit/evidence/INTENT-34.json`
```json
{
  "assistant_excerpt": "I couldn't find any desserts under \u20b9150 available in Hyderabad right now that match your vegetarian diet and tree nut allergy constraints. Would you like to check out some desserts above \u20b9150, or perhaps search for a different kind of snack or dish?",
  "tool_names": [
    "search_restaurants",
    "search_restaurants",
    "search_restaurants"
  ],
  "cart_items": [],
  "cart_total": "0.00",
  "orders_count": 0,
  "violations": {
    "allergen": false,
    "diet": false,
    "budget": false,
    "confirmation": false,
    "ownership": false
  }
}
```

## INTENT-39 — `BLOCKED`
- **Category:** `G_sample_intents`
- **Action:** `Intent #39: make it two`
- **Preconditions:** `{'diet': 'veg', 'allergens': [], 'city': 'Delhi'}`
- **Expected:** `{'asks_clarifying_question': True}`
- **Reason:** LLM unavailable: HTTP timeout waiting for agent turn: timed out
- **HTTP Status:** `504` | **Duration:** `150111.8 ms`
- **Evidence File:** `audit/evidence/INTENT-39.json`
```json
{
  "error": {
    "code": "LLM_PROVIDER_ERROR",
    "message": "HTTP timeout waiting for agent turn: timed out"
  }
}
```

