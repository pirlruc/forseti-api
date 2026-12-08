---
description: Prove JAVA-* gates before finishing Java edits
paths:
- '**/*.java'
- '**/pom.xml'
- '**/build.gradle'
---

<!-- Generated from .cursor/ by scripts/render-agent-instructions.py. Edit the source under .cursor/, then re-run that script. -->

# Java quality gates

When you edit Java, prove the org Java pack still holds. A suppression marker cites a deviation (JAVA-QUAL-002). Use the local parity script when it exists.

Policy: [guardrails-compliance.mdc](../../.cursor/rules/guardrails-compliance.mdc).
