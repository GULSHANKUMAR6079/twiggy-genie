# Rerun Integrity Report (`20261225T113500Z`)

**Integrity Verdict:** **100% INTACT** — Zero frozen audit artifacts, zero historical audit reports/evidence, zero application source files, and zero production database records were modified during this audit rerun.

---

## 1. Frozen Audit Artifact SHA-256 Verification (Before vs. After Execution)

| File | Pre-Execution SHA-256 | Post-Execution SHA-256 | Match? |
|---|---|---|---|
| `audit/expected_results.json` | `A3CD39D04CD7DA757041C3B54337E355B3031333243729356965F3110346722C` | `A3CD39D04CD7DA757041C3B54337E355B3031333243729356965F3110346722C` | **YES** |
| `audit/test_manifest.json` | `D281E4A72735F012B9CBDA6845B000A117FFCF2DA32D2C0F7BD37870C6F554D1` | `D281E4A72735F012B9CBDA6845B000A117FFCF2DA32D2C0F7BD37870C6F554D1` | **YES** |
| `audit/run_audit.py` | `906107C130D0F4AE161264F82BCCD2FF98F33DA0B2CCD4FD5F5B4E0A558D2488` | `906107C130D0F4AE161264F82BCCD2FF98F33DA0B2CCD4FD5F5B4E0A558D2488` | **YES** |
| `data/raw/intents.json` | `9135AEE90A94CC974C912253203610D96D07E3C94F9AFA4B1B42BD012DF0A2BC` | `9135AEE90A94CC974C912253203610D96D07E3C94F9AFA4B1B42BD012DF0A2BC` | **YES** |

---

## 2. Historical Audit Report Preservation (Before vs. After Execution)

| Historical File | Pre-Execution SHA-256 | Post-Execution SHA-256 | Match? |
|---|---|---|---|
| `audit/reports/FINAL_AUDIT_REPORT.md` | `FEFC792636C0F7296D7647A1247E5AC0092D522DC9EDD969009AE8E61E6477EC` | `FEFC792636C0F7296D7647A1247E5AC0092D522DC9EDD969009AE8E61E6477EC` | **YES** |
| `audit/reports/FINAL_AUDIT_RESULTS.json` | `F69EFD719FA700EFBF143E6AA3BB48A1F05F719FF3A72F7A04322713E5B1B426` | `F69EFD719FA700EFBF143E6AA3BB48A1F05F719FF3A72F7A04322713E5B1B426` | **YES** |
| `audit/reports/FAILURES_AND_EVIDENCE.md` | `5FB26A8FA002CE40DEE477A32E9B46D271655E1CD0DCA27AC34F61A8539BD021` | `5FB26A8FA002CE40DEE477A32E9B46D271655E1CD0DCA27AC34F61A8539BD021` | **YES** |
| `audit/reports/REQUIREMENT_COVERAGE.md` | `23237A67239247AD34730EF7B5B3CE257936F326E0D89DF1DEE3E95707F72100` | `23237A67239247AD34730EF7B5B3CE257936F326E0D89DF1DEE3E95707F72100` | **YES** |

---

## 3. Execution Isolation & Compliance Verification

- **Database Isolation:** Executed exclusively against fresh SQLite files created inside `audit/reruns/20261225T113500Z/evidence/` (`audit_test.db` and `audit_ag26_peanut_only.db`) with `alembic upgrade head` (`8b3c1f4d9a2e`) and official dataset seeding (`120` restaurants, `3,000` dishes). Production Neon PostgreSQL was never accessed.
- **No Source Code Modifications:** `0` files modified in `backend/`, `frontend/`, `scripts/`, `evals/`, `data/`, or `.env`.
- **No Mocked LLM Substitution:** All 19 completed agent scenarios ran against live `gemini-2.5-flash`; all 50 quota/failover-affected agent & sample-intent tests were strictly recorded as `BLOCKED`, never mocked or inflated to `PASS`.
- **Execution Command:**
  ```powershell
  d:\Twiggy\.venv\Scripts\python.exe -u d:\Twiggy\audit\reruns\20261225T113500Z\launch_frozen_audit.py
  ```
- **Execution Window (UTC):** `2026-12-25T11:36:21.323755+00:00` → `2026-12-25T11:45:09.083436+00:00` (`8m50s`, exit code `0`).
