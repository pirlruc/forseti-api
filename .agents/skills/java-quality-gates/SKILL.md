---
name: java-quality-gates
description: 'Prove JAVA-* gates before finishing Java edits. Use when editing files that match: **/*.java,**/pom.xml,**/build.gradle.'
paths: '**/*.java,**/pom.xml,**/build.gradle'
disable-model-invocation: true
---

<!-- Generated from .cursor/ by scripts/render-agent-instructions.py. Edit the source under .cursor/, then re-run that script. -->

Cursor applies the matching `.cursor/rules` file by glob and does not auto-invoke this skill. Antigravity follows it when the description matches. Claude Code reads `.claude/rules/` instead.

# Java quality gates

When you edit Java, prove the org Java pack still holds. A suppression marker cites a deviation (JAVA-QUAL-002). Use the local parity script when it exists.

Policy: [guardrails-compliance.mdc](../../../.cursor/rules/guardrails-compliance.mdc).
