---
name: compose-ui
description: 'Prove CUI-* gates before finishing Compose UI edits. Use when editing files that match: **/*Screen.kt,**/*UiState.kt,**/*ViewModel.kt.'
paths: '**/*Screen.kt,**/*UiState.kt,**/*ViewModel.kt'
disable-model-invocation: true
---

<!-- Generated from .cursor/ by scripts/render-agent-instructions.py. Edit the source under .cursor/, then re-run that script. -->

Cursor applies the matching `.cursor/rules` file by glob and does not auto-invoke this skill. Antigravity follows it when the description matches. Claude Code reads `.claude/rules/` instead.

# Compose UI

A screen reads `UiState` and emits `UiEvent`. It does not write the state it reads (CUI-ARCH-001). Semantics exist for every control a test needs (CUI-A11Y-001). Screenshot tests cover the important states (CUI-TEST-001).

Policy: [guardrails-compliance.mdc](../../../.cursor/rules/guardrails-compliance.mdc).
