---
description: Prove protobuf gates before finishing proto edits
paths:
- '**/*.proto'
---

<!-- Generated from .cursor/ by scripts/render-agent-instructions.py. Edit the source under .cursor/, then re-run that script. -->

# Protobuf quality gates

Buf lint and breaking checks are the gate. A breaking change against a published schema is a major change. Cite the protobuf pack in `docs/guardrails/protobuf/`.

Policy: [guardrails-compliance.mdc](../../.cursor/rules/guardrails-compliance.mdc).
