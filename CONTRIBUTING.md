# Contributing to Twiggy Genie

Thank you for your interest in **Twiggy Genie**. This guide outlines the local workflow, verification standards, and engineering guardrails for contributing to the repository.

## 1. Local Development Setup

1. Follow the setup steps in [README.md](README.md#project-setup) to configure `.env` from `.env.example`, install Python 3.12 dependencies (`requirements.txt`), apply Alembic migrations, seed the official dataset (`scripts/import_dataset.py`), and install frontend dependencies (`frontend/package.json`).
2. Never commit `.env`, API keys, Bearer tokens, database credentials, local SQLite files (`*.db`), or temporary PostgreSQL cluster directories.
3. Never connect local test runs to a production Neon database. PostgreSQL integration tests require an explicit isolated `TEST_POSTGRES_URL` pointing to a disposable non-production database.

## 2. Engineering & Safety Guardrails

Changes must preserve all core invariants:

- **Deterministic Enforcement Outside the LLM:** Dietary rules (`veg`, `jain`, `eggetarian`, `nonveg`), allergen checks, conservative rejection of unknown metadata, closed-restaurant blocking, server-side `Decimal` pricing, confirmation TTL/single-use/snapshot validation, and the `> ₹2,000` second-confirmation gate must remain enforced in backend code (`backend/app/services/`) and database transactions.
- **Shared Business Logic:** The REST API, Remote MCP Server (`/mcp`), and Genie agent must continue sharing the exact same eight MCP tools (`backend/app/mcp/tools.py`) and `commerce_service.py`.
- **Frozen Evaluation Artifacts:** Do not alter frozen audit specifications, expected results, or raw dataset files under `audit/` and `data/raw/`.
- **Database Schema Changes:** Create reversible Alembic migrations (`upgrade` and `downgrade`) under `backend/migrations/versions/` and verify them against PostgreSQL 16 as well as SQLite unit tests.

## 3. Required Pre-PR Verification

Run all relevant checks before opening a pull request:

> **PowerShell session note:** `$env:DATABASE_URL = "sqlite:///:memory:"` persists for the current terminal session and overrides `.env`. Use a dedicated test terminal, or run `Remove-Item Env:DATABASE_URL` after running backend tests before starting `uvicorn` or `alembic` in the same shell.

```powershell
# Backend lint
Push-Location backend
..\.venv\Scripts\ruff.exe check app tests ..\scripts\import_dataset.py
Pop-Location

# Backend unit & integration tests (SQLite isolation)
$env:DATABASE_URL = "sqlite:///:memory:"
.\.venv\Scripts\pytest.exe backend\tests -v -rs
Remove-Item Env:DATABASE_URL

# Optional: isolated PostgreSQL 16 transaction & migration tests
# $env:TEST_POSTGRES_URL = "postgresql+psycopg://USER:PASS@127.0.0.1:5433/twiggy_isolated_test"
# .\.venv\Scripts\pytest.exe backend\tests\integration\test_postgres_transactions.py -vv -rs

# Frontend tests & production TypeScript/Vite build
Push-Location frontend
npm test
npm run build
Pop-Location

# Whitespace & diff hygiene
git diff --check
```

## 4. Pull Request Expectations

- Keep pull requests focused on a single feature, fix, or documentation update.
- Include targeted regression tests for every bug fix or behavior change.
- Update [README.md](README.md) or [ARCHITECTURE.md](ARCHITECTURE.md) whenever architecture, environment variables, migrations, or public contracts change.
- Never report features as verified without executing the corresponding tests and recording honest scope (local isolated vs. live production).
