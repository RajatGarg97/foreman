"""Shared backend configuration for all foreman scripts.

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
    "FOREMAN_CONFIG",
    str(pathlib.Path.home() / ".config" / "foreman" / "config.json"),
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
