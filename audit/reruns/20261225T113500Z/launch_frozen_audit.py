"""Read-only isolation launcher for the unmodified frozen `audit/run_audit.py`.

Imports `audit/run_audit.py` verbatim without modifying a single byte of it,
redirects ONLY the output directory globals into this timestamped rerun folder
so historical `audit/evidence/` and `audit/reports/` are never overwritten,
and invokes `asyncio.run(run_audit.main())`.
"""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

RERUN_DIR = Path(__file__).resolve().parent
ROOT = RERUN_DIR.parents[2]
FROZEN_RUNNER = ROOT / "audit" / "run_audit.py"

spec = importlib.util.spec_from_file_location("frozen_run_audit", FROZEN_RUNNER)
assert spec is not None and spec.loader is not None
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

# Redirect ONLY output/scratch paths into the timestamped rerun directory
# (never touching historical audit/evidence/* or audit/reports/*)
ev_dir = RERUN_DIR / "evidence"
raw_rep_dir = RERUN_DIR / "raw_reports"
ev_dir.mkdir(parents=True, exist_ok=True)
raw_rep_dir.mkdir(parents=True, exist_ok=True)

mod.EVIDENCE_DIR = ev_dir
mod.REPORTS_DIR = raw_rep_dir
mod.TEST_DB_PATH = ev_dir / "audit_test.db"
mod.AG26_DB_PATH = ev_dir / "audit_ag26_peanut_only.db"

if __name__ == "__main__":
    asyncio.run(mod.main())
