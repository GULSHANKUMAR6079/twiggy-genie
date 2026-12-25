# 19 — Honest Limitations & Future Improvements

## 1. Current Honest Limitations

| Area | Current State / Limitation |
|---|---|
| **Simulated ETA** | Uses straight-line Haversine distance divided by configurable `20 km/h` + `5 min` handoff (`simulated=True`), not live road routing or real-time traffic. |
| **Simulated Order Lifecycle** | Advances deterministically by elapsed clock time (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`) rather than real restaurant POS or courier GPS webhooks. |
| **Live 40-Intent LLM Benchmark** | **VERIFIED:** `90.0%` (36/40) task success and `0.0%` constraint violations on `gemini-2.5-flash` (`EVALUATION_REPORT.md`); the 4 fails are infeasible dataset city/dish combos (0 open Chicken Biryani in Delhi/Pune; 0 open veg tree-nut-free Desserts in Mumbai/Hyderabad). |
| **Cloud Deployment** | Neon PostgreSQL is **VERIFIED** (`120`/`3,000`, `FOR UPDATE` concurrency verified); Render backend and Vercel frontend are ready (`render.yaml`, `frontend/vercel.json`) and awaiting GitHub push + deploy. |
| **Catalog Filtering Scaling** | Filtering 120 restaurants / 3,000 dishes in Python after city/cuisine SQL predicates takes ~5ms locally, but needs SQL-pushed PostGIS + `JSONB` GIN queries at >10,000 restaurants. |
| **Rate Limiting & Brute-Force Protection** | No per-IP or per-token rate limiter yet (recommended before public high-traffic launch). |
| **Deferred Bonus Features** | Hinglish prompts, live SSE order tracking, and explicit vs inferred preference separation are implemented; Voice I/O and Group Ordering are **NOT IMPLEMENTED**. |
| **Dataset Real-World Nuances** | Official v1 dataset contains synthetic names (`Chaat Hub 1`), 430 `spice_level=0` dishes, and no dish photos; allergen safety relies on dataset `allergens` + dish-name keyword checks. |

## 2. Prioritized Roadmap

### Immediate (Before Final Submission)
1. Populate `GEMINI_API_KEY` and Neon `DATABASE_URL` in `.env`.
2. Run `alembic upgrade head` and `python scripts/import_dataset.py` against Neon PostgreSQL.
3. Run `.venv\Scripts\python.exe evals\run_evals.py --limit 40 --pace-seconds 2` to generate real measured metrics in `EVALUATION_REPORT.md` and iterate on any failing intents.
4. Deploy backend to Render and frontend to Vercel, verify live `/mcp` with MCP Inspector, and capture the 14 screenshots listed in `docs/screenshots/README.md`.

### Short-Term (Production Hardening)
1. Add GitHub Actions CI running `ruff`, `pytest` against a live PostgreSQL 16 service container, and `frontend` `npm run build`.
2. Add per-IP / per-user token-bucket rate limiting on `/api/auth/*`, `/api/eval/token`, `/api/chat/*`, and `/mcp`.
3. Push allergen, diet, and Haversine bounding-box filtering directly into PostgreSQL SQL (`JSONB` `@>` / `?|` operators + PostGIS).
4. Add real-time token streaming directly from Gemini's `generate_content_stream` API so first-token latency drops below 400ms.

### Long-Term (Scale & Product)
1. Real payment gateway integration (Razorpay / Stripe) with webhook-verified capture bound to `confirmation_id`.
2. Kitchen POS integration replacing simulated lifecycle events, plus Redis Pub/Sub for multi-replica SSE fan-out.
3. Voice input/output (Web Speech API / Gemini Live) routing through the exact same confirmation card safety gate.
4. Group ordering with shared room carts and per-participant allergen/diet intersection checks.
5. OpenTelemetry distributed tracing (`request_id` → MCP tool span → SQL span → LLM span) exported to Grafana Tempo / Prometheus.
