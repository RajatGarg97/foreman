# Changelog

All notable changes to **journeyman** are documented here.

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

---

## [1.1.0] — 2026-07-26

### Added

#### Cost tracking
- **Per-call cost line** on stderr after every successful worker run:
  `[journeyman] 1,252 tokens (840 in + 412 out) | est. cost: $0.00007`
  Local models always show `$0.000`. Falls back to "Token count unavailable" when
  the provider does not return usage data.
- **Usage log** at `~/.local/share/journeyman/usage.jsonl` (overridable via
  `JOURNEYMAN_USAGE_LOG`); every successful run appends one JSON line with provider,
  model, token counts, estimated cost, output file, and UTC timestamp.
- **`journeyman stats`** command — reads the usage log and prints a grouped summary
  table (provider / model / run count / total tokens / estimated cost); supports
  `--since DAYS` and `--json` flags.
- **`MODEL_PRICING`** table in `constants.py` — approximate mid-2025 list prices for
  all built-in remote providers; local providers always resolve to `$0.00`.

#### Agent integration
- **Templates** for wiring journeyman into frontier agents (in `templates/`):
  - `CLAUDE.md` — Claude Code
  - `AGENTS.md` — Codex CLI
  - `cursorrules` — Cursor
  - `GEMINI.md` — Gemini CLI
  - `copilot-instructions.md` — GitHub Copilot
  - `journeyman.mdc` — Cursor MDC rules format
- `install.sh` post-install tip now lists all template filenames explicitly.

#### CLI flags
- `--json-output` — write a structured JSON summary to stdout on exit; stdout is
  otherwise silent (safe to pipe to `jq` or capture in a script).
- `--root DIR` — set project root; all relative `--task`, `--out`, and `--context`
  paths resolve from here (useful when agent CWD ≠ project root).
- `--task -` — read spec from stdin instead of a file; preferred invocation pattern
  for autonomous agents (no temp-file round-trip).
- `--timeout SECONDS` — override the default 120 s HTTP timeout for model API calls.

#### Tooling
- `journeyman version` command (`journeyman --version` also works).
- Python 3.7+ version check in `journeyman.sh` with a clear error message.
- `USAGE_LOG_PATH` added to `constants.py` (overridable via `JOURNEYMAN_USAGE_LOG`).
- Dynamic provider lists in error messages — all messages now derive from
  `VALID_REMOTE_PROVIDERS` in `constants.py`, so adding a new provider auto-updates
  every error string.

### Changed

- **Streaming** (`--stream`) now writes to **stderr**, keeping **stdout** clean for
  `--json-output`; `stream_options: {"include_usage": true}` is also sent so token
  counts are available even for streamed responses.
- **README** completely rewritten — punchy hook, architecture diagram, agent
  integration table, full CLI options, exit-code reference, and data flow & trust section.
- `install.sh` tip message now lists each template filename on its own line.

### Fixed

- **Context injection backtick corruption** — context files are now injected using
  `=== Context: name ===` / `=== End: name ===` delimiters instead of triple-backtick
  fences, so context files that contain `` ``` `` can no longer corrupt the
  code-extraction regex.
- **`OSError` on directory paths** — passing a directory as `--context` or `--task`
  (e.g. `--context src/`) previously crashed with an unhandled `IsADirectoryError`;
  now exits cleanly with code 2 and a descriptive message.

### Tests

- Test count: **66 → 119** (all passing).
- New test classes:
  - `TestStdinSpec` — `--task -` stdin invocation and content forwarding
  - `TestJsonOutput` — `--json-output` success and failure paths
  - `TestContextSizeWarning` — 32 KB context threshold warning
  - `TestRootFlag` — relative path resolution with `--root`
  - `TestCostTracking` — `estimate_cost`, `append_usage_log`, usage field in JSON output
  - `TestUtf8Reads` — binary context file exits with code 2
  - `TestFormatContextSnippet` — `===` delimiter correctness and code-extraction safety

---

## [1.0.0] — 2026-07-18

Initial release.

### Added

- `journeyman worker` — sends a one-file spec to a local or economical model, validates
  syntax (`py_compile`, `node --check`, `bash -n`, `tsc --noEmit`), and atomically
  writes the output file with a `.bak` of the previous version.
- `journeyman setup` — interactive and flag-driven configuration of local/remote backends;
  stores config in `~/.config/journeyman/config.json` (mode 0600 for keys).
- `journeyman detect` — probe and display the active backend.
- **Auto-detection** — local backends probed on startup in priority order:
  Ollama (11434) → LM Studio (1234) → llama.cpp / mlx_lm (8080); remote fallback uses
  the first provider with a key set: Groq → Together AI → Gemini → OpenAI.
- `--expect PATTERN` — regex that must appear in generated code; retried up to 2× with
  the failure fed back to the model.
- `--stream` — display generated content as it arrives.
- `--lang` — override language detection from file extension
  (`python`, `javascript`, `typescript`, `bash`).
- `--no-validate` / `--no-backup` — opt-out flags.
- `install.sh` — link and copy installation modes; `--uninstall` support; registers
  the skill under `~/.claude/skills/journeyman/` for Claude Code discovery.
- `SKILL.md` — agent-readable skill definition with full workflow and exit-code contract.
- `references/REVIEW.md` — human review protocol for code generated by the worker.
- Exit codes: `0` success, `1` no code block, `2` config/network error,
  `3` validation failed, `4` stream interrupted, `5` `--expect` pattern absent after
  retries.
- 66 unit tests covering `extract_code`, `detect_backend`, `_auth_header`,
  `write_atomic`, retry logic, and setup commands.
- `scripts/constants.py` — single source of truth for all backend definitions,
  provider env vars, and config path.
- `scripts/backend_util.py` — shared config load/save, model listing, and local model
  selection helpers.

[Unreleased]: https://github.com/RajatGarg97/journeyman/compare/v1.1.0...HEAD
[1.1.0]: https://github.com/RajatGarg97/journeyman/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/RajatGarg97/journeyman/releases/tag/v1.0.0
