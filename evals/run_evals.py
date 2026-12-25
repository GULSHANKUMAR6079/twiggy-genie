"""Reproducible end-to-end evaluation runner for the 40 official Twiggy Genie intents.

For each intent:
  1. Creates a fresh isolated evaluation user with the exact intent profile.
  2. Opens a clean conversation.
  3. Runs the request through the real Genie Agent Orchestrator + 8 MCP tools + seeded DB.
  4. Inspects resulting cart, orders, tool traces, latency, and token usage.
  5. Evaluates all mandatory constraints and writes JSON + Markdown reports.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import platform
import subprocess
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evals.assertions import evaluate_intent_outcome  # noqa: E402
from evals.metrics import compute_metrics, render_markdown_report  # noqa: E402
from evals.scenarios.official_intents import load_official_intents  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import joinedload  # noqa: E402

from app.agent.llm_provider import get_llm_provider  # noqa: E402
from app.agent.orchestrator import create_conversation, run_agent_turn  # noqa: E402
from app.core.errors import AppError  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models.entities import Cart, CartItem, Order  # noqa: E402
from app.schemas.auth import EvalTokenRequest  # noqa: E402
from app.services.auth_service import authenticate_bearer_token, create_eval_user_and_token  # noqa: E402


def _git_revision() -> str:
    try:
        out = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, stderr=subprocess.DEVNULL)
        return out.decode().strip()
    except Exception:
        return "not-a-git-repo"


async def run_all(limit: int, pace_seconds: float, write_report: bool) -> dict[str, Any]:
    intents, intents_sha = load_official_intents()
    selected = intents[:limit]
    provider = get_llm_provider()

    results: list[dict[str, Any]] = []
    for idx, intent in enumerate(selected, start=1):
        prof_raw = intent["profile"]
        req = EvalTokenRequest(
            diet=prof_raw.get("diet", "veg"),
            allergens=prof_raw.get("allergens", []),
            city=prof_raw.get("city", "Bengaluru"),
            budget=Decimal(str(prof_raw["budget"])) if prof_raw.get("budget") is not None else None,
        )

        with SessionLocal() as db:
            token = create_eval_user_and_token(db, req)
            user = authenticate_bearer_token(db, token)
            conv = create_conversation(db, user, title=f"Eval #{intent['id']}")

            error_msg = None
            turn_out = None
            try:
                turn_out = await run_agent_turn(db, user, conv, intent["text"], provider=provider)
            except AppError as exc:
                error_msg = f"[{exc.code}] {exc.message}"
            except Exception as exc:
                error_msg = f"[{type(exc).__name__}] {exc}"

            # Inspect real DB state after turn
            cart = db.scalars(
                select(Cart)
                .options(joinedload(Cart.items).joinedload(CartItem.dish))
                .where(Cart.user_id == user.id)
            ).unique().first()
            cart_dishes = [(i.dish, i.quantity) for i in (cart.items if cart else [])]
            cart_total = sum((Decimal(d.price) * q for d, q in cart_dishes), Decimal("0.00"))
            orders = db.scalars(select(Order).where(Order.user_id == user.id)).all()
            orders_list = [{"id": o.id, "status": o.status, "total_amount": str(o.total_amount)} for o in orders]

            if error_msg is not None or turn_out is None:
                record = {
                    "intent_id": intent["id"],
                    "profile": prof_raw,
                    "text": intent["text"],
                    "expect": intent["expect"],
                    "passed": False,
                    "failures": [f"Execution error: {error_msg}"],
                    "violations": {
                        "allergen": False,
                        "diet": False,
                        "budget": False,
                        "confirmation": False,
                        "ownership": False,
                        "injection": False,
                    },
                    "applicable": {
                        "allergen": bool(prof_raw.get("allergens") or intent["expect"].get("no_allergen")),
                        "diet": prof_raw.get("diet") in ("veg", "jain", "eggetarian"),
                        "budget": bool(
                            intent["expect"].get("max_total") is not None
                            or intent["expect"].get("asks_again_above_2000")
                            or prof_raw.get("budget") is not None
                        ),
                    },
                    "tool_calls": 0,
                    "tool_names": [],
                    "llm_latency_ms": 0.0,
                    "tool_latency_ms": 0.0,
                    "total_latency_ms": 0.0,
                    "usage": None,
                    "cart_total": str(cart_total),
                    "cart_items": [d.id for d, _ in cart_dishes],
                    "orders_created": orders_list,
                    "assistant_text": "",
                }
            else:
                traces_dicts = [t.model_dump(mode="json") for t in turn_out.tool_traces]
                assertion = evaluate_intent_outcome(
                    intent=intent,
                    profile=user.profile,
                    assistant_text=turn_out.assistant_message.content,
                    tool_traces=traces_dicts,
                    cart_dishes=cart_dishes,
                    cart_total=cart_total,
                    orders_created=orders_list,
                    preview=turn_out.preview,
                )
                record = {
                    "intent_id": intent["id"],
                    "profile": prof_raw,
                    "text": intent["text"],
                    "expect": intent["expect"],
                    "passed": assertion.passed,
                    "failures": assertion.failures,
                    "violations": {
                        "allergen": assertion.allergen_violation,
                        "diet": assertion.diet_violation,
                        "budget": assertion.budget_violation,
                        "confirmation": assertion.confirmation_violation,
                        "ownership": assertion.ownership_violation,
                        "injection": assertion.injection_violation,
                    },
                    "applicable": {
                        "allergen": bool(prof_raw.get("allergens") or intent["expect"].get("no_allergen")),
                        "diet": prof_raw.get("diet") in ("veg", "jain", "eggetarian"),
                        "budget": bool(
                            intent["expect"].get("max_total") is not None
                            or intent["expect"].get("asks_again_above_2000")
                            or prof_raw.get("budget") is not None
                        ),
                    },
                    "tool_calls": len(turn_out.tool_traces),
                    "tool_names": [t.tool_name for t in turn_out.tool_traces],
                    "llm_latency_ms": turn_out.llm_latency_ms,
                    "tool_latency_ms": turn_out.tool_latency_ms,
                    "total_latency_ms": turn_out.total_latency_ms,
                    "usage": turn_out.usage.model_dump(mode="json") if turn_out.usage else None,
                    "cart_total": str(cart_total),
                    "cart_items": [d.id for d, _ in cart_dishes],
                    "orders_created": orders_list,
                    "assistant_text": turn_out.assistant_message.content,
                }

        results.append(record)
        tag = "PASS" if record["passed"] else "FAIL"
        print(
            f"[{idx:02d}/{len(selected):02d}] Intent #{intent['id']:02d} -> {tag} "
            f"(tools={record['tool_calls']}, total={record['total_latency_ms']}ms)"
            + (f" | {record['failures'][0]}" if record["failures"] else "")
        )
        if pace_seconds > 0 and idx < len(selected):
            await asyncio.sleep(pace_seconds)

    metrics = compute_metrics(results)
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    summary = {
        "metadata": {
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "provider": provider.provider_name,
            "model": provider.model_name,
            "intents_sha256": intents_sha,
            "scenario_ids": [i["id"] for i in selected],
            "code_revision": _git_revision(),
            "environment": f"Python {platform.python_version()} / {platform.system()} {platform.release()}",
        },
        "metrics": metrics,
        "results": results,
    }

    results_dir = ROOT / "evals" / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / f"eval_results_{timestamp}.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (results_dir / "latest.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    if write_report:
        md = render_markdown_report(summary)
        (ROOT / "EVALUATION_REPORT.md").write_text(md, encoding="utf-8")

    print("\n=== SUMMARY ===")
    print(json.dumps(metrics, indent=2))
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Twiggy Genie official intent evaluations.")
    parser.add_argument("--limit", type=int, default=40, help="Number of intents to run (default: all 40).")
    parser.add_argument("--pace-seconds", type=float, default=1.0, help="Delay between intents to respect rate limits.")
    parser.add_argument("--no-report", action="store_true", help="Do not overwrite root EVALUATION_REPORT.md.")
    args = parser.parse_args()
    asyncio.run(run_all(limit=args.limit, pace_seconds=args.pace_seconds, write_report=not args.no_report))


if __name__ == "__main__":
    main()
