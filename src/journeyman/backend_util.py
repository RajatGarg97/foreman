"""Shared config and HTTP helpers for journeyman scripts.

Single source for load/save config, model listing, and local model picking.
Import from here — do not duplicate these helpers in setup/detect/worker.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import stat
import urllib.error
import urllib.request

from .constants import CONFIG_PATH  # re-exported for callers/tests

# Patterns that usually are not usable as chat/code-generation workers.
_NON_CHAT_RE = re.compile(
    r"(embed|embedding|rerank|whisper|tts|clip|text-embedding)",
    re.IGNORECASE,
)
_SIZE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[bB]\b")
_INSTRUCT_RE = re.compile(r"(instruct|chat|-it\b|:it\b)", re.IGNORECASE)


def get_json(url: str, timeout: int = 3):
    """Fetch JSON from *url*; return parsed object or None on any error."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return json.loads(resp.read())
    except (OSError, json.JSONDecodeError, ValueError):
        return None


def list_models_openai(base_url: str) -> list[str] | None:
    """Return model IDs from an OpenAI-compatible /v1/models endpoint, or None."""
    data = get_json(base_url.rstrip("/") + "/v1/models")
    if data is None:
        return None
    return [m["id"] for m in data.get("data", [])]


def list_models_ollama(base_url: str) -> list[str] | None:
    """Return model names from Ollama's /api/tags endpoint, or None."""
    data = get_json(base_url.rstrip("/") + "/api/tags")
    if data is None:
        return None
    return [m["name"] for m in data.get("models", [])]


def load_config() -> dict:
    """Load saved journeyman config, or return empty dict."""
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    return {}


def save_config(cfg: dict) -> None:
    """Write config as UTF-8 JSON with owner-only permissions (0600)."""
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(cfg, indent=2) + "\n"
    # Write via temp + replace so we can set mode before the file is readable.
    tmp = CONFIG_PATH.with_suffix(CONFIG_PATH.suffix + ".tmp")
    fd = os.open(
        str(tmp),
        os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
        stat.S_IRUSR | stat.S_IWUSR,  # 0600
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
        os.replace(str(tmp), str(CONFIG_PATH))
        os.chmod(CONFIG_PATH, stat.S_IRUSR | stat.S_IWUSR)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    print(f"Config saved → {CONFIG_PATH}")


def is_non_chat_model(name: str) -> bool:
    """Return True if *name* looks like an embedding/ASR/TTS/etc. model."""
    return bool(_NON_CHAT_RE.search(name))


def _model_sort_key(name: str) -> tuple:
    """Prefer instruct/chat tags, then smaller parameter counts (more economical)."""
    instruct_penalty = 0 if _INSTRUCT_RE.search(name) else 1
    match = _SIZE_RE.search(name)
    size = float(match.group(1)) if match else 50.0  # unknown mid-tier
    return (instruct_penalty, size, name.lower())


def pick_local_model(models: list[str], preferred: str | None = None) -> str:
    """Choose a local chat/code model from *models*.

    Order of preference:
      1. Explicit *preferred* if it is installed
      2. Chat-like models (exclude embeddings / ASR / TTS / CLIP)
      3. Instruct/chat-tagged names, then smaller sizes
      4. Fall back to the full list if every model was filtered out
    """
    if not models:
        raise ValueError("pick_local_model requires a non-empty models list")
    if preferred and preferred in models:
        return preferred
    chat = [m for m in models if not is_non_chat_model(m)]
    pool = chat or list(models)
    return min(pool, key=_model_sort_key)


def read_text_utf8(path: pathlib.Path) -> str:
    """Read a text file as UTF-8; raise UnicodeDecodeError on binary/invalid data."""
    return path.read_text(encoding="utf-8")
