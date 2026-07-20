#!/usr/bin/env python3
"""Detect the preferred local-first model backend for foreman worker tasks.

Priority:
  1. Local servers (no data leaves the machine):
       Ollama         → http://localhost:11434
       LM Studio      → http://localhost:1234
       llama.cpp / mlx_lm → http://localhost:8080

  2. Low-cost remote APIs (checked only if no local server is found; requires env var):
       GROQ_API_KEY      → api.groq.com           llama-3.1-8b-instant
       TOGETHER_API_KEY  → api.together.xyz        meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo
       GEMINI_API_KEY    → generativelanguage...   gemini-2.0-flash
       OPENAI_API_KEY    → api.openai.com          gpt-4o-mini

Usage (standalone):
    python3 detect_worker.py           # print JSON, exit 0 if found / 1 if not
    python3 detect_worker.py --list    # human-readable list of all backends
    python3 detect_worker.py --require-local  # fail with exit 1 if only remote found

Output JSON (exit 0):
    {
      "name":      "ollama",
      "endpoint":  "http://localhost:11434",
      "model":     "llama3:8b",
      "api_type":  "openai",
      "is_local":  true
    }

    When a local server is running but has no models installed, the JSON
    will include "model": null and "error": "<message>". Callers must check
    for this before attempting an API call.

Exit codes:
    0  backend found; JSON written to stdout
    1  no backend found (or --require-local and only remote available);
       also when a local server is up but has no models installed
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys

# ---------------------------------------------------------------------------
# Bootstrap: ensure scripts/ is importable as a package regardless of cwd.
# ---------------------------------------------------------------------------
_SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from backend_util import (  # noqa: E402
    list_models_ollama,
    list_models_openai,
    load_config,
    pick_local_model,
)
from constants import (  # noqa: E402
    LOCAL_BACKENDS,
    REMOTE_BACKENDS,
)


# ---------------------------------------------------------------------------
# Detection
# ---------------------------------------------------------------------------

def detect_local() -> dict | None:
    """Return the first live local backend that has at least one model, or None.

    If a server is running but has no models installed, returns a result dict
    with ``"model": None`` and ``"error": "<message>"`` instead of falling
    through to remote. Callers must check for the error key before use.
    """
    for name, url, api_type in LOCAL_BACKENDS:
        if api_type == "ollama":
            models = list_models_ollama(url)
        else:
            models = list_models_openai(url)

        if models is None:
            continue  # server not running

        if not models:
            # Server is running but no models installed.
            # Return an error result rather than silently falling through to
            # remote — the user almost certainly does not want their data sent
            # to a remote API just because they forgot to pull a model.
            return {
                "name": name,
                "endpoint": url,
                "model": None,
                "api_type": "openai",
                "is_local": True,
                "available_models": [],
                "error": (
                    f"No models installed on {name}. "
                    f"Install one (e.g. ollama pull llama3.2) and retry."
                ),
            }

        config = load_config()
        preferred = config.get("preferred_local_model")
        model = pick_local_model(models, preferred=preferred)

        return {
            "name": name,
            "endpoint": url,
            "model": model,
            "api_type": "openai",  # normalised: all local use /v1/chat/completions
            "is_local": True,
            "available_models": models,
        }

    return None


def detect_remote(preferred_provider: str | None = None) -> dict | None:
    """Return the first available remote backend, or None.

    If *preferred_provider* is given (e.g. "groq"), it is tried first
    regardless of the default list order.
    """
    config = load_config()
    remote_model_overrides: dict = config.get("remote_models", {})

    ordered = list(REMOTE_BACKENDS)
    if preferred_provider:
        ordered.sort(key=lambda b: 0 if b[0] == preferred_provider else 1)

    for name, env_var, endpoint, api_type, default_model in ordered:
        api_key = os.environ.get(env_var) or config.get("api_keys", {}).get(name)
        if not api_key:
            continue

        model = remote_model_overrides.get(name, default_model)
        return {
            "name": name,
            "endpoint": endpoint,
            "model": model,
            "api_type": api_type,
            "api_key": api_key,
            "is_local": False,
        }

    return None


def detect(require_local: bool = False, preferred_remote: str | None = None) -> dict | None:
    """Full detection: local first, remote fallback."""
    local = detect_local()
    if local:
        return local
    if require_local:
        return None
    return detect_remote(preferred_provider=preferred_remote)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _cmd_list() -> int:
    print("Local backends:")
    for name, url, api_type in LOCAL_BACKENDS:
        if api_type == "ollama":
            models = list_models_ollama(url)
        else:
            models = list_models_openai(url)

        if models is None:
            print(f"  ✗  {name:<16} {url}  (not running)")
        else:
            model_str = ", ".join(models) if models else "(no models installed)"
            print(f"  ✓  {name:<16} {url}  →  {model_str}")

    print("\nRemote backends:")
    config = load_config()
    for name, env_var, endpoint, _, default_model in REMOTE_BACKENDS:
        api_key = os.environ.get(env_var) or config.get("api_keys", {}).get(name)
        status = "✓ configured" if api_key else "✗ not set    "
        override = config.get("remote_models", {}).get(name)
        model_info = f"{override} (override)" if override else default_model
        print(f"  {status}  {name:<10} [{env_var}]  →  {model_info}")

    pref = config.get("preferred_remote")
    if pref:
        print(f"\nPreferred remote: {pref}")
    return 0


def _cmd_detect(require_local: bool) -> int:
    config = load_config()
    preferred_remote = config.get("preferred_remote")

    result = detect(require_local=require_local, preferred_remote=preferred_remote)
    if result is None:
        if require_local:
            print(
                "No local model server found (--require-local set). "
                "Run: foreman setup --list",
                file=sys.stderr,
            )
        else:
            print(
                "No model backend found. Run: foreman setup --list",
                file=sys.stderr,
            )
        return 1

    # Warn about remote use before printing JSON so callers can capture JSON cleanly.
    if not result["is_local"]:
        print(
            f"[foreman] WARNING: Using remote backend '{result['name']}' — "
            f"spec and context files will be sent to {result['endpoint']}",
            file=sys.stderr,
        )

    # Omit api_key from stdout output (security).
    safe = {k: v for k, v in result.items() if k != "api_key"}
    print(json.dumps(safe))

    # Server running but no usable model is not a successful detection.
    if result.get("error") or not result.get("model"):
        err = result.get("error") or f"Backend '{result.get('name')}' returned no model."
        print(err, file=sys.stderr)
        return 1

    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Detect preferred local-first model backend for foreman.",
    )
    ap.add_argument("--list", action="store_true", help="Show all backends (human-readable)")
    ap.add_argument(
        "--require-local",
        action="store_true",
        help="Exit 1 if only a remote backend is available",
    )
    args = ap.parse_args(argv)

    if args.list:
        return _cmd_list()
    return _cmd_detect(require_local=args.require_local)


if __name__ == "__main__":
    sys.exit(main())
