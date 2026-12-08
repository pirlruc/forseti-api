---
name: lean-proofs
description: 'Prove LEAN-* gates before finishing Lean edits. Use when editing files that match: **/*.{lean,lean-toolchain},**/lakefile.lean,**/lakefile.toml.'
paths: '**/*.{lean,lean-toolchain},**/lakefile.lean,**/lakefile.toml'
disable-model-invocation: true
---

<!-- Generated from .cursor/ by scripts/render-agent-instructions.py. Edit the source under .cursor/, then re-run that script. -->

Cursor applies the matching `.cursor/rules` file by glob and does not auto-invoke this skill. Antigravity follows it when the description matches. Claude Code reads `.claude/rules/` instead.

# Lean proofs

When you edit Lean, prove the org Lean pack still holds. Read numbers from `docs/guardrails/lean/profile.thresholds.yml`. `sorry` and a custom `axiom` do not pass (LEAN-PROOF-002). `lake build` is the build. A differential test ties the proof to the implementation (LEAN-TEST-001).

Policy: [guardrails-compliance.mdc](../../../.cursor/rules/guardrails-compliance.mdc).
