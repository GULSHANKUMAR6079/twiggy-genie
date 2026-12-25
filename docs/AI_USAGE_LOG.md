# Twiggy Genie — AI Usage Log

This document transparently records how AI tools were used while building, testing, auditing, and documenting **Twiggy Genie** for the AccioJob AI Engineer Round 2 assessment, separating AI assistance from developer decisions, environment provisioning, review, and verification.

> **Truthfulness Policy:** Every tool, model, artifact, and timestamp listed below reflects verifiable project workspace records or host tool metadata. Items that cannot be verified from workspace records are retained as explicit `[DEVELOPER TO CONFIRM: ...]` items rather than invented.

---

## 1. AI Tools & Runtime Models Used

| Role | Tool / Model | Verified Source | Scope of Use |
|---|---|---|---|
| **IDE Coding & Engineering Assistant** | Antigravity AI coding assistant (Google DeepMind agentic IDE assistant) | Workspace session & generated engineering/audit reports | Architecture drafting, backend/frontend implementation assistance, test authoring, independent audit execution, defect remediation, isolated PostgreSQL 16 verification, documentation |
| **Application Runtime Primary LLM** | Google Gemini (`gemini-2.5-flash` via `google-genai`) | `.env.example`, `backend/app/agent/llm_provider.py`, `EVALUATION_REPORT.md` | Live Genie conversational agent tool calling & 40-intent evaluation |
| **Application Runtime Fallback LLM** | Groq (`openai/gpt-oss-120b` via Groq OpenAI-compatible API) | `.env.example`, `render.yaml`, `audit/development/GROQ_FALLBACK_REMEDIATION.md`, `GROQ_MODEL_COMPARISON.md` | Live cross-provider failover on Gemini HTTP 429/timeout/5xx |
| **External AI Tools (Outside IDE)** | `[DEVELOPER TO CONFIRM: List any external AI chat tools such as ChatGPT, Claude, or Perplexity used outside this IDE, or mark "None".]` | Unverifiable from workspace | `[DEVELOPER TO CONFIRM]` |

---

## 2. Verifiable Development & Verification Timeline (From Project Records)

| Date (UTC) | Milestone / Artifact | AI Assistance Role | Developer / Automated Verification Role |
|---|---|---|---|
| `2026-12-25 08:57Z` | Dataset validation (`reports/dataset_validation.json`) | Authored `scripts/validate_dataset.py` & `scripts/import_dataset.py` | Developer supplied official `twiggy_genie_v1` archive; script verified `120` restaurants, `3,000` dishes, `100%` JSON/CSV parity, `8` prompt-injection descriptions |
| `2026-12-25 09:45Z` | 40-intent live evaluation (`EVALUATION_REPORT.md`) | Authored `evals/run_evals.py` & executed 40 official intents on `gemini-2.5-flash` | Developer supplied API keys in local `.env`; harness recorded actual `90.0%` (`36/40`) success, `0.0%` constraint violations, and `4` dataset sparsity conflicts honestly |
| `2026-12-25 10:19Z–10:40Z` | Independent Third-Party Audit #1 (`audit/reports/FINAL_AUDIT_REPORT.md`) | Executed 134 frozen tests (`124 PASS`, `8 FAIL`, `2 BLOCKED`, `0` critical security failures) | Frozen spec SHA-256 hashed (`A3CD39D0...`); confirmed `AG-14`, `AG-16`, `AG-17`, `AG-27`, `INTENT-04`, `INTENT-39` defects without weakening assertions |
| `2026-12-25 11:36Z–11:45Z` | Post-remediation Frozen Audit Rerun #2 (`audit/reruns/20261225T113500Z/`) | Implemented P0/P1 fixes (`AG-14`, `AG-16`, `AG-17`, Alembic `8b3c1f4d9a2e`, `FallbackLLMProvider`) and ran unmodified frozen audit | Verified `64/64` non-LLM + `19/19` executed live agent turns (`AG-14/16/17` `FAIL -> PASS`), exposed Groq `404 model_not_found` default bug honestly as `BLOCKED` |
| `2026-12-25` | Groq Fallback & Model Capacity Verification (`audit/development/GROQ_FALLBACK_REMEDIATION.md`, `GROQ_MODEL_COMPARISON.md`) | Benchmarked `openai/gpt-oss-120b` vs `openai/gpt-oss-20b` on live Groq account & repaired fallback | Live tool-calling smoke tests + `12/12` resilience unit tests passed; measured `8,000 TPM / 100 RPD` free-tier ceilings |
| `2026-12-25 20:13Z` | Isolated PostgreSQL 16.16 Live Verification (`audit/development/POSTGRESQL_LIVE_VERIFICATION.md`) | Provisioned official EDB portable PostgreSQL 16.16 (SHA-256 + Authenticode verified) on `127.0.0.1:5433`, ran migrations & tests, cleaned up cluster | `5/5` PostgreSQL integration tests + `100/100` full backend suite passed natively; verified `0` production Neon connections |
| `2026-12-25 20:32Z` | P0 Production Readiness & Preview Sync Fixes (`docs/P0_IMPLEMENTATION_REPORT.md`) | Updated `render.yaml`, startup `validate_runtime_llm_config`, zero-write idempotent `import_dataset.py`, `OrderOut.confirmation_id`, and `frontend/src/previewSync.ts` | Verified `21/21` seeding/LLM tests, `104 passed / 5 skipped` backend suite, `6/6` Node 24 frontend tests, `tsc -b && vite build`, Ruff clean, `9/9` frozen hashes intact |
| `2026-12-25 20:55Z` | GitHub Publication Preflight (`docs/GITHUB_PUBLICATION_PREFLIGHT.md`) | Executed read-only directory, duplicate-dataset, secret, path, and frozen-hash audit | Confirmed `0` real secrets across `455` text files, identified duplicate `twiggy_genie_v1/` and 2 machine paths in `POSTGRESQL_TEST_EVIDENCE.txt` |

---

## 3. Usage by Engineering Category (AI Assistance vs. Developer Ownership)

### A. Architecture & Planning
- **AI Assistance:** Drafted modular monolith architecture separating FastAPI REST endpoints, Remote Streamable HTTP MCP server (`/mcp`), Genie agent orchestrator, and shared `commerce_service.py` + `policy_engine.py`; produced Mermaid diagrams (`docs/diagrams/*.mmd`) and `ARCHITECTURE.md`.
- **Developer Ownership & Decisions:** Chose Python/FastAPI backend, approved Gemini primary + Groq fallback strategy, approved Neon PostgreSQL hosting and portable official EDB PostgreSQL 16 verification, and controlled all deployment/Git gating (`[DEVELOPER TO CONFIRM: Add any additional personal design review notes]`).

### B. Code Generation & Implementation Assistance
- **AI Assistance:**
  - Implemented SQLAlchemy 2 ORM models (`backend/app/models/entities.py`), Alembic migrations (`6613203521bb_initial_schema.py`, `8b3c1f4d9a2e_nullable_jain_metadata.py`), and dataset validation/idempotent seeding (`scripts/validate_dataset.py`, `scripts/import_dataset.py`).
  - Implemented Commerce API, centralized deterministic `policy_engine.py`, simulated Haversine `eta.py`, lazy order lifecycle simulator (`lifecycle.py`), Streamable HTTP MCP server (`backend/app/mcp/server.py`, `tools.py`), and Genie orchestrator (`orchestrator.py`, `llm_provider.py`, `prompts.py`).
  - Implemented React + TypeScript + Tailwind frontend (`frontend/src/`) including SSE streaming, live MCP tool execution traces, Cart Panel, two-step confirmation cards (`OrderPreviewCard.tsx`, `previewSync.ts`), Discover view, Orders SSE tracking, and Profile/MCP token view.
- **Developer Verification:** Supplied official dataset archive, configured local `.env` credentials (excluded from Git), directed audit-first defect remediation, and enforced strict no-production-Neon / no-unverified-deployment gates.

### C. Debugging, Testing & Audit Discipline
- **AI Assistance:** Authored unit, 20 security, live MCP Streamable HTTP (`mcp.client.streamable_http`), E2E SSE, PostgreSQL 16 concurrency/migration, cold-start seeding, and frontend `previewSync.ts` regression tests.
- **Verification Discipline:** Every defect fix and milestone was validated via executed commands (pytest, Ruff, Node 24 tests, `tsc -b && vite build`, live PostgreSQL 16.16) rather than static reading; frozen audit specifications (`audit/expected_results.json`, `audit/test_manifest.json`, `audit/run_audit.py`, `data/raw/intents.json`) remained bit-for-bit unmodified throughout.

### D. Documentation Assistance
- **AI Assistance:** Drafted and synchronized `README.md`, `ARCHITECTURE.md`, `SECURITY.md`, `EVALUATION_REPORT.md`, `docs/01..19`, `docs/INTERVIEW_GUIDE.md`, `docs/P0_IMPLEMENTATION_REPORT.md`, and `docs/GITHUB_PUBLICATION_PREFLIGHT.md`.
- **Developer Review:** `[DEVELOPER TO CONFIRM: Confirm final review of README.md, ARCHITECTURE.md, and walkthrough materials prior to submission.]`

---

## 4. Developer Identity & Remaining Confirmations

- **Project Owner (verified via local Git global config & active GitHub CLI auth):** `Gulshan Kumar` (`@GULSHANKUMAR6079`)
- **Final Submission Date:** `[DEVELOPER TO CONFIRM: YYYY-MM-DD — confirm exact submission date when submitting]`
- **External AI Tools Used Outside IDE:** `[DEVELOPER TO CONFIRM: Confirm "None" or list any external AI tools used outside this IDE]`
- **Final Documentation Review Sign-Off:** `[DEVELOPER TO CONFIRM: Initial/confirm final review before public push]`
- **Core Engineering Guarantee:** No critical safety guardrail (diet, allergens, unknown metadata, closed restaurants, server-side pricing, single-use confirmation IDs, >₹2,000 second confirmation, user ownership) relies solely on LLM prompts; all are enforced deterministically in backend Python code and database transactions.
