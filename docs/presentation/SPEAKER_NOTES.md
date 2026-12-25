# Twiggy Genie — Presenter Speaker Notes

Concise talking points paired slide-by-slide with `WALKTHROUGH_SLIDES.md`.

- **Slide 1 (0:30):** Introduce Twiggy Genie as an MCP-first AI food-ordering commerce platform built for safety, real protocol interoperability, and full-stack reliability.
- **Slide 2 (1:00):** Anchor on *why* naive AI ordering fails: peanut/shellfish allergies are safety-critical, Jain rules aren't just "vegetarian", and the official dataset literally plants prompt injections inside 8 restaurant descriptions.
- **Slide 3 (1:00):** Emphasize the two entry points (external MCP clients + Genie web UI) sharing one exact commerce core. Never build a fake AI mock path.
- **Slide 4 (1:30):** Explain the modular monolith choice: atomic checkout spans `order_confirmations`, `orders`, `order_items`, and `carts` in one ACID commit. Open `backend/app/main.py` briefly.
- **Slide 5 (1:00):** Show discipline: audited all 120 restaurants and 3,000 dishes *before* writing migrations. Highlight `spice_level=0` (430 rows) and the 8 prompt injections so the interviewer sees real data rigor.
- **Slide 6 (2:00):** Walk through `app/mcp/server.py` and `context.py`. Stress three details: official `mcp==1.30.0` SDK, Streamable HTTP at `/mcp` with zero 307 redirects, and `ContextVar` Bearer identity binding with zero `user_id` parameters.
- **Slide 7 (2:00):** Run the live demo cleanly. Point at the live tool trace timestamps, the right-side Cart Panel updating in real time, and the Verified Order Preview card waiting for your explicit click.
- **Slide 8 (1:30):** Explain the orchestrator safety gate (`orchestrator.py`): even if the LLM hallucinates or gets prompt-injected into calling `place_order`, Python code blocks it unless the user explicitly confirmed a prior preview.
- **Slide 9 (2:00):** Highlight fail-closed design in `policy_engine.py`: missing allergen metadata → rejected (`ALLERGEN_METADATA_UNKNOWN`); veg rejects egg; >₹2,000 requires a second explicit confirmation.
- **Slide 10 (2:00):** Walk through the 7 checks in `place_order` and the atomic conditional `UPDATE ... WHERE consumed_at IS NULL` + `UNIQUE(confirmation_id)`. Mention the 8-thread concurrency test proving exactly-once creation.
- **Slide 11 (1:00):** Briefly show `database_er_diagram.mmd`, `Decimal` pricing, historical `order_items`, and transparent Haversine simulated ETA disclosure.
- **Slide 12 (1:30):** Show the real `71/71` pytest pass count (all 20 security tests + live `uvicorn` MCP client + E2E SSE). Be 100% transparent about live 40-intent LLM eval numbers once run with your API key.
- **Slide 13 (1:30):** Share 2–3 real bugs debugged during development (`FastMCP` session manager single-use, `SessionLocal.configure`, dataset anomalies) — interviewers love authentic debugging stories.
- **Slide 14 (1:00):** Be candid about simulated ETA/lifecycle and lay out concrete 100k-user scaling steps (PostGIS, JSONB GIN, PgBouncer, Redis rate-limit/pub-sub, OpenTelemetry). Invite deep-dive questions.
