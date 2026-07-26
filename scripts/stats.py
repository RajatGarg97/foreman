#!/usr/bin/env python3
"""foreman stats — show cumulative usage from the local usage log.

Usage:
    python3 stats.py                # full history table
    python3 stats.py --since 7     # last 7 days
    python3 stats.py --json        # raw JSON output
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
from datetime import datetime, timezone, timedelta

# ---------------------------------------------------------------------------
# Bootstrap: ensure scripts/ is importable regardless of cwd.
# ---------------------------------------------------------------------------
_SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from constants import USAGE_LOG_PATH  # noqa: E402


# ---------------------------------------------------------------------------
# Log loading
# ---------------------------------------------------------------------------

def load_entries(since_days: int | None = None) -> list[dict]:
    """Read USAGE_LOG_PATH and return all valid entries, optionally filtered."""
    if not USAGE_LOG_PATH.exists():
        return []

    cutoff: datetime | None = None
    if since_days is not None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=since_days)

    entries: list[dict] = []
    with open(USAGE_LOG_PATH, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if cutoff:
                ts_str = entry.get("ts", "")
                try:
                    entry_time = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                    if entry_time < cutoff:
                        continue
                except (ValueError, AttributeError):
                    pass  # Unparseable timestamp: include the entry.
            entries.append(entry)
    return entries


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def _fmt_cost(usd: float) -> str:
    if usd == 0.0:
        return "$0.000"
    if usd < 0.001:
        return f"${usd:.5f}"
    return f"${usd:.4f}"


def _fmt_tokens(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(n)


# ---------------------------------------------------------------------------
# Table rendering
# ---------------------------------------------------------------------------

def print_stats_table(entries: list[dict]) -> None:
    if not entries:
        print("No usage data found.")
        print(f"Log: {USAGE_LOG_PATH}")
        return

    # Group by (provider, model).
    groups: dict[tuple[str, str], dict] = {}
    total_cost = 0.0
    total_runs = 0
    total_tok = 0

    for e in entries:
        key = (e.get("provider", "unknown"), e.get("model", "unknown"))
        if key not in groups:
            groups[key] = {"runs": 0, "tokens": 0, "cost": 0.0}
        tok = (e.get("prompt_tokens") or 0) + (e.get("completion_tokens") or 0)
        groups[key]["runs"] += 1
        groups[key]["tokens"] += tok
        groups[key]["cost"] += e.get("cost_usd") or 0.0
        total_cost += e.get("cost_usd") or 0.0
        total_runs += 1
        total_tok += tok

    # Column widths.
    W = (6, 16, 40, 10, 10)
    sep = "─" * (sum(W) + len(W) * 3 + 1)

    def _row(runs, provider, model, tokens, cost):
        return (
            f" {str(runs):<{W[0]}}"
            f"  {provider:<{W[1]}}"
            f"  {model:<{W[2]}}"
            f"  {tokens:>{W[3]}}"
            f"  {cost:>{W[4]}}"
        )

    print("\nforeman usage stats")
    print(sep)
    print(_row("Runs", "Provider", "Model", "Tokens", "Cost"))
    print(sep)
    for (provider, model), g in sorted(groups.items()):
        print(_row(g["runs"], provider, model, _fmt_tokens(g["tokens"]), _fmt_cost(g["cost"])))
    print(sep)
    print(_row(total_runs, "Total", "", _fmt_tokens(total_tok), _fmt_cost(total_cost)))
    print(sep)
    print(f"\nLog: {USAGE_LOG_PATH} ({len(entries)} entries)")
    print("* Costs are estimates only. Check your provider dashboard for actual billing.")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="foreman stats",
        description=(
            "Show foreman worker usage statistics from the local log.\n"
            f"Log path: {USAGE_LOG_PATH}  (override via FOREMAN_USAGE_LOG env var)"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument(
        "--since", type=int, metavar="DAYS",
        help="Limit report to the last N days",
    )
    ap.add_argument(
        "--json", action="store_true",
        help="Output raw JSON array of log entries",
    )
    args = ap.parse_args(argv)

    entries = load_entries(since_days=args.since)

    if args.json:
        print(json.dumps(entries, indent=2))
        return 0

    print_stats_table(entries)
    return 0


if __name__ == "__main__":
    sys.exit(main())
