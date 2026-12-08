---
description: Prove NODE-* quality gates still hold before finishing Node edits
paths:
- '**/*.{ts'
- tsx
- js
- mjs
- cjs}
- '**/package.json'
- '!**/node_modules/**'
- '!**/dist/**'
---

<!-- Generated from .cursor/ by scripts/render-agent-instructions.py. Edit the source under .cursor/, then re-run that script. -->

# Node quality gates

When you add or edit Node, prove the org Node guardrails still hold before finishing.
Read floors from `docs/guardrails/node/profile.thresholds.yml`. Do not bake numbers here.

Run the repo local parity script when it exists. Otherwise run `tsc --noEmit` with
`strict` (NODE-RUN-002), `knip` (NODE-QUAL-003), and Playwright on a web UI
(NODE-TEST-004). A scheduled mutation run uses StrykerJS (NODE-TEST-005). Web UI
state uses fast-check (NODE-TEST-006). Do not render unsanitized HTML. Do not put a
secret in the client bundle.

Policy and deviations: [guardrails-compliance.mdc](../../.cursor/rules/guardrails-compliance.mdc).
Tool choice: [build-test-environments.mdc](../../.cursor/rules/build-test-environments.mdc).
