# Twiggy Genie — GitHub Public Repository Preflight Audit

**Audit Timestamp (UTC):** `2026-12-25T20:55Z` (`2026-12-26 02:25 IST`)  
**Workspace Audited:** `D:\Twiggy`  
**Audit Mode:** Strictly read-only (`0` existing files modified, `0` files deleted, `0` frozen artifacts altered, Git **not** initialized, no remote repository created or pushed, zero secret values printed).

---

## Executive Readiness Summary

- **Real Secrets in Candidate Tracked Files:** **`0` detected** across `455` scanned text files (all `14` pattern hits verified as local placeholders or synthetic unit-test fixtures; `.env` is excluded and must remain ignored).
- **Duplicate Dataset Present:** **`twiggy_genie_v1/`** (`6` files, `0.93 MB`) is a **100% byte-for-byte duplicate** of `data/raw/` (`6/6` SHA-256 matches) and is **not** currently listed in `.gitignore`.
- **Unignored / Sensitive Local Artifacts Present on Disk:** `.env`, `5` SQLite `.db` files (`twiggy_dev.db` + `4` audit SQLite DBs), `4` `uvicorn_*.log` files, `.venv/` (`127.29 MB`), `frontend/node_modules/` (`~98 MB`), `frontend/dist/`, and `__pycache__`/`.ruff_cache`/`.pytest_cache` directories.
- **Machine Path / Username Exposure Found (Non-Frozen File):** `audit/development/POSTGRESQL_TEST_EVIDENCE.txt` lines `34` and `36` contain the local Windows user profile path (`C:\Users\<USER>\...`) and internal `.gemini\antigravity\brain\...` scratch path. Recommend redacting those two lines before the first commit.
- **Frozen Audit Artifacts (`9/9`):** Verified **100% intact** (exact SHA-256 match against original baselines).
- **Git & GitHub CLI Availability:** Both `git` (`v2.46.2.windows.1` at `C:\Program Files\Git\cmd\git.exe`) and `gh` (`v2.57.0` at `C:\Program Files\GitHub CLI\gh.exe`) are already installed on the host, though not on the default PowerShell session `PATH`.

---

## 1. Complete Workspace Directory Inventory (`D:\Twiggy`)

### Top-Level Directories

| Directory | File Count | Total Size (MB) | Classification |
|---|---:|---:|---|
| `backend/` | 138 *(incl. caches)* | 1.13 | **Track** *(ignore `__pycache__/`, `.pytest_cache/`, `.ruff_cache/`)* |
| `frontend/` | 7,238 *(incl. `node_modules/` & `dist/`)* | 98.35 | **Track source & tests** *(ignore `node_modules/`, `dist/`)* |
| `data/` | 9 (`raw/`: 6, `processed/`: 3) | 1.95 | **Track** *(official dataset & normalized provenance)* |
| `scripts/` | 3 *(incl. `__pycache__/`)* | 0.05 | **Track** *(ignore `__pycache__/`)* |
| `evals/` | 10 *(incl. `__pycache__/`)* | 0.17 | **Track** *(ignore `__pycache__/`)* |
| `reports/` | 1 (`dataset_validation.json`) | 0.01 | **Track** |
| `docs/` | 34 | 0.19 | **Track** |
| `audit/` | 306 *(incl. 4 `.db`, 4 `.log`, `__pycache__`)* | 7.06 | **Track frozen & report files** *(ignore `*.db`, `*.log`, `__pycache__/`; see Section 5 & 6)* |
| `twiggy_genie_v1/` | 6 | 0.93 | **DO NOT COMMIT** *(100% duplicate of `data/raw/`)* |
| `.venv/` | 6,003 | 127.29 | **DO NOT COMMIT** *(local Python virtualenv)* |
| `.ruff_cache/` | 8 | <0.01 | **DO NOT COMMIT** *(linter cache)* |

### Top-Level Root Files

| File | Size (bytes) | Classification |
|---|---:|---|
| `.env` | 1,124 | **DO NOT COMMIT (SECRETS)** |
| `twiggy_dev.db` | 1,163,264 | **DO NOT COMMIT (Local SQLite DB)** |
| `.env.example` | 1,174 | **Track** *(verified `0` secrets)* |
| `.gitignore` | 340 | **Track** *(update with proposed additions before `git add`)* |
| `README.md` | 16,533 | **Track** |
| `ARCHITECTURE.md` | 16,340 | **Track** |
| `SECURITY.md` | 7,643 | **Track** |
| `EVALUATION_REPORT.md` | 6,200 | **Track** |
| `FINAL_SUBMISSION_READINESS_AUDIT.md` | 41,404 | **Track** *(optional: keep or move under `docs/`)* |
| `Dockerfile` | 523 | **Track** |
| `docker-compose.yml` | 1,081 | **Track** *(verified local-only placeholder password)* |
| `render.yaml` | 568 | **Track** *(verified `0` secrets)* |
| `requirements.txt` | 1,268 | **Track** |

---

## 2. Proposed Tracked vs. Ignored Structure

### A. Proposed Tracked Directories & Files
```text
twiggy-genie/
├── backend/
│   ├── app/                  # FastAPI API, MCP server, Genie agent, services, policies, models
│   ├── migrations/           # Alembic migrations (6613203521bb -> 8b3c1f4d9a2e)
│   ├── tests/                # Unit, security, MCP, E2E, dataset seeding & PostgreSQL tests
│   ├── alembic.ini
│   └── pyproject.toml
├── frontend/
│   ├── src/                  # React + TypeScript UI + previewSync.ts
│   ├── tests/                # Node 24 previewSync regression tests
│   ├── index.html, package.json, package-lock.json, tsconfig.json, vite.config.ts, tailwind/postcss, vercel.json
├── data/
│   ├── raw/                  # Official unmodified Twiggy Genie v1 dataset (6 files)
│   └── processed/            # Normalized JSON & SHA-256 provenance
├── scripts/                  # validate_dataset.py, import_dataset.py
├── evals/                    # Reproducible 40-intent evaluation harness & JSON results
├── reports/                  # dataset_validation.json
├── docs/                     # Architecture deep-dives, diagrams, AI_USAGE_LOG.md, walkthrough & reports
├── audit/                    # Frozen specs, runner, reports, reruns & JSON evidence (excluding *.db, *.log, __pycache__)
├── Dockerfile
├── docker-compose.yml
├── render.yaml
├── requirements.txt
├── .env.example
├── .gitignore
├── README.md
├── ARCHITECTURE.md
├── SECURITY.md
└── EVALUATION_REPORT.md
```

### B. Files & Directories Found on Disk That MUST NOT Be Committed

| Category | Exact Paths Found on Disk | Covered by Current `.gitignore`? |
|---|---|---|
| **Secrets / Env Files** | `.env` (`1,124` bytes — contains live `DATABASE_URL`, `GEMINI_API_KEY`, `GROQ_API_KEY`) | Yes (`.env`, `.env.*`, `!.env.example`) |
| **SQLite Databases (5 files, 5.5 MB)** | `twiggy_dev.db`, `audit/evidence/audit_test.db`, `audit/evidence/audit_ag26_peanut_only.db`, `audit/reruns/20261225T113500Z/evidence/audit_test.db`, `audit/reruns/20261225T113500Z/evidence/audit_ag26_peanut_only.db` | Yes (`*.db`, `*.sqlite3`), **missing** `*.sqlite`, `*.db-wal`, `*.db-shm` |
| **Virtual Environments** | `.venv/` (`6,003` files, `127.29 MB`) | Yes (`.venv/`, `venv/`) |
| **Node Dependencies** | `frontend/node_modules/` (`~7,200` files, `~98 MB`) | Yes (`node_modules/`) |
| **Frontend Build Output** | `frontend/dist/` | Yes (`frontend/dist/`) |
| **Server Logs (4 files)** | `audit/evidence/uvicorn_8011.log`, `uvicorn_8012.log`, `audit/reruns/20261225T113500Z/evidence/uvicorn_8011.log`, `uvicorn_8012.log` | Yes (`*.log`) |
| **Python & Tool Caches** | `.ruff_cache/`, `backend/.ruff_cache/`, `backend/.pytest_cache/`, `20` `__pycache__/` dirs | Yes (`__pycache__/`, `.pytest_cache/`, `.ruff_cache/`) |
| **Duplicate Root Dataset** | `twiggy_genie_v1/` (`6` files, `0.93 MB`) | **NO — MUST ADD `twiggy_genie_v1/` to `.gitignore`** |
| **Temp PostgreSQL Files & Credentials** | `%TEMP%\twiggy_pg16_verify` verified deleted (`TEMP_PG_DIR_STILL_EXISTS=False`); none inside `D:\Twiggy` | **NO — recommend defensive patterns (`pgdata/`, `.test_cred`, `*.pid`, `.tmp_pg*`)** |

---

## 3. Configuration & Environment File Review

All repository configuration files were inspected read-only for embedded credentials:

| File | Result | Notes |
|---|---|---|
| `.env` | **Contains live secrets (DO NOT COMMIT)** | Present locally (`17` configured keys); values not read or printed. |
| `.env.example` | **Clean** | Contains only placeholder `USER:PASSWORD@HOST/DBNAME`, empty `GEMINI_API_KEY=` / `GROQ_API_KEY=`, and safe defaults (`GROQ_MODEL=openai/gpt-oss-120b`). |
| `render.yaml` | **Clean** | All secret keys (`DATABASE_URL`, `GEMINI_API_KEY`, `GROQ_API_KEY`, `CORS_ORIGINS`) use `sync: false`; zero credentials. |
| `docker-compose.yml` | **Clean (Local Dev Only)** | Uses standard local container password `twiggy_local_password` bound to local Compose service `postgres:5432`. |
| `Dockerfile` | **Clean** | Zero embedded secrets; reads env vars at runtime. |
| `backend/app/core/config.py` | **Clean** | Default `database_url` is local fallback `postgresql+psycopg://twiggy:twiggy@localhost:5432/twiggy`; all API keys default to `""`. |
| `backend/alembic.ini` | **Clean** | No `sqlalchemy.url` hardcoded; reads `DATABASE_URL` via `migrations/env.py`. |
| `backend/pyproject.toml` | **Clean** | Pytest & Ruff config only. |
| `frontend/vite.config.ts` & `vercel.json` | **Clean** | Local dev proxy (`127.0.0.1:8000`) and SPA rewrite only. |

---

## 4. Secret-Scan Methodology, Scope Limitations & Results

### Methodology
A read-only Python scanner evaluated `11` credential/secret regex patterns across all non-excluded text files in `D:\Twiggy`:
1. Google/Gemini API keys (`AIza...`)
2. Groq API keys (`gsk_...`)
3. OpenAI/generic `sk-...` keys
4. GitHub tokens (`ghp_`, `gho_`, `ghu_`, `ghs_`, `ghr_`, `github_pat_`)
5. AWS Access Key IDs (`AKIA...`)
6. Neon password tokens (`npg_...`)
7. Twiggy Bearer tokens (`tg_...` ≥16 chars)
8. PEM private key headers (`-----BEGIN ... PRIVATE KEY-----`)
9. Credentialed PostgreSQL connection URLs (`postgres(ql)?(+driver)?://user:pass@host`)
10. Literal `Authorization: Bearer <token>` headers
11. Hardcoded secret env assignments (`GEMINI_API_KEY=...`, `GROQ_API_KEY=...`, `API_KEY=...`, `SECRET_KEY=...`, `DB_PASSWORD=...`)

### Scope & Honest Limitations (NOT Exhaustive)
- **Scanned:** `455` text files across `backend/`, `frontend/src/`, `frontend/tests/`, `data/`, `scripts/`, `evals/`, `reports/`, `docs/`, `audit/` (including `audit/evidence/*.json` and `uvicorn_*.log`), and root files.
- **Excluded / Not Scanned:** `.env` (known secret file, never committed), `.venv/`, `frontend/node_modules/`, `frontend/dist/`, `.ruff_cache/`, `.pytest_cache/`, `__pycache__/`, `twiggy_genie_v1/`, and `5` binary SQLite `.db` files.
- **Limitation:** Pattern-based scanning detects known key formats, URLs, and labeled assignments; it does not mathematically guarantee absence of arbitrary unlabeled high-entropy strings or secrets inside excluded binaries. Running a dedicated secret scanner (e.g., `gitleaks` or GitHub Push Protection) on the staged tree before pushing adds a second independent check.

### Findings Summary (`0` Real Secrets Found)

| Category | Matches | Verification Outcome |
|---|---:|---|
| `google_api_key`, `groq_api_key`, `openai_or_sk_key`, `github_token`, `aws_access_key`, `neon_password_token`, `private_key_block`, `bearer_header_literal` | **0** | Clean |
| `db_conn_string_with_creds` | **7** | **All 7 verified placeholders/localhost:** `.env.example:4`, `docker-compose.yml:25`, `backend/app/core/config.py:15`, `audit/development/DEFECT_REMEDIATION_REPORT.md:160,219`, `audit/development/POSTGRESQL_TEST_REMEDIATION.md:82,87` |
| `hardcoded_secret_assign` | **5** | **All 5 verified synthetic unit-test literals** (`api_key="test-groq-key"`) in `backend/tests/unit/test_llm_resilience.py` lines `152, 187, 209, 220, 242` |
| `twiggy_bearer_token` | **2** | **Both verified intentionally invalid negative-test literals:** `audit/run_audit.py:403` (`tg_invalid_audit_token_999`) and `backend/tests/integration/test_commerce_and_security.py:126` (`tg_totally_forged_invalid_token_12345`) |

---

## 5. Internal Machine Paths, Private URLs & Personal Information Audit

| Finding Type | Files Affected | Exact Details & Recommendation |
|---|---:|---|
| **Windows User Profile Path (`C:\Users\<USER>`) & `.gemini\antigravity\brain` Scratch Path** | **1 file** (`2` occurrences) | **`audit/development/POSTGRESQL_TEST_EVIDENCE.txt` lines `34` and `36`** contain `C:\Users\<USER>\.gemini\antigravity\brain\...\scratch\run_pg_live_verify.py` and `C:\Users\<USER>\AppData\Local\Temp\twiggy_pg16_verify\pgdata`. **Recommendation (P0 before push):** Redact the username and scratch directory to `%USERPROFILE%` / `%TEMP%` in this non-frozen evidence log (or exclude `audit/development/POSTGRESQL_TEST_EVIDENCE.txt` if preferred). |
| **Local Workspace Drive Path (`D:\Twiggy`)** | **11 files** | Found in non-frozen docs (`audit/development/POSTGRESQL_TEST_EVIDENCE.txt` [39], `DEFECT_REMEDIATION_REPORT.md` [18], `POSTGRESQL_TEST_REMEDIATION.md` [9], `GROQ_FALLBACK_REMEDIATION.md` [8], `POSTGRESQL_LIVE_VERIFICATION.md` [3], `docs/P0_IMPLEMENTATION_REPORT.md` [4], `FINAL_SUBMISSION_READINESS_AUDIT.md` [2]) and frozen/historical audit files (`audit/run_audit.py` [5], `audit/reports/FINAL_AUDIT_REPORT.md` [3], `audit/reruns/20261225T113500Z/...` [5]). Contains no personal username; **do NOT modify frozen files**. |
| **Private Production URLs (`*.neon.tech`)** | **0 files** | Zero Neon hostnames or private URLs found outside `.env`. |
| **Email Addresses / PII** | **0 personal emails** | All `4` unique email addresses found across `audit/evidence/` and `audit/reports/` use synthetic `@example.com` test domains. |
| **Developer Confirmation Placeholders** | **1 file** | `docs/AI_USAGE_LOG.md` contains `[DEVELOPER TO CONFIRM: ...]` placeholders for project owner sign-off and any external AI tools used outside the IDE. Fill in before final submission. |

---

## 6. Dataset Duplication Analysis (`twiggy_genie_v1/` vs `data/raw/`)

Every file in root `twiggy_genie_v1/` was compared by byte size and SHA-256 against `data/raw/`:

| Filename | Size (bytes) | SHA-256 Prefix | Byte-Identical to `data/raw/`? |
|---|---:|---|---|
| `dishes.csv` | 191,365 | `ED8FE10BC0F576BE` | **YES** |
| `dishes.json` | 720,446 | `C83E1DEA36BC499C` | **YES** |
| `intents.json` | 8,788 | `9135AEE90A94CC97` | **YES** |
| `README.md` | 1,438 | `15EE2593A9CF02BF` | **YES** |
| `restaurants.csv` | 16,460 | `49DD90A100C5CAB7` | **YES** |
| `restaurants.json` | 35,463 | `4B5456C2FC5D90E8` | **YES** |

- **Extra files in either directory:** `0`.
- **Code/test references to `twiggy_genie_v1/`:** `0` runtime imports (only `8` prose/provenance references to the source ZIP name). All scripts, tests, Dockerfile, and frozen audit code read `data/raw/`.
- **Recommendation:** Commit **`data/raw/`** (plus `data/processed/` and `reports/dataset_validation.json`) and **ignore `twiggy_genie_v1/`** in `.gitignore`.

---

## 7. Frozen Audit Artifacts (Verified Unchanged — Must Remain Untouched)

All `9/9` frozen audit baseline artifacts verified exact SHA-256 match:

| Frozen Artifact | Verified SHA-256 | Match? |
|---|---|---|
| `audit/expected_results.json` | `A3CD39D04CD7DA757041C3B54337E355B3031333243729356965F3110346722C` | **EXACT MATCH** |
| `audit/test_manifest.json` | `D281E4A72735F012B9CBDA6845B000A117FFCF2DA32D2C0F7BD37870C6F554D1` | **EXACT MATCH** |
| `audit/run_audit.py` | `906107C130D0F4AE161264F82BCCD2FF98F33DA0B2CCD4FD5F5B4E0A558D2488` | **EXACT MATCH** |
| `data/raw/intents.json` | `9135AEE90A94CC974C912253203610D96D07E3C94F9AFA4B1B42BD012DF0A2BC` | **EXACT MATCH** |
| `audit/reports/FINAL_AUDIT_REPORT.md` | `FEFC792636C0F7296D7647A1247E5AC0092D522DC9EDD969009AE8E61E6477EC` | **EXACT MATCH** |
| `audit/reports/FINAL_AUDIT_RESULTS.json` | `F69EFD719FA700EFBF143E6AA3BB48A1F05F719FF3A72F7A04322713E5B1B426` | **EXACT MATCH** |
| `audit/reports/FAILURES_AND_EVIDENCE.md` | `5FB26A8FA002CE40DEE477A32E9B46D271655E1CD0DCA27AC34F61A8539BD021` | **EXACT MATCH** |
| `audit/reports/REQUIREMENT_COVERAGE.md` | `23237A67239247AD34730EF7B5B3CE257936F326E0D89DF1DEE3E95707F72100` | **EXACT MATCH** |
| `audit/reruns/20261225T113500Z/RERUN_RESULTS.json` | `B6AE37018598A579E1E7AC08C9242BC6FDD5B262FA833C5390CD98D58DE53BFF` | **EXACT MATCH** |

---

## 8. Proposed `.gitignore` (Review Before Applying — NOT Applied)

```gitignore
# --- Secrets & Environment Files ---
.env
.env.*
!.env.example
.test_cred

# --- Python ---
__pycache__/
*.py[cod]
*$py.class
.venv/
venv/
.pytest_cache/
.ruff_cache/
.mypy_cache/
*.egg-info/
.coverage
htmlcov/

# --- Node & Frontend Build ---
node_modules/
frontend/dist/
coverage/
*.tsbuildinfo

# --- Local Databases & Temporary PostgreSQL Clusters ---
*.db
*.db-wal
*.db-shm
*.sqlite
*.sqlite3
pgdata/
.tmp_pg*/
twiggy_pg16_verify/
*.pid

# --- Logs ---
*.log

# --- Duplicate Raw Archive & Scratch Data ---
# Official dataset is committed under data/raw/
twiggy_genie_v1/
data/scratch/

# --- OS & Editors ---
.DS_Store
Thumbs.db
.vscode/
.idea/
```

---

## 9. Risks & Unresolved Questions for the Developer Before First Commit

1. **Username Path in `audit/development/POSTGRESQL_TEST_EVIDENCE.txt` (Lines 34 & 36):** Should we anonymize `C:\Users\<USER>` → `%USERPROFILE%` before committing? *(Strongly recommended — takes 5 seconds and prevents exposing your local Windows username and scratch directory path.)*
2. **`audit/evidence/` & `audit/reruns/*/evidence/` JSON Volume (~270 small JSON evidence files, ~1.8 MB after ignoring `*.db` and `*.log`):** Keeping them provides complete verifiable audit traceability for judges; confirm whether you want all JSON evidence tracked (recommended for hackathon transparency) or only summary reports tracked.
3. **`FINAL_SUBMISSION_READINESS_AUDIT.md` Location:** Currently at repo root (`41 KB`). Decide whether to keep at root or move under `docs/` before initial commit so root stays focused (`README.md`, `ARCHITECTURE.md`, `SECURITY.md`, `EVALUATION_REPORT.md`).
4. **Complete `[DEVELOPER TO CONFIRM]` Placeholders in `docs/AI_USAGE_LOG.md`:** Confirm your name/GitHub handle and whether any external AI tools were used outside this IDE before pushing publicly.
5. **Confirm Repository Creation Timing:** Per the hackathon rubric ("Repository created after brief unlock"), create a **brand-new** public GitHub repository when ready to push.

---

## 10. Exact Recommended Commands for First Git Initialization (Do NOT Run Until Ready)

Note: `git` and `gh` are already installed on this machine (`C:\Program Files\Git\cmd\git.exe` and `C:\Program Files\GitHub CLI\gh.exe`), just absent from the default PowerShell `PATH`.

```powershell
# 1. Add installed Git and GitHub CLI to current PowerShell session PATH
$env:PATH = "C:\Program Files\Git\cmd;C:\Program Files\GitHub CLI;$env:PATH"
git --version
gh --version

# 2. Apply the proposed .gitignore (and redact lines 34 & 36 of audit/development/POSTGRESQL_TEST_EVIDENCE.txt) FIRST!

# 3. Initialize repository on branch `main`
Set-Location D:\Twiggy
git init -b main

# 4. Dry-run verify ignored vs untracked files BEFORE staging anything
git status --ignored --short

# 5. Stage files and explicitly verify ZERO forbidden files are staged
git add .
git ls-files | Select-String -Pattern "(^\.env$|twiggy_dev\.db|\.db$|\.log$|twiggy_genie_v1|\.venv|node_modules|frontend/dist)"
# MUST return empty!

# 6. Check whitespace/merge hygiene and review staged file count
git diff --cached --check
(git diff --cached --name-only).Count

# 7. Create initial commit
git commit -m "Initial commit: Twiggy Genie MCP-powered AI food ordering platform"

# 8. Authenticate GitHub CLI (if not already logged in) and create a brand-new public repo
gh auth status
gh repo create twiggy-genie --public --source=. --remote=origin --push
```
