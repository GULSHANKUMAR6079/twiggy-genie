# Phase 1 — Integrity & Preflight Report (Audit Rerun `20261225T113500Z`)

**Status:** **ALL PREFLIGHT CHECKS PASSED** — Ready for unmodified frozen audit execution.  
**Audit Role:** Independent Third-Party Software Auditor (read-only on application code, frozen audit artifacts, historical audit reports/evidence, and production database).

## 1. Frozen Artifact Integrity (SHA-256 Pre-Execution)

| Artifact | Pre-Execution SHA-256 | Baseline Match |
|---|---|---|
| `audit/expected_results.json` | `A3CD39D04CD7DA757041C3B54337E355B3031333243729356965F3110346722C` | **MATCH** |
| `audit/test_manifest.json` | `D281E4A72735F012B9CBDA6845B000A117FFCF2DA32D2C0F7BD37870C6F554D1` | **MATCH** |
| `audit/run_audit.py` | `906107C130D0F4AE161264F82BCCD2FF98F33DA0B2CCD4FD5F5B4E0A558D2488` | **UNMODIFIED** |
| `data/raw/intents.json` | `9135AEE90A94CC974C912253203610D96D07E3C94F9AFA4B1B42BD012DF0A2BC` | **MATCH** |

## 2. Historical Audit Report Integrity Baseline (Protected From Overwrite)

| Historical Report | Pre-Execution SHA-256 |
|---|---|
| `audit/reports/FINAL_AUDIT_REPORT.md` | `FEFC792636C0F7296D7647A1247E5AC0092D522DC9EDD969009AE8E61E6477EC` |
| `audit/reports/FINAL_AUDIT_RESULTS.json` | `F69EFD719FA700EFBF143E6AA3BB48A1F05F719FF3A72F7A04322713E5B1B426` |
| `audit/reports/FAILURES_AND_EVIDENCE.md` | `5FB26A8FA002CE40DEE477A32E9B46D271655E1CD0DCA27AC34F61A8539BD021` |
| `audit/reports/REQUIREMENT_COVERAGE.md` | `23237A67239247AD34730EF7B5B3CE257936F326E0D89DF1DEE3E95707F72100` |

## 3. Isolated Database & Production Safety Confirmation

- **Production Neon PostgreSQL:** Will **NOT** be accessed. `audit/run_audit.py` overrides `DATABASE_URL` to isolated SQLite test files (`sqlite:///...`) in both `setup_isolated_db()` and `start_uvicorn()`.
- **Output Isolation:** The unmodified `audit/run_audit.py` module is invoked via a non-invasive path-redirecting launcher (`audit/reruns/20261225T113500Z/launch_frozen_audit.py`) that binds ONLY output directories (`EVIDENCE_DIR`, `REPORTS_DIR`, `TEST_DB_PATH`, `AG26_DB_PATH`) into `audit/reruns/20261225T113500Z/` so historical `audit/evidence/` and `audit/reports/` remain 100% untouched. Zero test logic, assertions, or expectations are altered.

## 4. LLM Provider & Remediated Code Verification (No Secrets Printed)

- **Configured Primary Provider:** `gemini` (`gemini-2.5-flash`), key configured = `True`
- **Configured Fallback Provider:** `groq` (`llama-3.3-70b-versatile`), key configured = `True`, `llm_fallback_enabled` = `True`
- **Resolved Runtime Provider:** `FallbackLLMProvider(['gemini', 'groq'])`
- **Remediated Application Code Confirmed:** `remediated_symbols_ok=True` (`is_underspecified_vague_request`, `is_checkout_readiness_signal`, `is_degenerate_response`, `build_deterministic_tool_fallback`, `FallbackLLMProvider`, `is_jain_metadata_known`, nullable `Dish.jain_friendly` + `Dish.jain_known`), Alembic head = `['8b3c1f4d9a2e']`.
- **Audit Server Ports (`8011`, `8012`):** Verified free.
