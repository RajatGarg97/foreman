#!/usr/bin/env bash
# foreman — bash wrapper
# Resolves its own location (handles direct calls and symlinks) then
# dispatches to the appropriate Python script in scripts/.
set -euo pipefail

# ---------------------------------------------------------------------------
# Resolve the real script directory (follow symlinks, POSIX-compatible)
# ---------------------------------------------------------------------------
_self="$0"
while [ -h "$_self" ]; do
    _dir="$(cd -P "$(dirname "$_self")" && pwd)"
    _self="$(readlink "$_self")"
    # Relative symlink: resolve against the symlink's directory.
    [[ "$_self" == /* ]] || _self="$_dir/$_self"
done
SKILL_DIR="$(cd -P "$(dirname "$_self")" && pwd)"
SCRIPTS_DIR="$SKILL_DIR/scripts"

# ---------------------------------------------------------------------------
# Require Python 3.7+
# ---------------------------------------------------------------------------
PYTHON="${PYTHON:-python3}"
if ! command -v "$PYTHON" >/dev/null 2>&1; then
    echo "[foreman] python3 not found. Install Python 3.7+ and retry." >&2
    exit 2
fi

# Verify version >= 3.7
_py_ver=$("$PYTHON" -c "import sys; print('%d%02d' % sys.version_info[:2])" 2>/dev/null || echo "000")
if [ "$_py_ver" -lt 307 ] 2>/dev/null; then
    echo "[foreman] Python 3.7+ required (found: $("$PYTHON" --version 2>&1)). Upgrade and retry." >&2
    exit 2
fi

# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------
COMMAND="${1:-help}"
shift || true

FOREMAN_VERSION="1.1.0"

case "$COMMAND" in
    worker)
        exec "$PYTHON" "$SCRIPTS_DIR/sb_worker.py" "$@"
        ;;
    setup)
        exec "$PYTHON" "$SCRIPTS_DIR/setup.py" "$@"
        ;;
    detect)
        exec "$PYTHON" "$SCRIPTS_DIR/detect_worker.py" "$@"
        ;;
    version|--version)
        echo "foreman $FOREMAN_VERSION"
        exit 0
        ;;
    stats)
        exec "$PYTHON" "$SCRIPTS_DIR/stats.py" "$@"
        ;;
    help|--help|-h)
        cat <<EOF
foreman — route implementation tasks to a local or economical model

Usage:
  foreman worker  --task SPEC --out FILE [options]   Run the worker
  foreman setup   [options]                          Configure backends
  foreman detect  [--list]                           Show detected backend
  foreman stats   [options]                          Show usage statistics

Worker options:
  --task FILE         Implementation spec (Markdown)
  --out  FILE         Output file to write
  --context FILE...   Additional read-only context files
  --expect PATTERN    Regex that must appear in output (exit 5 if absent after retries)
  --stream            Display output as it is generated
  --lang LANG         Override language detection (python/javascript/typescript/bash)
  --no-validate       Skip syntax validation
  --no-backup         Overwrite existing file without creating .bak
  --timeout SECONDS   HTTP timeout for model API calls (default: 120)
  --json-output       Write JSON result summary to stdout (for agent use)
  --root DIR          Project root; relative paths resolve from here

Setup options:
  --list                       Show all detected local/remote backends
  --prefer-remote PROVIDER     Set preferred remote (groq/together/gemini/openai)
  --remote-model PROVIDER MDL  Override model for a remote provider
  --prefer-local-model MODEL   Prefer a specific installed local model
  --set-api-key PROVIDER KEY   Store API key in config (file mode 0600)
  --unset-api-key PROVIDER     Remove a stored API key
  --show-config                Print current saved config (keys redacted)

Stats options:
  --since DAYS                 Limit report to the last N days
  --json                       Output raw JSON array of log entries

Exit codes (worker):
  0  Success — validated output written
  1  No code block in model response
  2  Configuration, argument, backend, or network error
  3  Syntax validation failed after retries
  4  Stream interrupted — partial saved as <out>.partial
  5  --expect pattern not found after retries
EOF
        ;;
    *)
        echo "[foreman] Unknown command: $COMMAND. Run: foreman help" >&2
        exit 2
        ;;
esac
