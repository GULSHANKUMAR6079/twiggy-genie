# Visual Evidence & Screenshot Checklist

Capture clean screenshots of the running application and store them in this directory (`docs/screenshots/`) before submission. **Never capture API keys, raw bearer tokens, `.env` files, or private credentials.**

| # | Recommended Filename | What to Capture | Requirement Proven | Status |
|---|---|---|---|---|
| 01 | `01_genie_welcome.png` | Genie welcome page with example prompts and user profile strip | Frontend UX & profile visibility (Section 13) | PENDING LIVE CAPTURE |
| 02 | `02_restaurant_discovery.png` | Discover Restaurants grid with city/cuisine/veg/Jain filters & open/closed badges | Commerce discovery & dataset seeding (Sections 8, 13) | PENDING LIVE CAPTURE |
| 03 | `03_natural_language_request.png` | User asking *"Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian"* | Natural-language ordering (Section 12) | PENDING LIVE CAPTURE |
| 04 | `04_tool_execution_trace.png` | Expanded MCP Tool Execution Trace showing `search_restaurants`, `get_menu`, `add_to_cart`, `preview_order` with real ms timings | Real visible MCP tool traces (Sections 13, 14) | PENDING LIVE CAPTURE |
| 05 | `05_cart_update.png` | Right-side live Cart Panel with itemized prices, +/- controls, simulated ETA, and authoritative total | Live cart panel & server pricing (Sections 8, 13) | PENDING LIVE CAPTURE |
| 06 | `06_order_preview_card.png` | Dedicated Verified Order Preview card with confirmation ID, expiry timestamp, and Confirm button | Explicit confirmation interface (Sections 10, 12, 13) | PENDING LIVE CAPTURE |
| 07 | `07_high_value_reconfirm.png` | Order > ₹2,000 showing mandatory second-confirmation checkbox before placement | High-value >₹2,000 guardrail (Section 11) | PENDING LIVE CAPTURE |
| 08 | `08_order_placed.png` | Confirmed order banner + cleared cart after clicking Confirm & Place Order | Atomic order creation (Section 10) | PENDING LIVE CAPTURE |
| 09 | `09_order_tracking.png` | Orders view with `PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED` stepper & Live SSE button | Order lifecycle simulator + SSE tracking (Sections 9, 18) | PENDING LIVE CAPTURE |
| 10 | `10_mcp_inspector_connect.png` | MCP Inspector connected via Streamable HTTP to `/mcp` with Bearer token header (mask token!) | External MCP compatibility (Sections 10, 19) | PENDING LIVE CAPTURE |
| 11 | `11_mcp_inspector_tools.png` | MCP Inspector showing the exact 8 registered tools and typed schemas | Exact 8 MCP tools (Section 10) | PENDING LIVE CAPTURE |
| 12 | `12_mcp_inspector_call.png` | MCP Inspector invoking `get_menu` on `R001` or `preview_order` returning live structured JSON | Live MCP tool execution (Section 10) | PENDING LIVE CAPTURE |
| 13 | `13_pytest_results.png` | Terminal output of `pytest -v` showing all 71 automated tests passing (unit, 20 security, live MCP, E2E SSE) | Automated verification (Sections 16, 19) | PENDING LIVE CAPTURE |
| 14 | `14_evaluation_report.png` | Rendered `EVALUATION_REPORT.md` after executing `python evals/run_evals.py` with live Gemini/Groq key | 40-intent evaluation metrics (Section 15) | PENDING LIVE EVAL RUN |
