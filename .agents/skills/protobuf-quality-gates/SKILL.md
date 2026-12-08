---
name: protobuf-quality-gates
description: 'Prove protobuf gates before finishing proto edits. Use when editing files that match: **/*.proto.'
paths: '**/*.proto'
disable-model-invocation: true
---

<!-- Generated from .cursor/ by scripts/render-agent-instructions.py. Edit the source under .cursor/, then re-run that script. -->

Cursor applies the matching `.cursor/rules` file by glob and does not auto-invoke this skill. Antigravity follows it when the description matches. Claude Code reads `.claude/rules/` instead.

# Protobuf quality gates

Buf lint and breaking checks are the gate. A breaking change against a published schema is a major change. Cite the protobuf pack in `docs/guardrails/protobuf/`.

Policy: [guardrails-compliance.mdc](../../../.cursor/rules/guardrails-compliance.mdc).
