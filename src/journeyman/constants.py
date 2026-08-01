"""Shared backend configuration for all journeyman scripts.

This is the single source of truth for provider/backend data.
Import from here — do not duplicate these lists.
"""
from __future__ import annotations

import os
import pathlib

# ---------------------------------------------------------------------------
# Config path
# ---------------------------------------------------------------------------

CONFIG_PATH = pathlib.Path(os.environ.get(
    "JOURNEYMAN_CONFIG",
    str(pathlib.Path.home() / ".config" / "journeyman" / "config.json"),
))

# Append-only usage log for `journeyman stats`.  Override with JOURNEYMAN_USAGE_LOG.
USAGE_LOG_PATH = pathlib.Path(os.environ.get(
    "JOURNEYMAN_USAGE_LOG",
    str(pathlib.Path.home() / ".local" / "share" / "journeyman" / "usage.jsonl"),
))

# ---------------------------------------------------------------------------
# Backend definitions
# ---------------------------------------------------------------------------

# (friendly_name, base_url, list_api_type)
# list_api_type controls which endpoint to probe for model enumeration.
# All local backends use OpenAI-compat /v1/chat/completions for inference.
LOCAL_BACKENDS: list[tuple[str, str, str]] = [
    ("ollama",        "http://localhost:11434", "ollama"),
    ("lmstudio",      "http://localhost:1234",  "openai"),
    ("llama.cpp/mlx", "http://localhost:8080",  "openai"),
]

# (friendly_name, env_var, base_url, api_type, default_model)
REMOTE_BACKENDS: list[tuple[str, str, str, str, str]] = [
    (
        "groq",
        "GROQ_API_KEY",
        "https://api.groq.com/openai/v1",
        "openai",
        "llama-3.1-8b-instant",
    ),
    (
        "together",
        "TOGETHER_API_KEY",
        "https://api.together.xyz/v1",
        "openai",
        "meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo",
    ),
    (
        "gemini",
        "GEMINI_API_KEY",
        "https://generativelanguage.googleapis.com/v1beta/openai",
        "openai",
        "gemini-2.0-flash",
    ),
    (
        "openai",
        "OPENAI_API_KEY",
        "https://api.openai.com/v1",
        "openai",
        "gpt-4o-mini",
    ),
]

# Convenience lookup: provider name → env var name (used by sb_worker auth).
REMOTE_ENV_VAR: dict[str, str] = {
    name: env_var for name, env_var, *_ in REMOTE_BACKENDS
}

# All valid remote provider names (used for validation in setup).
VALID_REMOTE_PROVIDERS: list[str] = [name for name, *_ in REMOTE_BACKENDS]

# ---------------------------------------------------------------------------
# Pricing table  (approximate mid-2025 list prices, USD per 1 M tokens)
# ---------------------------------------------------------------------------
# Key: (provider_name, model_name)  →  (input_usd_per_1M, output_usd_per_1M)
# Use (provider, None) as the fallback for any model from that provider.
# Local providers always return (0.0, 0.0).
MODEL_PRICING: dict[tuple[str, str | None], tuple[float, float]] = {
    # Remote — default models
    ("groq",          "llama-3.1-8b-instant"):                          (0.05,  0.08),
    ("together",      "meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo"):  (0.18,  0.18),
    ("gemini",        "gemini-2.0-flash"):                             (0.10,  0.40),
    ("openai",        "gpt-4o-mini"):                                  (0.15,  0.60),
    # Local — always zero
    ("ollama",        None):                                           (0.0,   0.0),
    ("lmstudio",      None):                                           (0.0,   0.0),
    ("llama.cpp/mlx", None):                                           (0.0,   0.0),
}
