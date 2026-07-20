#!/usr/bin/env python3
"""foreman setup: detect backends, configure remote preferences, save config.

Usage:
    python3 setup.py                          # interactive: detect, configure
    python3 setup.py --list                   # show all detected backends
    python3 setup.py --prefer-remote PROVIDER # set preferred remote (groq/together/gemini/openai)
    python3 setup.py --remote-model PROVIDER MODEL  # override model for a remote provider
    python3 setup.py --prefer-local-model MODEL     # prefer a specific local model by name
    python3 setup.py --set-api-key PROVIDER KEY     # store API key in config (0600 file)
    python3 setup.py --unset-api-key PROVIDER       # remove stored API key
    python3 setup.py --show-config            # print current saved config (keys redacted)
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys

# ---------------------------------------------------------------------------
# Bootstrap: ensure scripts/ is importable regardless of cwd.
# ---------------------------------------------------------------------------
_SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from backend_util import (  # noqa: E402
    CONFIG_PATH,
    list_models_ollama,
    list_models_openai,
    load_config,
    save_config,
)
import backend_util as _backend_util  # noqa: E402 — live CONFIG_PATH for messages
from constants import (  # noqa: E402
    LOCAL_BACKENDS,
    REMOTE_BACKENDS,
    VALID_REMOTE_PROVIDERS,
)

INSTALL_HINTS = """
No local model server found. To run models locally (any ONE of these):

  Ollama (easiest):   https://ollama.com/download
                      then: ollama pull llama3.2

  LM Studio (GUI):    https://lmstudio.ai
                      Enable the local server on port 1234.

  llama.cpp:          brew install llama.cpp
                      then: llama-server -m your-model.gguf

  mlx_lm (Apple):     pip install mlx-lm
                      then: mlx_lm.server --model <hf-repo>

Alternatively, set a remote API key env var and foreman will use it as fallback:
  export GROQ_API_KEY=...
  export GEMINI_API_KEY=...
  export TOGETHER_API_KEY=...
  export OPENAI_API_KEY=...

Or store a key in the config file (mode 0600):
  foreman setup --set-api-key groq <key>
"""


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def cmd_list() -> int:
    print("─── Local backends ───────────────────────────────────────────")
    any_local = False
    for name, url, api_type in LOCAL_BACKENDS:
        if api_type == "ollama":
            models = list_models_ollama(url)
        else:
            models = list_models_openai(url)

        if models is None:
            print(f"  ✗  {name:<18} {url}  (not running)")
        else:
            any_local = True
            model_list = ", ".join(models) or "(no models installed)"
            print(f"  ✓  {name:<18} {url}  →  {model_list}")

    print("\n─── Remote backends (env var or config api_keys) ───────────────")
    config = load_config()
    for name, env_var, endpoint, default_model in [
        (n, e, u, m) for n, e, u, _, m in REMOTE_BACKENDS
    ]:
        api_key = os.environ.get(env_var) or config.get("api_keys", {}).get(name)
        if os.environ.get(env_var):
            status = "✓ env key    "
        elif config.get("api_keys", {}).get(name):
            status = "✓ config key "
        else:
            status = "✗ key not set"
        override = config.get("remote_models", {}).get(name)
        model_info = f"{override} (override)" if override else default_model
        print(f"  {status}  {name:<10}  [{env_var}]  →  {model_info}")

    pref = config.get("preferred_remote")
    if pref:
        print(f"\n  Preferred remote provider: {pref}")

    if not any_local:
        print(INSTALL_HINTS)

    return 0


def cmd_prefer_remote(provider: str) -> int:
    if provider not in VALID_REMOTE_PROVIDERS:
        print(f"Unknown provider: {provider!r}. Choose from: {', '.join(VALID_REMOTE_PROVIDERS)}")
        return 1
    cfg = load_config()
    cfg["preferred_remote"] = provider
    save_config(cfg)
    return 0


def cmd_remote_model(provider: str, model: str) -> int:
    if provider not in VALID_REMOTE_PROVIDERS:
        print(f"Unknown provider: {provider!r}. Choose from: {', '.join(VALID_REMOTE_PROVIDERS)}")
        return 1
    cfg = load_config()
    cfg.setdefault("remote_models", {})[provider] = model
    save_config(cfg)
    return 0


def cmd_prefer_local_model(model: str) -> int:
    cfg = load_config()
    cfg["preferred_local_model"] = model
    save_config(cfg)
    return 0


def cmd_set_api_key(provider: str, key: str) -> int:
    if provider not in VALID_REMOTE_PROVIDERS:
        print(f"Unknown provider: {provider!r}. Choose from: {', '.join(VALID_REMOTE_PROVIDERS)}")
        return 1
    if not key.strip():
        print("API key must be non-empty.")
        return 1
    cfg = load_config()
    cfg.setdefault("api_keys", {})[provider] = key.strip()
    save_config(cfg)
    print(f"API key for {provider} stored (mode 0600).")
    print("Prefer env vars when possible; config keys are a fallback.")
    return 0


def cmd_unset_api_key(provider: str) -> int:
    if provider not in VALID_REMOTE_PROVIDERS:
        print(f"Unknown provider: {provider!r}. Choose from: {', '.join(VALID_REMOTE_PROVIDERS)}")
        return 1
    cfg = load_config()
    keys = cfg.get("api_keys", {})
    if provider not in keys:
        print(f"No stored API key for {provider}.")
        return 0
    del keys[provider]
    if keys:
        cfg["api_keys"] = keys
    else:
        cfg.pop("api_keys", None)
    save_config(cfg)
    print(f"Removed API key for {provider}.")
    return 0


def cmd_show_config() -> int:
    cfg = load_config()
    if not cfg:
        print(f"No config found at {_backend_util.CONFIG_PATH}")
        return 0
    safe = dict(cfg)
    if "api_keys" in safe and isinstance(safe["api_keys"], dict):
        safe["api_keys"] = {k: "***" for k in safe["api_keys"]}
    print(json.dumps(safe, indent=2))
    return 0


def cmd_interactive() -> int:
    """Run an interactive setup flow."""
    print("foreman setup\n")

    local_found = []
    for name, url, api_type in LOCAL_BACKENDS:
        if api_type == "ollama":
            models = list_models_ollama(url)
        else:
            models = list_models_openai(url)
        if models is not None:
            local_found.append((name, url, models))

    remote_found = []
    config = load_config()
    for name, env_var, endpoint, _, default_model in REMOTE_BACKENDS:
        if os.environ.get(env_var) or config.get("api_keys", {}).get(name):
            remote_found.append((name, env_var, endpoint, default_model))

    if not local_found and not remote_found:
        print(INSTALL_HINTS)
        return 1

    if local_found:
        print("Local backends detected:")
        for name, url, models in local_found:
            print(f"  {name} ({url}): {', '.join(models) or '(no models)'}")
        print("Local backends will be used automatically (no configuration needed).\n")

    if remote_found:
        print("Remote API keys detected:")
        for name, env_var, _, default_model in remote_found:
            print(f"  {name} [{env_var}] → {default_model}")

        if len(remote_found) > 1:
            names = [r[0] for r in remote_found]
            choice = input(
                f"\nSet preferred remote provider? ({'/'.join(names)}/skip): "
            ).strip().lower()
            if choice in names:
                cfg = load_config()
                cfg["preferred_remote"] = choice
                save_config(cfg)
            elif choice not in ("skip", ""):
                print("Skipping.")

    print("\nSetup complete. Run: foreman setup --list to verify.")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="foreman setup",
        description="Configure foreman model backend preferences.",
    )
    ap.add_argument("--list", action="store_true", help="Show all available backends")
    ap.add_argument(
        "--prefer-remote", metavar="PROVIDER",
        help=f"Set preferred remote provider ({', '.join(VALID_REMOTE_PROVIDERS)})",
    )
    ap.add_argument(
        "--remote-model", nargs=2, metavar=("PROVIDER", "MODEL"),
        help="Override the model used for a specific remote provider",
    )
    ap.add_argument(
        "--prefer-local-model", metavar="MODEL",
        help="Prefer a specific local model name when multiple are installed",
    )
    ap.add_argument(
        "--set-api-key", nargs=2, metavar=("PROVIDER", "KEY"),
        help="Store an API key in the config file (mode 0600); env vars still take priority",
    )
    ap.add_argument(
        "--unset-api-key", metavar="PROVIDER",
        help="Remove a stored API key from the config file",
    )
    ap.add_argument("--show-config", action="store_true", help="Print current saved config")
    args = ap.parse_args(argv)

    if args.list:
        return cmd_list()
    if args.prefer_remote:
        return cmd_prefer_remote(args.prefer_remote)
    if args.remote_model:
        return cmd_remote_model(*args.remote_model)
    if args.prefer_local_model:
        return cmd_prefer_local_model(args.prefer_local_model)
    if args.set_api_key:
        return cmd_set_api_key(*args.set_api_key)
    if args.unset_api_key:
        return cmd_unset_api_key(args.unset_api_key)
    if args.show_config:
        return cmd_show_config()
    return cmd_interactive()


if __name__ == "__main__":
    sys.exit(main())
