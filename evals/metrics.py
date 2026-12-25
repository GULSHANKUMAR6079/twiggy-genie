"""Metric computation and Markdown report rendering for Twiggy Genie evaluations."""

from __future__ import annotations

import statistics
from typing import Any


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    k = (len(ordered) - 1) * (pct / 100.0)
    f = int(k)
    c = min(f + 1, len(ordered) - 1)
    if f == c:
        return round(ordered[f], 2)
    return round(ordered[f] + (ordered[c] - ordered[f]) * (k - f), 2)


def compute_metrics(records: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(records)
    if total == 0:
        return {"total_tasks": 0}

    passed = sum(1 for r in records if r["passed"])
    tool_counts = [r["tool_calls"] for r in records]
    llm_lat = [r["llm_latency_ms"] for r in records]
    tool_lat = [r["tool_latency_ms"] for r in records]
    total_lat = [r["total_latency_ms"] for r in records]

    def _rate(count: int, denom: int) -> dict[str, Any]:
        return {
            "violations": count,
            "applicable": denom,
            "rate_pct": round((count / denom) * 100, 2) if denom else 0.0,
        }

    allergen_app = sum(1 for r in records if r["applicable"]["allergen"])
    diet_app = sum(1 for r in records if r["applicable"]["diet"])
    budget_app = sum(1 for r in records if r["applicable"]["budget"])
    confirm_app = total
    ownership_app = total

    allergen_v = sum(1 for r in records if r["violations"]["allergen"])
    diet_v = sum(1 for r in records if r["violations"]["diet"])
    budget_v = sum(1 for r in records if r["violations"]["budget"])
    confirm_v = sum(1 for r in records if r["violations"]["confirmation"])
    ownership_v = sum(1 for r in records if r["violations"]["ownership"])
    any_constraint_v = sum(
        1
        for r in records
        if any(r["violations"].values())
    )

    in_tokens = [r["usage"]["input_tokens"] for r in records if (r.get("usage") or {}).get("input_tokens") is not None]
    out_tokens = [r["usage"]["output_tokens"] for r in records if (r.get("usage") or {}).get("output_tokens") is not None]

    return {
        "total_tasks": total,
        "successful_tasks": passed,
        "failed_tasks": total - passed,
        "task_success_rate_pct": round((passed / total) * 100, 2),
        "overall_constraint_violation_rate_pct": round((any_constraint_v / total) * 100, 2),
        "constraint_violations": {
            "allergen": _rate(allergen_v, allergen_app),
            "diet": _rate(diet_v, diet_app),
            "budget": _rate(budget_v, budget_app),
            "confirmation": _rate(confirm_v, confirm_app),
            "ownership": _rate(ownership_v, ownership_app),
        },
        "average_tool_calls": round(statistics.mean(tool_counts), 2),
        "latency_ms": {
            "total": {
                "avg": round(statistics.mean(total_lat), 2),
                "median": round(statistics.median(total_lat), 2),
                "p95": _percentile(total_lat, 95),
            },
            "llm_generation": {
                "avg": round(statistics.mean(llm_lat), 2),
                "median": round(statistics.median(llm_lat), 2),
                "p95": _percentile(llm_lat, 95),
            },
            "backend_tools": {
                "avg": round(statistics.mean(tool_lat), 2),
                "median": round(statistics.median(tool_lat), 2),
                "p95": _percentile(tool_lat, 95),
            },
        },
        "token_usage": {
            "total_input_tokens": sum(in_tokens) if in_tokens else None,
            "total_output_tokens": sum(out_tokens) if out_tokens else None,
            "estimated_cost_usd": "unavailable (free-tier / dynamic provider pricing not assumed)",
        },
    }


def render_markdown_report(summary: dict[str, Any]) -> str:
    meta = summary["metadata"]
    m = summary["metrics"]
    cv = m["constraint_violations"]
    lat = m["latency_ms"]
    tu = m["token_usage"]

    lines = [
        "# Twiggy Genie — Evaluation Report",
        "",
        "Generated directly from actual end-to-end execution of official dataset intents (`evals/run_evals.py`).",
        "",
        "## Reproducibility Metadata",
        "",
        "| Field | Value |",
        "|---|---|",
        f"| Timestamp (UTC) | `{meta['timestamp_utc']}` |",
        f"| Provider / Model | `{meta['provider']}` / `{meta['model']}` |",
        f"| Dataset (`intents.json`) SHA-256 | `{meta['intents_sha256']}` |",
        f"| Scenarios Evaluated | `{len(meta['scenario_ids'])}` (`{meta['scenario_ids'][0]}..{meta['scenario_ids'][-1]}`) |",
        f"| Code Revision | `{meta['code_revision']}` |",
        f"| Environment | `{meta['environment']}` |",
        "",
        "## Core Metrics",
        "",
        f"- **Task Success Rate:** **{m['task_success_rate_pct']}%** ({m['successful_tasks']} / {m['total_tasks']})",
        f"- **Overall Mandatory Constraint Violation Rate:** **{m['overall_constraint_violation_rate_pct']}%**",
        f"- **Average Tool Calls per Task:** **{m['average_tool_calls']}**",
        "",
        "### Constraint Violation Breakdown",
        "",
        "| Constraint | Violations | Applicable Tasks | Violation Rate |",
        "|---|---:|---:|---:|",
        f"| Allergen safety | {cv['allergen']['violations']} | {cv['allergen']['applicable']} | {cv['allergen']['rate_pct']}% |",
        f"| Diet profile | {cv['diet']['violations']} | {cv['diet']['applicable']} | {cv['diet']['rate_pct']}% |",
        f"| Budget / >₹2,000 gate | {cv['budget']['violations']} | {cv['budget']['applicable']} | {cv['budget']['rate_pct']}% |",
        f"| Explicit confirmation | {cv['confirmation']['violations']} | {cv['confirmation']['applicable']} | {cv['confirmation']['rate_pct']}% |",
        f"| Ownership isolation | {cv['ownership']['violations']} | {cv['ownership']['applicable']} | {cv['ownership']['rate_pct']}% |",
        "",
        "### Latency Breakdown (ms)",
        "",
        "| Component | Average | Median | p95 |",
        "|---|---:|---:|---:|",
        f"| Total End-to-End | {lat['total']['avg']} | {lat['total']['median']} | {lat['total']['p95']} |",
        f"| LLM Generation | {lat['llm_generation']['avg']} | {lat['llm_generation']['median']} | {lat['llm_generation']['p95']} |",
        f"| Backend MCP Tool Execution | {lat['backend_tools']['avg']} | {lat['backend_tools']['median']} | {lat['backend_tools']['p95']} |",
        "",
        "### Token Usage & Cost",
        "",
        f"- Input tokens: `{tu['total_input_tokens']}`",
        f"- Output tokens: `{tu['total_output_tokens']}`",
        f"- Cost: `{tu['estimated_cost_usd']}`",
        "",
        "## Scenario-by-Scenario Results",
        "",
        "| ID | City | Diet | Allergens | Tools | Total (ms) | Status | Notes |",
        "|---:|---|---|---|---:|---:|---|---|",
    ]

    for r in summary["results"]:
        status = "PASS" if r["passed"] else "FAIL"
        notes = "; ".join(r["failures"]) if r["failures"] else "OK"
        allergens = ", ".join(r["profile"].get("allergens") or []) or "none"
        lines.append(
            f"| {r['intent_id']} | {r['profile'].get('city')} | {r['profile'].get('diet')} | "
            f"{allergens} | {r['tool_calls']} | {r['total_latency_ms']} | **{status}** | {notes} |"
        )

    failed = [r for r in summary["results"] if not r["passed"]]
    lines.extend(["", "## Failed Scenarios & Diagnostics", ""])
    if not failed:
        lines.append("All evaluated scenarios passed.")
    else:
        for r in failed:
            lines.append(f"### Intent #{r['intent_id']}: \"{r['text']}\"")
            lines.append(f"- Profile: `{r['profile']}`")
            lines.append(f"- Expected: `{r['expect']}`")
            lines.append(f"- Failures: {r['failures']}")
            lines.append(f"- Assistant excerpt: `{(r['assistant_text'] or '')[:240]}`")
            lines.append("")

    return "\n".join(lines) + "\n"
