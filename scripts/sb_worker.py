#!/usr/bin/env python3
"""Send a one-file implementation spec to a local or economical model and write the output.

foreman worker -- the execution engine.

Backend is auto-detected via detect_worker.py (local first, remote fallback).

Exit codes:
    0  validated output written
    1  model response contained no acceptable code block
    2  configuration, argument, backend, or network error
    3  generated code failed validation after retries
    4  streaming interrupted; partial response saved as <out>.partial
    5  --expect pattern not found after retries
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

# ---------------------------------------------------------------------------
# Bootstrap: ensure scripts/ is importable regardless of cwd.
# ---------------------------------------------------------------------------
_SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from constants import REMOTE_ENV_VAR, USAGE_LOG_PATH, MODEL_PRICING  # noqa: E402
from backend_util import load_config, read_text_utf8  # noqa: E402
import detect_worker  # noqa: E402

# Maximum automatic retries on generation/validation failure.
MAX_RETRIES = 2

# Default HTTP timeout (seconds). Override with --timeout.
DEFAULT_HTTP_TIMEOUT = 120

# Warn when total context injection exceeds this many bytes.
CONTEXT_SIZE_WARN_BYTES = 32 * 1024  # 32 KB

SYSTEM_PROMPT = (
    "You are a senior software engineer. You will receive a spec for exactly one file.\n"
    "Respond with a single fenced code block containing the COMPLETE contents of that file.\n"
    "No explanations before or after the code block. "
    "No placeholders or TODOs — write the full implementation.\n"
    "If the file's contents include a triple-backtick sequence, open and close your code "
    "block with a longer fence (four or more backticks) so the block cannot terminate early.\n"
    "Follow the spec exactly: file purpose, function signatures, and behaviour are all requirements."
)

LANGUAGE_BY_SUFFIX: dict[str, str] = {
    ".py":   "python",
    ".js":   "javascript",
    ".mjs":  "javascript",
    ".cjs":  "javascript",
    ".ts":   "typescript",
    ".sh":   "bash",
    ".bash": "bash",
}

LANGUAGE_ALIASES: dict[str, set[str]] = {
    "python":     {"python", "py"},
    "javascript": {"javascript", "js", "node"},
    "typescript": {"typescript", "ts"},
    "bash":       {"bash", "sh", "shell"},
}


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class WorkerError(Exception):
    """Non-retryable worker failure."""
    exit_code: int = 2

    def __init__(self, message: str, exit_code: int = 2):
        super().__init__(message)
        self.exit_code = exit_code


class StreamInterrupted(Exception):
    def __init__(self, partial: str):
        super().__init__("stream interrupted")
        self.partial = partial


# ---------------------------------------------------------------------------
# Config loading
# ---------------------------------------------------------------------------

def _load_config() -> dict:
    """Load saved foreman config, or return empty dict."""
    return load_config()


# ---------------------------------------------------------------------------
# Backend detection
# ---------------------------------------------------------------------------

def detect_backend() -> dict:
    """Detect the active backend via detect_worker (in-process).

    Raises WorkerError:
      - if no backend is found
      - if the backend has no model (server running but no models installed)
    """
    config = load_config()
    preferred_remote = config.get("preferred_remote")
    try:
        backend = detect_worker.detect(preferred_remote=preferred_remote)
    except Exception as exc:
        raise WorkerError(f"Backend detection failed: {exc}", exit_code=2)

    if backend is None:
        raise WorkerError(
            "No model backend found.\nRun: foreman setup --list",
            exit_code=2,
        )

    # Forward remote-use warning (same as CLI detect).
    if not backend.get("is_local"):
        print(
            f"[foreman] WARNING: Using remote backend '{backend['name']}' — "
            f"spec and context files will be sent to {backend['endpoint']}",
            file=sys.stderr,
        )

    # Guard: local server running but no models installed → raise clearly
    # instead of passing model=None to the API call.
    if backend.get("error"):
        raise WorkerError(backend["error"], exit_code=2)
    if not backend.get("model"):
        raise WorkerError(
            f"Backend '{backend.get('name')}' returned no model. "
            "Run: foreman setup --list",
            exit_code=2,
        )

    # Never leak api_key into worker result metadata.
    return {k: v for k, v in backend.items() if k != "api_key"}


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------

def _auth_header(backend: dict) -> dict[str, str]:
    """Build Authorization header for remote backends.

    Key lookup order (mirrors detect_remote):
      1. Environment variable (e.g. GROQ_API_KEY)
      2. Config file under api_keys.<provider>
    """
    if backend.get("is_local"):
        return {}

    name = backend.get("name", "")
    env_var = REMOTE_ENV_VAR.get(name)
    if not env_var:
        raise WorkerError(
            f"Unknown remote backend '{name}' — cannot determine API key env var. "
            "Supported providers: " + ", ".join(REMOTE_ENV_VAR),
            exit_code=2,
        )

    # Try env var first, then config file (same order as detect_remote).
    api_key = os.environ.get(env_var)
    if not api_key:
        config = _load_config()
        api_key = config.get("api_keys", {}).get(name)

    if not api_key:
        raise WorkerError(
            f"Remote backend '{name}' selected but {env_var} is not set "
            "and no key found in config.",
            exit_code=2,
        )
    return {"Authorization": f"Bearer {api_key}"}


def _post_json(url: str, body: dict, headers: dict, timeout: int = DEFAULT_HTTP_TIMEOUT) -> dict:
    data = json.dumps(body).encode()
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        body_text = exc.read().decode(errors="replace")[:300]
        raise WorkerError(
            f"HTTP {exc.code} from backend: {body_text}", exit_code=2
        )
    except urllib.error.URLError as exc:
        raise WorkerError(f"Cannot reach backend: {exc.reason}", exit_code=2)


def _stream_lines(url: str, body: dict, headers: dict, timeout: int = DEFAULT_HTTP_TIMEOUT):
    """Yield raw SSE lines from a streaming request."""
    data = json.dumps(body).encode()
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            for raw in resp:
                yield raw.decode(errors="replace").rstrip("\r\n")
    except urllib.error.HTTPError as exc:
        body_text = exc.read().decode(errors="replace")[:300]
        raise WorkerError(f"HTTP {exc.code}: {body_text}", exit_code=2)
    except urllib.error.URLError as exc:
        raise WorkerError(f"Cannot reach backend: {exc.reason}", exit_code=2)


# ---------------------------------------------------------------------------
# Model interaction
# ---------------------------------------------------------------------------

def _chat_url(backend: dict) -> str:
    """Build the OpenAI-compatible chat completions URL for *backend*.

    Local endpoints are bare host:port roots and need ``/v1/chat/completions``.
    Remote endpoints already include the API root (``.../v1`` or Gemini's
    ``.../openai``), so only ``/chat/completions`` is appended.
    """
    base = backend["endpoint"].rstrip("/")
    if base.endswith("/v1") or base.endswith("/openai"):
        return f"{base}/chat/completions"
    return f"{base}/v1/chat/completions"


def _build_messages(spec: str, context_snippets: list[str]) -> list[dict]:
    user_parts = [spec]
    if context_snippets:
        user_parts.append("\n\n--- Context files (read-only) ---\n")
        user_parts.extend(context_snippets)
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(user_parts)},
    ]


def _format_context_snippet(name: str, content: str) -> str:
    """Wrap a context file safely.

    Uses === delimiters instead of backtick fences so that context file
    content containing ``` can never close a fence early and corrupt the
    code-block extraction regex.
    """
    return (
        f"=== Context: {name} ===\n"
        f"{content}\n"
        f"=== End: {name} ==="
    )


def call_model(
    backend: dict,
    messages: list[dict],
    stream: bool = False,
    timeout: int = DEFAULT_HTTP_TIMEOUT,
) -> tuple[str, dict]:
    """Send messages to the backend; return (full_text, usage_dict).

    The usage dict contains ``prompt_tokens``, ``completion_tokens``, and
    ``total_tokens`` when the provider returns them.  Falls back to an empty
    dict when not available (e.g. some streaming responses).
    """
    url = _chat_url(backend)
    headers = _auth_header(backend)
    body: dict = {
        "model": backend["model"],
        "messages": messages,
        "temperature": 0.2,
        "stream": stream,
    }

    if not stream:
        resp = _post_json(url, body, headers, timeout=timeout)
        try:
            text = resp["choices"][0]["message"]["content"]
            usage = resp.get("usage") or {}
            return text, usage
        except (KeyError, IndexError) as exc:
            raise WorkerError(f"Unexpected response structure: {exc}")

    # --- Streaming: request usage in final chunk when provider supports it ---
    body["stream_options"] = {"include_usage": True}
    collected: list[str] = []
    last_chunk: dict = {}
    try:
        for line in _stream_lines(url, body, headers, timeout=timeout):
            if not line or not line.startswith("data: "):
                continue
            payload = line[len("data: "):]
            if payload.strip() == "[DONE]":
                break
            try:
                chunk = json.loads(payload)
                last_chunk = chunk
                delta = chunk["choices"][0].get("delta", {})
                text = delta.get("content", "")
                if text:
                    collected.append(text)
                    # Stream to stderr so stdout stays clean for --json-output.
                    print(text, end="", flush=True, file=sys.stderr)
            except (KeyError, json.JSONDecodeError):
                continue
    except KeyboardInterrupt:
        partial = "".join(collected)
        raise StreamInterrupted(partial)

    # Streaming tokens go to stderr so stdout stays clean for --json-output.
    print(file=sys.stderr)  # newline after streamed output
    usage = last_chunk.get("usage") or {}
    return "".join(collected), usage


# ---------------------------------------------------------------------------
# Cost estimation and usage logging
# ---------------------------------------------------------------------------

def estimate_cost(backend: dict, usage: dict) -> float:
    """Return estimated USD cost for this call based on the pricing table.

    Always returns 0.0 for local backends.  Returns 0.0 (not None) for
    unknown providers so callers never need to handle None.
    """
    if backend.get("is_local"):
        return 0.0
    provider = backend.get("name", "")
    model = backend.get("model", "")
    rates = (
        MODEL_PRICING.get((provider, model))
        or MODEL_PRICING.get((provider, None))
    )
    if rates is None:
        return 0.0  # Unknown provider — cannot estimate
    input_rate, output_rate = rates
    prompt = usage.get("prompt_tokens") or 0
    completion = usage.get("completion_tokens") or 0
    return (prompt / 1_000_000) * input_rate + (completion / 1_000_000) * output_rate


def append_usage_log(entry: dict) -> None:
    """Append *entry* as a JSON line to USAGE_LOG_PATH.  Never raises."""
    try:
        USAGE_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(USAGE_LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
    except Exception:  # noqa: BLE001
        pass  # Logging is best-effort; never break the worker.


# ---------------------------------------------------------------------------
# Code extraction
# ---------------------------------------------------------------------------

def extract_code(response: str, expected_lang: str | None) -> str | None:
    """Extract the first fenced code block. Returns None if none found."""
    # Match ``` or ```` (or longer) fences with optional language tag.
    # Closing fence may sit on the same line as the last code line (no \n).
    pattern = re.compile(
        r"(`{3,})\s*(\w+)?[ \t]*\r?\n(.*?)(?:\r?\n)?\1",
        re.DOTALL,
    )
    for match in pattern.finditer(response):
        fence_lang = (match.group(2) or "").lower().strip()
        code = match.group(3)

        if expected_lang:
            aliases = LANGUAGE_ALIASES.get(expected_lang, {expected_lang})
            if fence_lang and fence_lang not in aliases:
                # Wrong language fence — skip.
                continue

        return code

    return None


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_python(code: str) -> str | None:
    """Return error message if code fails py_compile, else None."""
    with tempfile.NamedTemporaryFile(suffix=".py", delete=False, mode="w") as f:
        f.write(code)
        tmp = f.name
    try:
        result = subprocess.run(
            [sys.executable, "-m", "py_compile", tmp],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode != 0:
            return result.stderr.strip()
        return None
    except subprocess.TimeoutExpired:
        return "py_compile timed out (possible pathological input)"
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def validate_javascript(code: str) -> str | None:
    """Return error message if node --check fails, else None (skipped if node absent)."""
    node = shutil.which("node")
    if not node:
        return None
    with tempfile.NamedTemporaryFile(suffix=".js", delete=False, mode="w") as f:
        f.write(code)
        tmp = f.name
    try:
        result = subprocess.run(
            [node, "--check", tmp],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode != 0:
            return result.stderr.strip()
        return None
    except subprocess.TimeoutExpired:
        return "node --check timed out"
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def validate_bash(code: str) -> str | None:
    """Return error message if bash -n fails, else None (skipped if bash absent)."""
    bash = shutil.which("bash")
    if not bash:
        return None
    with tempfile.NamedTemporaryFile(suffix=".sh", delete=False, mode="w") as f:
        f.write(code)
        tmp = f.name
    try:
        result = subprocess.run(
            [bash, "-n", tmp],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode != 0:
            return result.stderr.strip()
        return None
    except subprocess.TimeoutExpired:
        return "bash -n timed out"
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def validate_typescript(code: str) -> str | None:
    """Return error message if tsc --noEmit fails, else None (skipped if tsc absent)."""
    tsc = shutil.which("tsc")
    if not tsc:
        print(
            "[foreman] WARNING: tsc not found; skipping TypeScript syntax check. "
            "Install TypeScript (npm i -g typescript) or pass --no-validate.",
            file=sys.stderr,
        )
        return None
    with tempfile.NamedTemporaryFile(suffix=".ts", delete=False, mode="w") as f:
        f.write(code)
        tmp = f.name
    try:
        result = subprocess.run(
            [
                tsc,
                "--noEmit",
                "--pretty", "false",
                "--skipLibCheck",
                "--target", "ES2020",
                "--module", "commonjs",
                "--esModuleInterop",
                tmp,
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode != 0:
            return (result.stdout or result.stderr).strip() or "tsc --noEmit failed"
        return None
    except subprocess.TimeoutExpired:
        return "tsc --noEmit timed out"
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def validate_code(code: str, lang: str | None) -> str | None:
    """Run language-appropriate syntax check. Returns error string or None."""
    if lang == "python":
        return validate_python(code)
    if lang == "javascript":
        return validate_javascript(code)
    if lang == "typescript":
        return validate_typescript(code)
    if lang == "bash":
        return validate_bash(code)
    return None


def check_expect_pattern(code: str, pattern: str) -> bool:
    try:
        return bool(re.search(pattern, code))
    except re.error:
        # Treat as literal string if the pattern is not valid regex.
        return pattern in code


# ---------------------------------------------------------------------------
# File writing
# ---------------------------------------------------------------------------

def write_atomic(path: pathlib.Path, content: str, backup: bool = True) -> None:
    """Write *content* to *path* atomically; create .bak if file already exists."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and backup:
        shutil.copy2(path, path.with_suffix(path.suffix + ".bak"))

    tmp_fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".sb_tmp_")
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as f:
            f.write(content)
        # Preserve executable bit on shell scripts.
        if path.suffix in (".sh", ".bash"):
            os.chmod(tmp_name, os.stat(tmp_name).st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------
# Main workflow
# ---------------------------------------------------------------------------

def run_worker(args: argparse.Namespace) -> int:
    http_timeout: int = getattr(args, "timeout", DEFAULT_HTTP_TIMEOUT)
    json_output: bool = getattr(args, "json_output", False)
    result_data: dict = {"success": False}

    def _finish(success: bool, **extra) -> int:
        """Print --json-output summary to stdout and return the exit code."""
        result_data["success"] = success
        result_data.update(extra)
        if json_output:
            print(json.dumps(result_data))
        return 0 if success else result_data.get("exit_code", 2)

    # --- Resolve project root ---
    root = pathlib.Path(getattr(args, "root", None) or ".")

    # --- Read spec ---
    if args.task == "-":
        spec = sys.stdin.read()
    else:
        task_path = root / args.task if not pathlib.Path(args.task).is_absolute() else pathlib.Path(args.task)
        if not task_path.exists():
            print(f"[foreman] Spec file not found: {task_path}", file=sys.stderr)
            result_data["error"] = f"Spec file not found: {task_path}"
            result_data["exit_code"] = 2
            return _finish(False, exit_code=2)
        try:
            spec = read_text_utf8(task_path)
        except (UnicodeDecodeError, OSError) as exc:
            print(f"[foreman] Cannot read spec file {task_path}: {exc}", file=sys.stderr)
            result_data["error"] = f"Cannot read spec file: {task_path}"
            return _finish(False, exit_code=2)


    # --- Read context files ---
    context_snippets: list[str] = []
    total_context_bytes = 0
    for ctx_path_raw in args.context or []:
        p = pathlib.Path(ctx_path_raw)
        if not p.is_absolute():
            p = root / p
        if not p.exists():
            print(f"[foreman] Context file not found: {p}", file=sys.stderr)
            result_data["error"] = f"Context file not found: {p}"
            return _finish(False, exit_code=2)
        try:
            content = read_text_utf8(p)
        except (UnicodeDecodeError, OSError) as exc:
            print(
                f"[foreman] Cannot read context file {p}: {exc}",
                file=sys.stderr,
            )
            result_data["error"] = f"Cannot read context file: {p}"
            return _finish(False, exit_code=2)
        total_context_bytes += len(content.encode("utf-8"))
        context_snippets.append(_format_context_snippet(p.name, content))

    if total_context_bytes > CONTEXT_SIZE_WARN_BYTES:
        print(
            f"[foreman] WARNING: total context size is "
            f"{total_context_bytes // 1024}KB — smaller models may truncate or fail.",
            file=sys.stderr,
        )

    out_path = pathlib.Path(args.out)
    if not out_path.is_absolute():
        out_path = root / out_path

    # --- Determine language ---
    lang: str | None = args.lang
    if not lang:
        lang = LANGUAGE_BY_SUFFIX.get(out_path.suffix.lower())

    # --- Detect backend ---
    try:
        backend = detect_backend()
    except WorkerError as exc:
        print(f"[foreman] {exc}", file=sys.stderr)
        result_data["error"] = str(exc)
        return _finish(False, exit_code=exc.exit_code)

    result_data["worker"] = {
        "name": backend["name"],
        "model": backend["model"],
        "is_local": backend["is_local"],
    }

    print(
        f"[foreman] Using {backend['name']} / {backend['model']} "
        f"({'local' if backend['is_local'] else 'remote'})",
        file=sys.stderr,
    )

    # --- Generation loop (with retries) ---
    messages = _build_messages(spec, context_snippets)
    last_error: str = ""
    retry_log: list[str] = []
    # Accumulate token counts across all attempts (retries included).
    total_usage: dict = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}

    for attempt in range(MAX_RETRIES + 1):
        if attempt > 0 and last_error:
            # Feed previous error back into the conversation.
            messages = messages[:2]  # keep system + original user
            messages.append({
                "role": "assistant",
                "content": "(previous attempt produced invalid output)",
            })
            messages.append({
                "role": "user",
                "content": (
                    f"The previous output was rejected for the following reason:\n\n"
                    f"{last_error}\n\n"
                    "Please rewrite the complete file, fixing this issue."
                ),
            })
            retry_log.append(last_error)
            print(
                f"[foreman] Retry {attempt}/{MAX_RETRIES}: {last_error[:120]}",
                file=sys.stderr,
            )

        try:
            response, usage = call_model(backend, messages, stream=args.stream, timeout=http_timeout)
            # Accumulate token counts (provider may return None for streaming).
            for k in ("prompt_tokens", "completion_tokens", "total_tokens"):
                total_usage[k] = total_usage.get(k, 0) + (usage.get(k) or 0)
        except StreamInterrupted as exc:
            partial_path = out_path.with_suffix(out_path.suffix + ".partial")
            partial_path.write_text(exc.partial)
            print(
                f"[foreman] Stream interrupted. Partial output saved: {partial_path}",
                file=sys.stderr,
            )
            result_data["error"] = "stream interrupted"
            result_data["partial"] = str(partial_path)
            return _finish(False, exit_code=4)
        except WorkerError as exc:
            print(f"[foreman] {exc}", file=sys.stderr)
            result_data["error"] = str(exc)
            return _finish(False, exit_code=exc.exit_code)

        # Extract code block.
        code = extract_code(response, lang)
        if code is None:
            last_error = "Response contained no fenced code block."
            if attempt == MAX_RETRIES:
                print(f"[foreman] {last_error}", file=sys.stderr)
                result_data["error"] = last_error
                result_data["retries"] = retry_log
                return _finish(False, exit_code=1)
            continue

        # Check expected pattern.
        if args.expect:
            if not check_expect_pattern(code, args.expect):
                last_error = f"Expected pattern not found: {args.expect!r}"
                if attempt == MAX_RETRIES:
                    print(f"[foreman] {last_error}", file=sys.stderr)
                    result_data["error"] = last_error
                    result_data["retries"] = retry_log
                    return _finish(False, exit_code=5)
                continue

        # Validate syntax.
        if not args.no_validate:
            validation_error = validate_code(code, lang)
            if validation_error:
                last_error = f"Syntax validation failed:\n{validation_error}"
                if attempt == MAX_RETRIES:
                    print(f"[foreman] {last_error}", file=sys.stderr)
                    result_data["error"] = last_error
                    result_data["retries"] = retry_log
                    return _finish(False, exit_code=3)
                continue

        # All checks passed — write output.
        try:
            write_atomic(out_path, code, backup=not args.no_backup)
        except OSError as exc:
            print(f"[foreman] Cannot write {out_path}: {exc}", file=sys.stderr)
            result_data["error"] = str(exc)
            return _finish(False, exit_code=2)

        # --- Option A: per-call cost line on stderr ---
        prompt_tok = total_usage.get("prompt_tokens") or 0
        compl_tok  = total_usage.get("completion_tokens") or 0
        total_tok  = prompt_tok + compl_tok
        cost_usd   = estimate_cost(backend, total_usage)
        if total_tok:
            cost_str = f"${cost_usd:.5f}" if cost_usd else "$0.000"
            print(
                f"[foreman] {total_tok:,} tokens"
                f" ({prompt_tok:,} in + {compl_tok:,} out)"
                f" | est. cost: {cost_str}",
                file=sys.stderr,
            )
        else:
            print("[foreman] Token count unavailable for this backend.", file=sys.stderr)

        print(f"[foreman] Written: {out_path}", file=sys.stderr)
        if attempt > 0:
            print(f"[foreman] Succeeded on attempt {attempt + 1}", file=sys.stderr)

        result_data["file"] = str(out_path)
        result_data["attempts"] = attempt + 1
        result_data["retries"] = retry_log
        result_data["validation"] = lang or "none"
        result_data["usage"] = {
            "prompt_tokens":     prompt_tok,
            "completion_tokens": compl_tok,
            "total_tokens":      total_tok,
            "cost_usd":          round(cost_usd, 7),
        }

        # --- Option C: append to usage log ---
        import datetime
        append_usage_log({
            "ts":                datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "provider":          backend.get("name", "unknown"),
            "model":             backend.get("model", "unknown"),
            "is_local":          backend.get("is_local", False),
            "prompt_tokens":     prompt_tok,
            "completion_tokens": compl_tok,
            "cost_usd":          round(cost_usd, 7),
            "file":              str(out_path),
            "success":           True,
        })

        return _finish(True)

    # Should not be reached, but be safe.
    result_data["error"] = "exceeded max retries"
    return _finish(False, exit_code=3)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="foreman worker",
        description="Send a one-file spec to a local or economical model and write the output.",
    )
    ap.add_argument(
        "--task", required=True, metavar="FILE",
        help="Path to the implementation spec (Markdown), or - to read from stdin",
    )
    ap.add_argument(
        "--out", required=True, metavar="FILE",
        help="Output file path to write the generated code to",
    )
    ap.add_argument(
        "--context", nargs="+", metavar="FILE", default=[],
        help="Additional read-only context files to include in the prompt",
    )
    ap.add_argument(
        "--expect", metavar="PATTERN", default=None,
        help="Regex (or literal string) that must appear in the generated code",
    )
    ap.add_argument(
        "--stream", action="store_true",
        help="Display generated content as it arrives (written to stderr)",
    )
    ap.add_argument(
        "--lang", choices=list(LANGUAGE_ALIASES), default=None,
        help="Override language detection from the output file extension",
    )
    ap.add_argument(
        "--no-validate", action="store_true",
        help="Skip syntax validation",
    )
    ap.add_argument(
        "--no-backup", action="store_true",
        help="Overwrite existing output file without creating a .bak copy",
    )
    ap.add_argument(
        "--timeout", type=int, default=DEFAULT_HTTP_TIMEOUT, metavar="SECONDS",
        help=f"HTTP timeout for model API calls (default: {DEFAULT_HTTP_TIMEOUT}s)",
    )
    ap.add_argument(
        "--json-output", action="store_true",
        help="Write a JSON result summary to stdout on exit (for agent consumption)",
    )
    ap.add_argument(
        "--root", metavar="DIR", default=None,
        help="Project root directory; relative paths for --task/--out/--context resolve from here",
    )
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    return run_worker(args)


if __name__ == "__main__":
    sys.exit(main())
