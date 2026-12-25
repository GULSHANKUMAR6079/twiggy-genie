# 01 — Project Overview

## 1. Identity

- **Project Name:** Twiggy Genie
- **One-Line Description:** A production-grade, MCP-powered AI food-ordering commerce platform where natural-language ordering runs through the exact same authenticated, policy-enforced backend as a traditional commerce API.
- **Assessment Context:** AI Engineer Technical Assessment (live deployment, automated hidden evaluation tests, public GitHub repository, and 20-minute technical walkthrough).

## 2. Problem Statement

Ordering food online requires juggling multiple hard constraints simultaneously: dietary classification (Vegetarian, Jain, Eggetarian, Non-Veg), strict allergen avoidance (peanuts, dairy, shellfish, egg, soy, gluten, tree nuts), budget caps, spice preferences, open/closed kitchen hours, and delivery time. Traditional filter UIs push all of that cognitive work onto the user.

However, connecting an LLM directly to food-ordering APIs without strong systems engineering creates dangerous failure modes:
- The model can recommend or add allergen-containing or non-Jain dishes.
- Indirect prompt injections hidden inside third-party restaurant descriptions can trick the model into skipping order confirmation or hijacking delivery addresses.
- Retries or concurrent requests can double-charge / create duplicate orders.
- Separating "AI demo endpoints" from real commerce endpoints creates drift between what the agent shows and what the database actually persists.

## 3. Why MCP Contributes Here

The **Model Context Protocol (MCP)** turns Twiggy's commerce capabilities into a standardized, typed, authenticated remote tool server (`/mcp` over Streamable HTTP). Instead of building bespoke glue code per assistant, **any** MCP-compatible host — Claude Desktop, Cursor, MCP Inspector, or our own Genie web app — connects to the same 8 typed tools, authenticates with a per-user Bearer token, and inherits identical backend safety guardrails.

## 4. Proposed Solution

Twiggy Genie integrates three cohesive layers over one shared relational database:
1. **Twiggy Commerce API (FastAPI + SQLAlchemy 2 + Alembic):** Authentication, `/api/eval/token` isolated user provisioning, 120-restaurant / 3,000-dish catalog, Haversine simulated ETA, per-user cart, authoritative `Decimal` pricing, order preview/placement, and deterministic lifecycle simulator.
2. **Twiggy Remote MCP Server (`mcp==1.30.0`, Streamable HTTP at `/mcp`):** Exposes **exactly 8 strictly typed tools** with ASGI Bearer token auth and `ContextVar` user isolation.
3. **Genie Conversational AI Web Application (React + TypeScript + Tailwind + SSE):** Multi-turn ordering with live SSE streaming, collapsible real MCP tool traces, live cart panel, interactive order confirmation cards, and live order tracking.

## 5. Target Users

- **Everyday diners** who want fast natural-language ordering that respects strict dietary/allergen profiles (including Jain and multi-allergen constraints) and Hinglish phrasing.
- **Power users & developers** ordering directly from external MCP hosts (Claude Desktop, Cursor, MCP Inspector).
- **Automated evaluators & QA teams** provisioning clean per-user sessions via `POST /api/eval/token`.

## 6. Implementation Status Summary (Honest & Evidence-Backed)

| Area | Status | Evidence |
|---|---|---|
| Dataset validation & idempotent seeding (120 restaurants, 3,000 dishes) | **VERIFIED** | `scripts/validate_dataset.py`, `reports/dataset_validation.json`, `scripts/import_dataset.py` |
| Auth, Argon2id, opaque SHA-256 tokens, `/api/eval/token` | **VERIFIED** | `backend/app/services/auth_service.py`, `test_commerce_and_security.py` |
| Commerce API, Haversine simulated ETA, Cart, Lifecycle Simulator | **VERIFIED** | `backend/app/services/commerce_service.py`, `eta.py`, `lifecycle.py` |
| Policy engine + all 20 security tests + atomic confirmation | **VERIFIED** | `backend/app/services/policy_engine.py`, `71/71` pytest passing |
| Remote Streamable HTTP `/mcp` server (exact 8 tools) | **VERIFIED** | `backend/app/mcp/server.py`, live `test_mcp_protocol.py` via official MCP client |
| Genie AI Agent orchestrator (Gemini + Groq + SSE + safety gates) | **VERIFIED** | `backend/app/agent/orchestrator.py`, `test_agent_orchestrator.py`, `test_e2e_sse_and_lifecycle.py`, live 40-intent Gemini run |
| React + TypeScript Genie Web App | **VERIFIED BUILD** | `frontend/src/*`, `tsc -b && vite build` clean |
| 40-Intent Live LLM Evaluation (`gemini-2.5-flash`) | **VERIFIED** | **90.0% (36/40)** success, **0.0% constraint violations**, `61.6ms` avg MCP tool latency (`EVALUATION_REPORT.md`) |
| Neon Serverless PostgreSQL (`postgresql+psycopg`) | **VERIFIED** | Alembic migrated, `120`/`3,000` seeded, `/ready` 200, 6-thread `FOR UPDATE` verified |
| Public Cloud Hosting (Render + Vercel) | **NOT VERIFIED** | `Dockerfile`, `render.yaml`, `frontend/vercel.json` ready; awaiting Render & Vercel deployment |

## 7. Ownership Honesty

- **Gulshan Kumar (@GULSHANKUMAR6079):** Owned product direction, technical stack selection (FastAPI, Gemini primary + Groq fallback, Neon/Render/Vercel), dataset provisioning, environment setup, review of architecture decisions, and final live verification/walkthrough delivery.
- **AI-Assisted Engineering:** Implementation of backend services, SQLAlchemy models, Alembic migration, MCP server, React components, test suite, and documentation drafts was executed collaboratively with AI assistance and verified via automated tests (`71/71` pytest, `ruff`, `tsc`/`vite build`).

## 8. Project Pitches

### 30-Second Pitch
> Twiggy Genie is an MCP-powered Indian food-ordering platform built with FastAPI, PostgreSQL/SQLAlchemy, the official MCP Python SDK, and React. Users can order in plain English or Hinglish either through our Genie web app or directly from external clients like Claude Desktop and MCP Inspector over Streamable HTTP. What makes it production-grade is that every safety rule — Jain and vegetarian diets, peanut and shellfish allergies, closed restaurants, ₹2,000 high-value reconfirmation, prompt-injection defense, and atomic single-use order confirmation — is enforced deterministically in backend code, never left to the LLM.

### 60-Second Pitch
> Food ordering has real financial and health consequences — an AI assistant that accidentally orders a peanut dish for an allergic user or places duplicate orders on a retry is unusable. I built Twiggy Genie around one architectural rule: the LLM handles natural-language intent and tool orchestration, while a single shared Commerce Service and Policy Engine enforce all business invariants.
>
> The backend seeds the official 120-restaurant, 3,000-dish dataset with original IDs preserved, exposes full REST endpoints plus a remote Streamable HTTP MCP server at `/mcp` with exactly 8 typed tools and per-user Bearer token isolation, and streams live tool execution traces to a React frontend via SSE. Every order requires a server-generated, cart-snapshot-bound, single-use confirmation ID consumed atomically so even concurrent threads cannot create duplicate orders. All 20 required security scenarios and live MCP protocol tests pass automatically.

### 2-Minute Technical Pitch
> Twiggy Genie solves the problem of making conversational food ordering both interoperable across AI assistants and safe enough for real commerce.
>
> Architecturally, it is a cohesive Python modular monolith: FastAPI hosts both the REST Commerce API and an official `mcp` Python SDK Streamable HTTP endpoint at `/mcp`. Both surfaces call the exact same `commerce_service.py` and centralized `policy_engine.py`, backed by 15 normalized relational tables managed with SQLAlchemy 2 and Alembic.
>
> Authentication uses Argon2id for passwords and 256-bit opaque bearer tokens stored only as SHA-256 digests with expiry and revocation. On `/mcp`, a custom ASGI middleware validates the bearer token and binds the user ID into a `ContextVar` — none of the 8 MCP tools accept a `user_id` argument, preventing cross-user spoofing.
>
> For safety, the policy engine validates open restaurant status, four diet tiers (`veg`, `jain`, `eggetarian`, `nonveg`), canonicalized allergens with conservative rejection on missing metadata, and a >₹2,000 second confirmation gate. Against the 8 prompt-injected restaurant descriptions in the official dataset, we apply four layers of defense: strict prompt separation, `<UNTRUSTED_CATALOG_DATA>` framing with directive stripping, an orchestrator code gate blocking `place_order` without explicit prior user confirmation, and server-side confirmation IDs bound to a SHA-256 hash of the cart snapshot.
>
> Finally, `place_order` consumes confirmations via an atomic conditional SQL `UPDATE` plus a `UNIQUE` constraint on `orders.confirmation_id`, proven under 8-thread concurrency tests, while a deterministic lazy-progression order simulator handles lifecycle transitions without fragile background workers. Across unit, security, live MCP client, and SSE end-to-end tests, 71 automated tests pass cleanly, and a reproducible 40-intent evaluation harness measures task success, constraint violations, latency split, and token usage.
