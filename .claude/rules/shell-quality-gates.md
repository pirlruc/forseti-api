---
description: Prove SHELL-* gates before finishing shell edits
paths:
- '**/*.sh'
---

<!-- Generated from .cursor/ by scripts/render-agent-instructions.py. Edit the source under .cursor/, then re-run that script. -->

# Shell quality gates

Run ShellCheck on the dialect the target image has (SHELL-LINT-001). A new disable comment cites a deviation (SHELL-LINT-003). Prefer the repo local parity script when it exists.

Policy: [guardrails-compliance.mdc](../../.cursor/rules/guardrails-compliance.mdc).
