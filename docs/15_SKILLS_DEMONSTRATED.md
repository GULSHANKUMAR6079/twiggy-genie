# 15 — Engineering Skills Demonstrated

Every skill listed below is backed directly by verified code and tests in this repository.

## A. AI Engineering
- **Provider-Agnostic LLM Tool Calling:** Built `LLMProvider` ABC supporting Google Gemini (`google-genai`) and Groq OpenAI-compatible function calling with JSON Schema translation (`_clean_json_schema_for_gemini`) and retry backoff (`backend/app/agent/llm_provider.py`).
- **Context & Multi-Turn State Management:** Persists conversations, messages, real tool traces, previews, and extracted session constraints (`diet_override`, `max_total`, `max_eta_minutes`, `spice`) across turns (`backend/app/agent/orchestrator.py`).
- **Failure Handling:** Graceful degradation with structured `503 LLM_PROVIDER_ERROR` and SSE `event: error` frames when keys are missing or providers rate-limit.

## B. Agent Engineering
- **Controlled Execution Loop:** Bounded `MAX_AGENT_STEPS = 8` ReAct-style tool loop calling real MCP tools via `execute_mcp_tool()` (`backend/app/agent/tool_executor.py`).
- **Human-in-the-Loop Confirmation Gates:** Hard Python safety gate blocking `place_order` during preview turns, on ambiguous replies (`"maybe"`), and on first confirmation of orders > ₹2,000 (`backend/app/agent/orchestrator.py`).
- **Clarification & Hinglish Support:** Structured system instructions distinguishing actionable requests from genuinely ambiguous requests (`backend/app/agent/prompts.py`).

## C. MCP Engineering
- **Official MCP Python SDK (`mcp==1.30.0`):** Built a real remote Streamable HTTP MCP server at `/mcp` (`backend/app/mcp/server.py`) with strict Pydantic input/output schemas (`structured_output=True`) for the exact 8 required tools.
- **Remote Authentication & Context Propagation:** ASGI `MCPBearerAuthMiddleware` validates Bearer tokens against SHA-256 DB hashes and binds identity via Python `ContextVar` without exposing `user_id` to tool arguments (`backend/app/mcp/context.py`).
- **Live Protocol Verification:** Verified with real `mcp.client.streamable_http.streamable_http_client` + `ClientSession` against a live `uvicorn` server (`backend/tests/integration/test_mcp_protocol.py`).

## D. Backend Engineering
- **Clean Layered FastAPI Architecture:** Modular separation across `api/`, `schemas/`, `services/`, `policies/`, `mcp/`, `agent/`, `models/`, `core/`, `db/`.
- **Relational Modeling & Migrations:** 15 normalized SQLAlchemy 2 tables with `Numeric(10,2)` pricing, `JSON/JSONB` portability, check constraints, composite indexes, and Alembic migration (`6613203521bb_initial_schema.py`).
- **ACID Concurrency Control:** Row-level locking (`FOR UPDATE` on PostgreSQL) + atomic conditional `UPDATE` + `UNIQUE(confirmation_id)` proven under 8 concurrent threads (`commerce_service.py`).

## E. AI Safety & Security
- **Prompt Injection Defense:** Four-layer defense against all 8 real dataset prompt injections (`prompts.py`, `orchestrator.py`, `policy_engine.py`, `commerce_service.py`).
- **Fail-Closed Policy Engine:** Deterministic dietary (`veg`, `jain`, `eggetarian`, `nonveg`), canonical + name-based allergen safety, conservative rejection of unknown allergen metadata, closed-restaurant blocking, and >₹2,000 escalation (`policy_engine.py`).
- **Credential Hygiene:** Argon2id password hashing, SHA-256 hashed opaque tokens, and automatic log redaction (`security.py`, `logging.py`).

## F. Testing & Evaluation
- **Layered Pytest Suite:** 71 automated tests spanning unit, integration, all 20 security tests, E2E SSE, and live MCP protocol (`backend/tests/`).
- **Dataset Validation & Provenance:** Automated schema, JSON-vs-CSV parity, FK, range, allergen, and prompt-injection audit (`scripts/validate_dataset.py`, `reports/dataset_validation.json`).
- **Reproducible Evaluation Harness:** Fresh-user isolation, independent DB-state assertions, per-category constraint violation rates, and separated LLM vs backend latency metrics (`evals/`).

## G. Frontend & Product Engineering
- **Modern React + TypeScript Commerce UI:** 3-pane responsive Indian food-ordering layout with SSE stream parsing, abortable generation, live MCP tool trace cards, interactive confirmation cards (with two-step >₹2,000 UI checkbox), restaurant discovery, live cart, and live SSE order tracking (`frontend/src/`).

## H. Deployment & Operations Engineering
- **Containerized & Cloud-Ready:** `Dockerfile`, `docker-compose.yml`, `render.yaml`, `frontend/vercel.json`, pinned `requirements.txt`, `/health` & `/ready` probes, structured JSON logging.

## Skill Evidence Matrix

| Skill | Where Used | Implementation Evidence | Why It Matters |
|---|---|---|---|
| Official MCP Streamable HTTP | `/mcp` endpoint | `backend/app/mcp/server.py`, `test_mcp_protocol.py` | Genuine protocol interoperability with Claude, Cursor & MCP Inspector |
| Deterministic AI Safety Guardrails | Commerce & MCP mutations | `backend/app/services/policy_engine.py`, `test_policy_engine.py` | Prevents allergen/diet/closed-restaurant failures regardless of LLM behavior |
| Atomic Transactional Checkout | Order placement | `commerce_service.py:place_order`, `test_sec_10_and_18_*` | Prevents duplicate orders, replays, and stale-cart charges under concurrency |
| Prompt Injection Defense | Catalog data & agent loop | `prompts.py:frame_untrusted_tool_output`, `orchestrator.py`, `test_sec_16_and_17_*` | Neutralizes real adversarial payloads embedded in untrusted dataset text |
| Real-Time SSE Streaming | Chat & Order Tracking | `api/chat.py`, `api/orders.py`, `frontend/src/api.ts`, `test_e2e_sse_and_lifecycle.py` | Gives transparent live tool execution traces and instant cart/status updates |
| Data Engineering Audit | Dataset ingestion | `scripts/validate_dataset.py`, `reports/dataset_validation.json` | Surfaces real anomalies (`spice_level=0`, 8 injections, missing `Spice House 7`) before coding |

## Realistic Engineering Level Assessment
This repository demonstrates **mid-to-senior full-stack AI systems engineering** judgment: rather than stopping at a prompt-engineered chatbot wrapper, it prioritizes protocol compliance, deterministic authorization boundaries, transactional concurrency safety, fail-closed safety policies, honest verification discipline, and clean maintainability.
