---
name: journeyman
description: >
  Offload implementation-heavy tasks (writing code, applying changes, debugging,
  refactoring) to a local or economical model while the primary agent generates a tight
  spec and reviews the output. Use when the work is execution-focused: writing a
  function, applying a patch, implementing a known spec, fixing a specific bug.
  Do NOT use for architecture decisions, exploratory reasoning, or system design —
  those stay with the frontier model.
---

# journeyman

The primary agent (you) owns requirements, spec generation, and review.
A local or economical worker model writes the actual source code.

---

## When to activate

**Activate journeyman when the task is:**
- Writing or rewriting a source file from a clear spec
- Implementing a function, class, or module with known signatures
- Applying a well-understood change to existing code
- Debugging a specific, well-scoped issue with a clear fix direction
- Refactoring with a defined before/after

**Do NOT activate for:**
- Architecture or design decisions
- Exploring trade-offs between approaches
- Tasks where the correct output is uncertain or exploratory
- Writing tests that require deep understanding of system behaviour
- Anything where you would normally think out loud before writing

---

## Step 1 — ENHANCE: Write the implementation spec

Before invoking the worker, write a self-contained spec and save it under `tasks/`.
The worker model has **no project context beyond what you explicitly include**.
Write as if handing the task to a capable contractor who has never seen your codebase.

**A complete spec includes:**

| Field | What to write |
|---|---|
| **Task** | One sentence: what the file does |
| **Output file** | Exact path relative to project root |
| **Language & Runtime** | Language version; stdlib only or allowed libs |
| **Signatures / Interface** | Every function/class signature the file must expose |
| **Behavior** | Numbered requirements and edge cases |
| **Allowed Dependencies** | Explicit list — nothing else may be imported |
| **Expected Pattern** | A string or symbol that must appear in output |
| **Context** | Paste in snippets from files the worker needs to understand |

**Spec template:**

````markdown
# Task: <one-line description>

## Output file
`path/to/output.py`

## Language & Runtime
Python 3.11+, stdlib only

## Signatures / Interface
```python
def parse_args(argv: list[str]) -> argparse.Namespace: ...
def run(args: argparse.Namespace) -> int: ...
```

## Behavior
1. `parse_args` must accept `--task`, `--out`, and optional `--context` (multiple).
2. `run` returns 0 on success, 2 on argument error.
3. If `--out` already exists, create `<out>.bak` before overwriting.
4. Edge case: empty `--context` list is valid; treat as no context.

## Allowed Dependencies
- argparse (stdlib)
- pathlib (stdlib)

## Expected Pattern
`def parse_args`

## Context
<!-- paste relevant snippets here -->
````

> **If the task is ambiguous** — if you could not write a complete spec without
> guessing at intent — **clarify with the user first**. Do not invoke the worker
> on an uncertain spec. Worker tokens spent on a misunderstood task are wasted.


## Step 2 — INVOKE: Run the worker

```bash
# Option A — spec file:
journeyman worker \
  --task tasks/<spec-file>.md \
  --out <output-file> \
  [--context <file1> <file2> ...] \
  [--expect '<pattern>'] \
  [--stream] \
  [--lang python|javascript|typescript|bash] \
  [--no-validate] \
  [--no-backup] \
  [--timeout SECONDS] \
  [--root PROJECT_ROOT] \
  [--json-output]

# Option B — pipe spec directly (no temp file, preferred for agent use):
journeyman worker --task - --out <output-file> --expect '<symbol>' <<'SPEC'
# Task: ...
## Output file
path/to/output.py
## Language & Runtime
...
SPEC
```

**Options:**
- `--task -`: read spec from stdin; avoids creating a temp file (preferred for autonomous agent invocation)
- `--root DIR`: set project root; all relative paths resolve from here
- `--json-output`: write a structured JSON summary to stdout on exit — use this when capturing the result programmatically
- `--context`: read-only source files injected after the spec (do not pass files not in the spec)
- `--expect`: regex that must match somewhere in the output; worker exits 1 if absent
- `--stream`: display generated content as it arrives (written to stderr)
- `--lang`: override language detection from `--out` file extension
- `--no-validate`: skip syntax validation (Python: `py_compile`; JS: `node --check`; TS: `tsc --noEmit`; Bash: `bash -n`)
- `--no-backup`: overwrite existing output file without creating `.bak`
- `--timeout`: HTTP timeout for model API calls (default: 120s)

**JSON output shape (--json-output):**

```json
{
  "success": true,
  "file": "src/parser.py",
  "worker": {"name": "ollama", "model": "llama3:8b", "is_local": true},
  "attempts": 1,
  "retries": [],
  "validation": "python"
}
```

The worker auto-detects the preferred available backend (local first, remote fallback)
and prints a one-line notice to stderr: `[journeyman] Using ollama / llama3:8b (local)`.

If no backend is found, the worker exits 2 with setup instructions.
**Do not consume a code retry for exit code 2** — it is a configuration error, not a model failure.

---

## Step 3 — REVIEW: Check the output

After the worker exits 0, follow the full review protocol in
[`references/REVIEW.md`](references/REVIEW.md). It defines 7 ordered steps with
explicit pass/fail criteria and failure actions for each.

**Summary of steps:**
1. Spec alignment — every requirement maps to code
2. Signature contract — declared signatures match exactly
3. Completeness — no TODOs, `pass` bodies, or placeholders
4. Dependency hygiene — only allowed imports; no `eval`/`exec`
5. Security basics — no hardcoded secrets, no shell injection
6. Edge cases — listed edge cases have visible handling paths
7. Verdict — PASS or FAIL with structured disclosure

**If the worker exits non-zero before review begins:**

| Exit code | Action |
|---|---|
| 1 (no code block) | Tighten the spec; add explicit output format instruction; re-invoke |
| 2 (config/network error) | Do NOT retry — fix configuration first |
| 3 (validation failed after retries) | Fix the file directly; disclose |
| 4 (stream interrupted) | Re-invoke; partial is saved as `<out>.partial` |
| 5 (expected pattern missing) | Tighten `--expect` or the signatures section; re-invoke |

---

## Retry policy

The worker retries generation and validation failures **up to twice automatically**,
feeding the exact previous error into the revised prompt.

After three failed attempts the worker exits non-zero. Fix the output directly.
Disclose any direct fixes in your final summary.

---

## Disclosure rule

Always include in your final response:
- Which model was used as the worker (shown in stderr notice)
- Whether retries occurred and why
- Whether the primary agent made any direct edits to the output

---

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Validated output written |
| 1 | No acceptable code block in response |
| 2 | Configuration, argument, backend, or network error |
| 3 | Generated code failed validation after retries |
| 4 | Stream interrupted; partial saved as `<out>.partial` |
| 5 | `--expect` pattern not found after retries |

---

## Data flow & trust

- **Local backends** (Ollama, LM Studio, llama.cpp, mlx_lm): no data leaves your machine
- **Remote backends**: the spec and any `--context` files are sent to the remote API
  endpoint. The worker always prints a warning to stderr for remote use
- Files the worker writes: `--out` (atomic), `<out>.bak`, `<out>.partial`
- All scripts live in this skill's `src/journeyman` directory; nothing is downloaded at runtime
- No telemetry

---

## Agent integration (Claude Code / Codex CLI / Cursor / Copilot / Gemini)

Journeyman ships with ready-to-paste snippets in the `templates/` directory:

| Agent | File to edit | Template |
|---|---|---|
| Claude Code | `CLAUDE.md` in project root | `templates/CLAUDE.md` |
| Codex CLI | `AGENTS.md` in project root | `templates/AGENTS.md` |
| Cursor (current) | `.cursor/rules/journeyman.mdc` | `templates/journeyman.mdc` |
| Cursor (legacy) | `.cursorrules` in project root | `templates/cursorrules` |
| GitHub Copilot | `.github/copilot-instructions.md` | `templates/copilot-instructions.md` |
| Gemini CLI | `GEMINI.md` in project root | `templates/GEMINI.md` |

After adding the snippet, the agent will automatically route eligible implementation
tasks through journeyman based on the trigger conditions in the template.

**Important**: invoke journeyman from the project root so that relative `--task`, `--out`,
and `--context` paths resolve correctly. Use `--root` to specify the project root
explicitly if the agent's working directory differs.

**Recommended agent invocation pattern:**

```bash
# Pipe spec, capture JSON result, check exit code:
result=$(journeyman worker --task - --out src/output.py --json-output <<'SPEC'
...
SPEC
)
echo "$result" | python3 -m json.tool   # inspect result
```
