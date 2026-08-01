#!/usr/bin/env bash
# install.sh — install journeyman to ~/.local/bin
#
# Modes:
#   link (default): symlink journeyman.sh to ~/.local/bin/journeyman
#   copy:           copy the entire skill directory to ~/.local/share/journeyman
#                   and link the wrapper from there
#
# Usage:
#   ./install.sh           # link mode
#   ./install.sh --copy    # copy mode
#   ./install.sh --uninstall

set -euo pipefail

SKILL_DIR="$(cd -P "$(dirname "$0")" && pwd)"
BIN_DIR="${HOME}/.local/bin"
SHARE_DIR="${HOME}/.local/share/journeyman"
BIN_LINK="$BIN_DIR/journeyman"

# Claude Code skill discovery directory (user-level)
CLAUDE_SKILL_DIR="${HOME}/.claude/skills/journeyman"

mode="link"
if [[ "${1:-}" == "--copy" ]]; then
    mode="copy"
elif [[ "${1:-}" == "--uninstall" ]]; then
    mode="uninstall"
fi

mkdir -p "$BIN_DIR"

# ---------------------------------------------------------------------------
# Uninstall
# ---------------------------------------------------------------------------
if [[ "$mode" == "uninstall" ]]; then
    echo "Uninstalling journeyman-cli..."
    python3 -m pip uninstall -y journeyman-cli || true
    if [ -e "$BIN_LINK" ] || [ -L "$BIN_LINK" ]; then
        rm -f "$BIN_LINK"
        echo "Removed $BIN_LINK"
    fi
    if [ -d "$SHARE_DIR" ]; then
        rm -rf "$SHARE_DIR"
        echo "Removed $SHARE_DIR"
    fi
    # Remove Claude Code skill entry
    if [ -e "$CLAUDE_SKILL_DIR" ] || [ -L "$CLAUDE_SKILL_DIR" ]; then
        rm -rf "$CLAUDE_SKILL_DIR"
        echo "Removed Claude Code skill: $CLAUDE_SKILL_DIR"
    fi
    echo "journeyman uninstalled."
    exit 0
fi

# ---------------------------------------------------------------------------
# Python environment check
# ---------------------------------------------------------------------------
PYTHON="${PYTHON:-python3}"
if ! command -v "$PYTHON" >/dev/null 2>&1; then
    echo "[journeyman] python3 not found. Install Python 3.7+ and retry." >&2
    exit 2
fi

# ---------------------------------------------------------------------------
# Link mode (default): install in editable mode via pip
# ---------------------------------------------------------------------------
if [[ "$mode" == "link" ]]; then
    echo "Installing journeyman-cli in editable mode..."
    "$PYTHON" -m pip install --user -e "$SKILL_DIR"
fi

# ---------------------------------------------------------------------------
# Copy mode: copy entire skill directory to ~/.local/share/journeyman, then install
# ---------------------------------------------------------------------------
if [[ "$mode" == "copy" ]]; then
    if [ -d "$SHARE_DIR" ]; then
        rm -rf "$SHARE_DIR"
    fi
    mkdir -p "$SHARE_DIR"
    cp -r "$SKILL_DIR/src" "$SHARE_DIR/src"
    cp "$SKILL_DIR/pyproject.toml" "$SHARE_DIR/"
    cp "$SKILL_DIR/README.md" "$SHARE_DIR/"
    cp "$SKILL_DIR/SKILL.md" "$SHARE_DIR/"
    cp -r "$SKILL_DIR/references" "$SHARE_DIR/references"

    echo "Installing journeyman-cli..."
    "$PYTHON" -m pip install --user "$SHARE_DIR"
    echo "Installed to $SHARE_DIR"
fi

# ---------------------------------------------------------------------------
# Claude Code skill discovery (always, both modes)
# ---------------------------------------------------------------------------
_install_claude_skill() {
    local source_dir="$1"
    mkdir -p "$CLAUDE_SKILL_DIR"
    # Symlink SKILL.md and references/ so Claude Code can discover the skill.
    ln -sf "$source_dir/SKILL.md"   "$CLAUDE_SKILL_DIR/SKILL.md"
    ln -sf "$source_dir/references" "$CLAUDE_SKILL_DIR/references"
    ln -sf "$source_dir/src/journeyman" "$CLAUDE_SKILL_DIR/scripts"
    echo "Claude Code skill registered: $CLAUDE_SKILL_DIR"
}

if [[ "$mode" == "link" ]]; then
    _install_claude_skill "$SKILL_DIR"
elif [[ "$mode" == "copy" ]]; then
    _install_claude_skill "$SHARE_DIR"
fi

# ---------------------------------------------------------------------------
# PATH reminder
# ---------------------------------------------------------------------------
if ! echo "$PATH" | tr ':' '\n' | grep -qx "$BIN_DIR"; then
    echo ""
    echo "NOTE: $BIN_DIR is not on your PATH."
    echo "Add this to your shell profile (~/.zshrc, ~/.bashrc, etc.):"
    echo '  export PATH="$HOME/.local/bin:$PATH"'
    echo "Then restart your shell or run: source ~/.zshrc"
fi

# ---------------------------------------------------------------------------
# Suggest adding .gitignore entry for tasks/
# ---------------------------------------------------------------------------
echo ""
echo "TIP: Add this to your project's .gitignore to keep spec files out of git:"
echo "  tasks/*.md"
echo ""
echo "TIP: Paste a snippet from templates/ into your agent config:"
echo "     - CLAUDE.md"
echo "     - AGENTS.md (for Codex CLI)"
echo "     - cursorrules"
echo "     - copilot-instructions.md"
echo "     - GEMINI.md"
echo ""
echo "journeyman installed. Run: journeyman setup --list"
