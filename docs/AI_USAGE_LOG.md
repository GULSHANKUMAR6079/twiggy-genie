# Twiggy Genie — AI Usage Log

This document transparently records how AI tools were used while building, testing, auditing, and documenting **Twiggy Genie** for the AccioJob AI Engineer Round 2 assessment, separating AI assistance from developer decisions, environment provisioning, review, and verification.

> **Truthfulness Policy:** Every tool, model, commit, artifact, and timestamp listed below reflects verifiable project workspace, Git, or deployment records. Anything that cannot be verified from repository records is stated explicitly as unverified rather than guessed or invented.

---

## 1. AI Tools & Runtime Models Used

| Role | Tool / Model | Verifiable Source | Scope of Use |
|---|---|---|---|
| **IDE Coding & Engineering Assistant** | Antigravity AI coding assistant (Google DeepMind agentic IDE assistant) | Workspace development session & engineering/audit reports | Architecture drafting, backend/frontend implementation assistance, test authoring, independent audit execution, defect remediation, isolated PostgreSQL 16 verification, documentation |
| **Application Runtime Primary LLM** | Google Gemini (`gemini-2.5-flash` via `google-genai`) | `.env.example`, `render.yaml`, `backend/app/agent/llm_provider.py`, `EVALUATION_REPORT.md` | Live Genie conversational agent tool calling & 40-intent evaluation |
| **Application Runtime Fallback LLM** | Groq (`openai/gpt-oss-120b` via Groq OpenAI-compatible API) | `.env.example`, `render.yaml`, `audit/development/GROQ_FALLBACK_REMEDIATION.md`, `GROQ_MODEL_COMPARISON.md` | Live cross-provider failover on Gemini HTTP 429/timeout/5xx |
| **External AI Tools (Outside IDE)** | *Unverified from repository records* | Not tracked in Git or workspace artifacts | Only the IDE assistant and runtime Gemini/Groq APIs above are verifiable from repository records; any external chat tools used outside this IDE are not recorded in project artifacts. |

---

## 2. Verifiable Development, Audit & Deployment Timeline

| Date (UTC) | Milestone / Commit / Artifact | AI Assistance Role | Developer & Automated Verification Role |
|---|---|---|---|
| `2026-12-25 08:57Z` | Dataset validation (`reports/dataset_validation.json`) | Authored `scripts/validate_dataset.py` & `scripts/import_dataset.py` | Developer supplied official `twiggy_genie_v1` archive; script verified `120` restaurants, `3,000` dishes, `100%` JSON/CSV parity, `8` prompt-injection descriptions |
| `2026-12-25 09:45Z` | 40-intent live evaluation (`EVALUATION_REPORT.md`) | Authored `evals/run_evals.py` & executed 40 official intents on `gemini-2.5-flash` | Developer provisioned API keys in local `.env`; harness recorded `90.0%` (`36/40`) success, `0.0%` constraint violations, and `4` dataset sparsity conflicts honestly |
| `2026-12-25 10:19Z–10:40Z` | Independent Third-Party Audit #1 (`audit/reports/FINAL_AUDIT_REPORT.md`) | Executed 134 frozen tests (`124 PASS`, `8 FAIL`, `2 BLOCKED`, `0` critical security failures) | Frozen spec SHA-256 hashed (`A3CD39D0...`); confirmed `AG-14`, `AG-16`, `AG-17`, `AG-27`, `INTENT-04`, `INTENT-39` defects without weakening assertions |
| `2026-12-25 11:36Z–11:45Z` | Post-remediation Frozen Audit Rerun #2 (`audit/reruns/20261225T113500Z/`) | Implemented P0/P1 fixes (`AG-14`, `AG-16`, `AG-17`, Alembic `8b3c1f4d9a2e`, `FallbackLLMProvider`) and ran unmodified frozen audit | Verified `64/64` non-LLM + `19/19` executed live agent turns (`AG-14/16/17` `FAIL -> PASS`); honestly reported `50` tests `BLOCKED` by Gemini quota + pre-fix Groq `404 model_not_found` |
| `2026-12-25` | Groq Fallback & Model Capacity Verification (`audit/development/GROQ_FALLBACK_REMEDIATION.md`, `GROQ_MODEL_COMPARISON.md`) | Benchmarked `openai/gpt-oss-120b` vs `openai/gpt-oss-20b` on live Groq account & repaired fallback | Live tool-calling smoke tests + `12/12` resilience unit tests passed; measured `8,000 TPM / 100 RPD` free-tier ceilings |
| `2026-12-25 20:13Z` | Isolated PostgreSQL 16.16 Live Verification (`audit/development/POSTGRESQL_LIVE_VERIFICATION.md`) | Provisioned official EDB portable PostgreSQL 16.16 (SHA-256 + Authenticode verified) on `127.0.0.1:5433`, ran migrations & tests, tore down cluster | `5/5` PostgreSQL integration tests + `100/100` full backend suite passed natively; verified `0` production Neon connections |
| `2026-12-25 20:32Z` | P0 Production Readiness & Preview Sync Fixes (`docs/P0_IMPLEMENTATION_REPORT.md`) | Updated `render.yaml`, startup `validate_runtime_llm_config`, zero-write idempotent `import_dataset.py`, `OrderOut.confirmation_id`, and `frontend/src/previewSync.ts` | Verified `21/21` seeding/LLM tests, `104 passed / 5 skipped` backend suite, `6/6` Node 24 frontend tests, `tsc -b && vite build`, Ruff clean, `9/9` frozen hashes intact |
| `2026-12-25 20:55Z–21:05Z` | GitHub Preflight, Stage 1 & Stage 2 (`docs/GITHUB_PUBLICATION_PREFLIGHT.md`, `GITHUB_STAGE1_REPORT.md`, `GITHUB_STAGE2_REPORT.md`), Commit `a39fabf` | Applied publication-safe `.gitignore`, anonymized local paths, explicit allowlist staging (`453` files, `0` secrets) | Developer reviewed, committed (`a39fabf`), and published `https://github.com/GULSHANKUMAR6079/twiggy-genie` |
| `2026-12-25 21:25Z` | Render Linux Docker Dependency Fix (Commit `7a97e0e`) | Scoped `pywin32==312; sys_platform == "win32"` in `requirements.txt` after Render Linux build failure | Verified `65/65` Linux Python 3.12 wheels (`uv pip compile` + `pip --dry-run`), `104 passed / 5 skipped` backend tests, Ruff clean; developer committed (`7a97e0e`) and deployed backend on Render (`https://twiggy-genie-api-e9rq.onrender.com`) |
| `2026-12-25 21:58Z` | Desktop/Mobile Cart Access Fix (Commit `9f17e16`) | Added chat header Cart button, responsive desktop/mobile `CartPanel` drawer (`cartUi.ts`, `ChatView.tsx`, `CartPanel.tsx`, `App.tsx`), and `6` component + SSE regression tests (`cartAccess.test.ts`) | Developer tested live deployed Vercel app (spotted missing cart access after adding Rasmalai via chat); verified `12/12` frontend tests and `tsc -b && vite build` clean; developer committed (`9f17e16`) and deployed frontend on Vercel |

---

## 3. Usage by Engineering Category (AI Assistance vs. Developer Ownership)

### A. Architecture & Planning
- **AI Assistance:** Drafted modular monolith architecture separating FastAPI REST endpoints, Remote Streamable HTTP MCP server (`/mcp`), Genie agent orchestrator, and shared `commerce_service.py` + `policy_engine.py`; produced Mermaid diagrams (`docs/diagrams/*.mmd`) and `ARCHITECTURE.md`.
- **Developer Ownership & Decisions:** Selected Python/FastAPI stack, chose Gemini primary + Groq fallback for free-tier accessibility, provisioned local `.env`, Neon Serverless PostgreSQL, Render Docker backend, Vercel frontend, and GitHub repository (`GULSHANKUMAR6079/twiggy-genie`), and controlled all commit, push, and deployment gates.

### B. Code Generation & Implementation Assistance
- **AI Assistance:**
  - Implemented SQLAlchemy 2 ORM models (`backend/app/models/entities.py`), Alembic migrations (`6613203521bb_initial_schema.py`, `8b3c1f4d9a2e_nullable_jain_metadata.py`), and dataset validation/idempotent seeding (`scripts/validate_dataset.py`, `scripts/import_dataset.py`).
  - Implemented Commerce API, centralized deterministic `policy_engine.py`, simulated Haversine `eta.py`, lazy order lifecycle simulator (`lifecycle.py`), Streamable HTTP MCP server (`backend/app/mcp/server.py`, `tools.py`), and Genie orchestrator (`orchestrator.py`, `llm_provider.py`, `prompts.py`).
  - Implemented React + TypeScript + Tailwind frontend (`frontend/src/`) including SSE streaming, real MCP tool execution traces, accessible Cart button & `CartPanel` (`cartUi.ts`), two-step confirmation cards (`OrderPreviewCard.tsx`, `previewSync.ts`), Discover view, Orders SSE tracking, and Profile/MCP token view.
- **Developer Verification:** Supplied official dataset archive, configured secrets outside Git, caught real deployment and UX defects during live Render/Vercel testing (`pywin32` Linux build error and missing cart access after adding Rasmalai), directed targeted fixes, and committed changes (`a39fabf`, `7a97e0e`, `9f17e16`).

### C. Debugging, Testing & Audit Discipline
- **AI Assistance:** Authored unit, 20 security, live MCP Streamable HTTP (`mcp.client.streamable_http`), E2E SSE, PostgreSQL 16 concurrency/migration, cold-start seeding, and frontend (`previewSync.test.ts`, `cartAccess.test.ts`) regression tests.
- **Verification Discipline:** Every defect fix and milestone was verified via executed commands (pytest, Ruff, Node 24 tests, `tsc -b && vite build`, `uv pip compile`/`pip --dry-run`, or isolated PostgreSQL 16.16) rather than static code reading; all `9/9` frozen audit baseline artifacts remained bit-for-bit unmodified throughout.

### D. Documentation Assistance
- **AI Assistance:** Drafted and synchronized `README.md`, `ARCHITECTURE.md`, `SECURITY.md`, `EVALUATION_REPORT.md`, `docs/01..19`, `docs/INTERVIEW_GUIDE.md`, `docs/P0_IMPLEMENTATION_REPORT.md`, `docs/GITHUB_PUBLICATION_PREFLIGHT.md`, `docs/GITHUB_STAGE1_REPORT.md`, and `docs/GITHUB_STAGE2_REPORT.md`.
- **Developer Review Status:** Commits `a39fabf`, `7a97e0e`, and `9f17e16` were reviewed and committed by `Gulshan Kumar (@GULSHANKUMAR6079)`; final manual review of this documentation update occurs when the project owner commits and pushes it to `main`.

---

## 4. Ownership & Verification Summary

- **Project Owner (verified from Git commit author & GitHub repository):** `Gulshan Kumar` (`@GULSHANKUMAR6079`) — https://github.com/GULSHANKUMAR6079/twiggy-genie
- **Deployment & Finalization Date:** `2026-12-26` (ahead of `2026-12-27 23:59 IST` submission deadline; exact portal submission timestamp is recorded by the project owner upon submission).
- **Unverified External Activity Note:** Repository records cannot prove or disprove whether any external AI chat tools were consulted outside this IDE session; no external tool usage is fabricated or omitted under false certainty.
- **Core Engineering Guarantee:** No critical safety guardrail (diet, allergens, unknown metadata, closed restaurants, server-side pricing, single-use confirmation IDs, >₹2,000 second confirmation, user ownership) relies solely on LLM prompts; all are enforced deterministically in backend Python code and database transactions.
