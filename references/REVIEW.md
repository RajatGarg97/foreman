# Journeyman Review Protocol

This file defines the exact steps the primary (frontier) agent follows after
the worker model generates output. Follow every step in order. Do not skip steps
because the code "looks right". The worker model is smaller and less reliable —
it hallucinates confidently.

---

## Before you start

Confirm the worker exited 0 and the output file exists. If the worker exited
non-zero, follow the failure handling table in `SKILL.md`, not this protocol.

---

## Step 1 — Spec alignment

**Goal**: Every requirement in the spec has corresponding code.

For each numbered item in the spec's `## Behavior` section:
- Find the code path that implements it
- If the code path does not exist → **FAIL: missing behaviour `<req number>`**

**Pass**: Every requirement maps to a code path.
**Fail action**: Add a `## Corrections` section to the spec listing the missing
items by number. Re-invoke the worker once with the corrected spec.

---

## Step 2 — Signature contract

**Goal**: Every function, class, or method declared in `## Signatures / Interface`
matches the output exactly.

Check:
- Function name (exact spelling)
- Parameter names and order
- Return type annotations if the spec declares them
- No extra required parameters added by the worker

**Pass**: All declared signatures present and correct.
**Fail action**: Note which signature differs and by what. Re-invoke once.

---

## Step 3 — Completeness

**Goal**: The file is a finished implementation, not a scaffold.

Look for:
- `TODO` or `FIXME` comments
- `pass` as the only line in a function body **where the spec requires a real
  implementation** (a bare `pass` in an `__init__` that needs no body is fine)
- `...` (Ellipsis) as a placeholder body in non-stub code
- `raise NotImplementedError` where the spec requires a real implementation
- Functions that `return None` where the spec declares a non-None return type
- Placeholder strings like `"implement this"` or `"your code here"`

**Pass**: None of the above found.
**Fail action**: List the exact line(s) with the placeholder. Re-invoke once
with the specific lines called out in the spec's `## Corrections` section.

---

## Step 4 — Dependency hygiene

**Goal**: The file imports only what the spec's `## Allowed Dependencies` permits.

For each `import` or `from ... import` statement:
- Is the imported module in the allowed list?
- If a stdlib module is imported but the spec says "stdlib only" — that is OK
- Third-party libraries not in the allowed list → **FAIL: unlisted dependency `<name>`**

Also check:
- No `subprocess` calls that execute arbitrary shell commands (unless the spec explicitly allows it)
- No `eval()` or `exec()` unless the spec explicitly allows it

**Pass**: All imports are from the allowed list.
**Fail action**: Remove the unlisted import and the code that depends on it,
or fix directly if the fix is trivial (e.g. swap `requests` for `urllib`).
Disclose the direct fix in your summary.

---

## Step 5 — Security basics

**Goal**: No obvious vulnerabilities introduced by the worker.

Check for:
- Hardcoded secrets, API keys, tokens, or passwords (any string that looks like a credential)
- User-controlled input passed directly to `os.system()`, `subprocess.run(shell=True)`, or similar without sanitisation
- Arbitrary file writes to paths controlled by user input without validation
- SQL or shell injection patterns

This is not a full security audit — it is a quick scan for obviously dangerous patterns.

**Pass**: None of the above found.
**Fail action**: Fix directly. Disclose the fix and the vulnerability in your summary.

---

## Step 6 — Edge cases

**Goal**: The edge cases listed in the spec are reachable and handled.

For each edge case listed in the spec:
- Find the code branch that handles it
- Verify it does not silently swallow the case (e.g. bare `except: pass`)

**Pass**: All listed edge cases have a visible handling path.
**Fail action**: Add the unhandled edge case(s) to `## Corrections` in the spec.
Re-invoke once.

---

## Step 7 — Verdict

After completing Steps 1–6:

| Outcome | Action |
|---|---|
| All steps passed | Accept the output. Note worker model and any retries in your summary. |
| One step failed, first attempt | Add `## Corrections` to spec with exact failures. Re-invoke worker once. Re-run this protocol from Step 1 on the new output. |
| One step failed, second attempt | Fix the file directly. Disclose: what failed, what you changed, why. |
| Step 4 or 5 failed (security/deps) | Fix directly regardless of attempt count. Always disclose. |

---

## Disclosure template

Always include in your final response:

```
Worker: <model name> (<local/remote>)
Retries: <0 / 1 — reason>
Direct fixes: <none / description of what you changed and why>
Review steps failed: <none / list>
```

---

## What this protocol does NOT cover

- Performance optimisation — out of scope unless the spec explicitly benchmarks
- Style preferences — formatting, naming conventions not in the spec
- Architecture decisions — if the worker's approach differs from the spec but
  is functionally correct, accept it unless the spec mandates a specific approach
- Test coverage — writing tests is a separate task, not part of this review
