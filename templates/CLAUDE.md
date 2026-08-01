# journeyman — Claude Code integration

Paste this snippet into your project's `CLAUDE.md` to enable the journeyman skill.

---

## journeyman — economical worker model

journeyman offloads implementation-heavy tasks (writing a file, applying a patch,
fixing a specific bug) to a local or economical model. You write the spec; journeyman
routes it to the preferred available backend (local first) and validates the output.

**Use journeyman when:**
- Writing or rewriting a source file from a clear spec
- Implementing a function or module with known signatures
- Applying a well-understood change to existing code
- Debugging a specific, well-scoped issue with a clear fix direction

**Do NOT use journeyman for:**
- Architecture or design decisions
- Exploratory or uncertain tasks
- Anything where you would normally think out loud before coding
- Tasks requiring deep system-level understanding to test correctly

### Quick invocation

```bash
# 1. Write spec to tasks/<name>.md (see template below)
# 2. Run worker
journeyman worker --task tasks/<name>.md --out <output-path> [--expect '<symbol>']
# 3. Check exit code, then review the output against the spec
```

**Or pipe the spec directly (no temp file needed):**

```bash
journeyman worker --task - --out src/parser.py --expect 'def parse_args' <<'SPEC'
# Task: write a CSV argument parser
## Output file
src/parser.py
## Language & Runtime
Python 3.11+, stdlib only
## Signatures / Interface
def parse_args(argv: list[str]) -> argparse.Namespace: ...
## Behavior
1. Accept --input FILE and --delimiter CHAR.
2. Return 0 on success, 2 on bad arguments.
## Allowed Dependencies
- argparse (stdlib)
SPEC
```

### Exit codes

| Code | Meaning | Action |
|---|---|---|
| 0 | Success — file written and validated | Review output |
| 1 | No code block in response | Tighten spec; re-run |
| 2 | Config / backend / network error | Run `journeyman setup --list`; do NOT retry |
| 3 | Validation failed after retries | Fix file directly; disclose |
| 4 | Stream interrupted | Re-run |
| 5 | Expected pattern missing after retries | Tighten `--expect` / signatures; re-run |

### Spec template

Save as `tasks/<name>.md` before invoking, or pipe via `--task -`:

```markdown
# Task: <one-sentence description>

## Output file
`path/to/output.py`

## Language & Runtime
Python 3.11+, stdlib only

## Signatures / Interface
\`\`\`python
def example(arg: str) -> int: ...
\`\`\`

## Behavior
1. Requirement one.
2. Requirement two.
3. Edge case: <describe>.

## Allowed Dependencies
- module1 (stdlib)
- module2 (third-party, already in requirements.txt)

## Expected Pattern
`def example`

## Context
<paste relevant snippets from existing files the worker needs>
```

### After the worker exits 0 — review checklist

1. Every numbered spec requirement maps to a code path
2. Every declared function signature is present and exact
3. No `TODO`, placeholder `pass` bodies, or `raise NotImplementedError`
4. Only allowed imports are present; no `eval` or `exec`
5. No hardcoded secrets; no shell injection patterns
6. All listed edge cases have a visible handling path

If any check fails: add a `## Corrections` section to the spec and re-run once.
If it fails again: fix the file directly and disclose what you changed.

### Disclosure (include in every response after using journeyman)

```
Worker: <model name> (<local/remote>)
Retries: <0 / 1 — reason>
Direct fixes: <none / what you changed and why>
```

### Setup

```bash
journeyman setup --list      # see available backends
journeyman setup --prefer-remote groq   # set fallback if no local model
```
