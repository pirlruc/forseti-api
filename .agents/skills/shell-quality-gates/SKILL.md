---
name: shell-quality-gates
description: 'Prove SHELL-* gates before finishing shell edits. Use when editing files that match: **/*.sh.'
paths: '**/*.sh'
disable-model-invocation: true
---

<!-- Generated from .cursor/ by scripts/render-agent-instructions.py. Edit the source under .cursor/, then re-run that script. -->

Cursor applies the matching `.cursor/rules` file by glob and does not auto-invoke this skill. Antigravity follows it when the description matches. Claude Code reads `.claude/rules/` instead.

# Shell quality gates

Run ShellCheck on the dialect the target image has (SHELL-LINT-001). A new disable comment cites a deviation (SHELL-LINT-003). Prefer the repo local parity script when it exists.

Policy: [guardrails-compliance.mdc](../../../.cursor/rules/guardrails-compliance.mdc).
