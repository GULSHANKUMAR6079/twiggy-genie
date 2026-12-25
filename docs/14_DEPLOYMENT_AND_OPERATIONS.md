# 14 — Deployment & Operations Guide

## Deployment Status

- **Local Backend + Seeded DB + Frontend Build:** **VERIFIED**
- **Neon Serverless PostgreSQL (`postgresql+psycopg`):** **VERIFIED** (`alembic upgrade head`, `120` restaurants / `3,000` dishes seeded, `/ready` `200`, 6-thread `FOR UPDATE` concurrency verified)
- **Docker / Docker Compose Configs (`Dockerfile`, `docker-compose.yml`):** Written and ready; Docker daemon not installed locally (**NOT VERIFIED** locally)
- **Public Cloud Hosting (Render Backend + Vercel Frontend):** Blueprints (`render.yaml`, `frontend/vercel.json`) ready; **NOT VERIFIED** until pushed to GitHub and connected in Render & Vercel.

## Deployment Topology

```mermaid
flowchart LR
    Browser["User Browser"] -->|HTTPS| Vercel["Vercel (React + Vite Static Bundle)"]
    Vercel -->|REST + SSE https://api.../api/*| Render["Render Web Service (Docker: FastAPI + /mcp)"]
    MCPClient["MCP Inspector / Claude / Cursor"] -->|Streamable HTTP POST /mcp + Bearer| Render
    Render -->|TLS psycopg3| Neon[("Neon Serverless PostgreSQL")]
    Render -->|HTTPS| LLM["Gemini API (or Groq Fallback)"]
```

## 1. Environment Variables (`.env.example`)

Never commit `.env` (gitignored in `.gitignore`).

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `DATABASE_URL` | Prod: Yes | Local SQLite dev fallback | Neon Postgres connection string (`postgresql+psycopg://...?sslmode=require`; `postgres://` and `postgresql://` are auto-normalized) |
| `LLM_PROVIDER` | No | `gemini` | `gemini` or `groq` |
| `GEMINI_API_KEY` | If `gemini` | `""` | Google AI Studio API key |
| `GEMINI_MODEL` | No | `gemini-2.5-flash` | Gemini model ID |
| `GROQ_API_KEY` | If `groq` | `""` | Groq API key fallback |
| `GROQ_MODEL` | No | `llama-3.3-70b-versatile` | Groq tool-calling model |
| `ACCESS_TOKEN_TTL_MINUTES` | No | `1440` | User login session expiry |
| `EVAL_TOKEN_TTL_MINUTES` | No | `1440` | Evaluation token expiry |
| `CONFIRMATION_TTL_SECONDS` | No | `300` | Server confirmation ID expiry |
| `HIGH_VALUE_ORDER_THRESHOLD` | No | `2000` | INR threshold triggering second explicit confirmation |
| `DELIVERY_FEE_INR` | No | `0.00` | Configurable delivery fee |
| `SIM_*_SECONDS` | No | `30 / 60 / 300 / 600` | Order lifecycle simulator stage intervals |
| `ETA_AVG_SPEED_KMPH` / `ETA_HANDOFF_MINUTES` | No | `20` / `5` | Simulated Haversine ETA model parameters |
| `CORS_ORIGINS` | Prod: Yes | `http://localhost:5173` | Comma-separated allowed frontend origins |
| `VITE_API_BASE_URL` (Frontend) | Prod: Yes | `""` (Vite dev proxy) | Render backend base URL (e.g., `https://twiggy-genie-api.onrender.com`) |

## 2. Step-by-Step Public Deployment Runbook

### Step A: Neon PostgreSQL
1. Create a free project at [neon.tech](https://neon.tech).
2. Copy the PostgreSQL connection string (with `?sslmode=require`) into `.env` as `DATABASE_URL` (and into Render env vars).
3. Test migrations & idempotent seeding against Neon locally:
   ```powershell
   cd backend
   ..\.venv\Scripts\alembic.exe upgrade head
   cd ..
   .venv\Scripts\python.exe scripts\import_dataset.py
   ```

### Step B: Render Web Service (Backend + `/mcp`)
1. Push repository to a public GitHub repo (using `C:\Program Files\Git\cmd\git.exe`).
2. Create a Web Service on Render connected to the repo using `render.yaml` / `Dockerfile`.
3. Set secrets in Render Dashboard: `DATABASE_URL`, `GEMINI_API_KEY`, `CORS_ORIGINS=https://<your-vercel-domain>`.
4. On container boot, `Dockerfile` automatically runs:
   `alembic upgrade head && python scripts/import_dataset.py && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}`.
5. Verify live backend:
   - `GET https://<render-url>/health` → `200 {"status": "ok"}`
   - `GET https://<render-url>/ready` → `200 {"restaurants": 120, "dishes": 3000}`
   - `POST https://<render-url>/api/eval/token` → `201 {"token": "tg_..."}`
   - Connect MCP Inspector to `https://<render-url>/mcp` with `Authorization: Bearer <token>`.

### Step C: Vercel Frontend
1. Import the GitHub repo in Vercel with **Root Directory** = `frontend`.
2. Set Environment Variable: `VITE_API_BASE_URL=https://<render-url>`.
3. Deploy — `frontend/vercel.json` handles SPA rewrites cleanly.
4. Update Render's `CORS_ORIGINS` to include the live Vercel URL.

## 3. Observability & Operations

- **Health vs Readiness:** `/health` verifies process liveness; `/ready` runs `SELECT 1` and verifies `120` restaurants and `3,000` dishes are seeded (`503` if DB unreachable or unseeded).
- **Structured JSON Logging (`backend/app/core/logging.py`):** Emits JSON lines with `ts`, `level`, `request_id` (`X-Request-Id` header), `user_id`, `event`, `tool_name`, `duration_ms`, and `error_code` while automatically scrubbing tokens/passwords/API keys.
- **Operational Limitations on Free Tiers:** Render free instances spin down after ~15 minutes of inactivity (causing ~30–50s cold start on first request). Because our order simulator uses lazy clock-based progression and MCP runs in `stateless_http=True` mode, cold starts never lose order state or break MCP clients.
