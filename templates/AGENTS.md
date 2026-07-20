# foreman — Codex CLI / AGENTS.md integration

Paste this snippet into your project's `AGENTS.md` to enable foreman.

---

## foreman — economical worker model

Use the `foreman` CLI to offload implementation-heavy coding tasks (writing a
file, applying a patch, implementing a known spec) to a local or economical model.
You write the spec and review the output; foreman handles model routing and
validation.

### When to use

Use foreman when the task is execution-focused and the correct output is
well-defined:
- Writing or rewriting a source file from a known spec
- Implementing a function or module with explicit signatures
- Applying a well-scoped change or bug fix

Do NOT use foreman for design decisions, exploratory work, or tasks where the
correct implementation is uncertain.

### Invocation

```bash
# Pipe spec directly (preferred — no temp files needed):
foreman worker --task - --out <output-file> [--expect '<symbol>'] <<'SPEC'
# Task: <description>
## Output file
<path>
## Language & Runtime
<language and version>
## Signatures / Interface
<function signatures>
## Behavior
1. <requirement>
## Allowed Dependencies
- <module>
## Expected Pattern
<symbol or pattern that must appear in output>
## Context
<paste relevant existing code snippets>
SPEC

# Or use a spec file:
foreman worker --task tasks/<spec>.md --out <output-file>
```

### Check exit code immediately after running

- **0**: File written and validated — review the output against the spec
- **1**: No code block — tighten the spec and re-run
- **2**: Config/backend error — run `foreman setup --list`; do NOT retry
- **3**: Validation failed — fix the file directly
- **4**: Stream interrupted — re-run
- **5**: Expected pattern missing — tighten `--expect` / signatures and re-run

### Review the output (do this after every exit 0)

1. Every spec requirement has corresponding code
2. Declared signatures match exactly
3. No TODOs, placeholder pass-bodies, or NotImplementedError
4. Only allowed imports; no eval/exec
5. No hardcoded secrets; no shell injection
6. Listed edge cases have visible handling paths

Disclose in your response: which worker model was used, whether retries occurred,
and any direct fixes you made.

### Setup (one-time)

```bash
foreman setup --list              # verify available backends
foreman setup --prefer-remote groq  # configure remote fallback
```
