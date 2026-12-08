---
description: Prove CI-* gates before finishing GitHub Actions workflow edits
paths:
- '**/.github/workflows/*.{yml'
- yaml}
- '**/.github/actions/**/action.y*ml'
---

<!-- Generated from .cursor/ by scripts/render-agent-instructions.py. Edit the source under .cursor/, then re-run that script. -->

# Workflow authoring

Pin a reusable workflow by full SHA, and set `scripts_ref` to that same SHA (CI-018, CI-034). Do not pass untrusted input through `${{ }}` inside `run:`. A concurrency group does not include `github.run_id` (CI-058). A new suppression in a workflow cites a deviation (CI-067).

Policy: [guardrails-compliance.mdc](../../.cursor/rules/guardrails-compliance.mdc).
