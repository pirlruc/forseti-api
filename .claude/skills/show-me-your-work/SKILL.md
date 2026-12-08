---
name: show-me-your-work
description: Keep an append-only TSV of decisions, reasons, and evidence for a long run.
---

<!-- Generated from .cursor/ by scripts/render-agent-instructions.py. Edit the source under .cursor/, then re-run that script. -->

# Show me your work

Copyright (c) 2026 Lauren Tan. Adapted under the MIT License from
<https://github.com/cursor/plugins/blob/4d765844c6c93c170ea776e338068c78f9d56030/pstack/skills/show-me-your-work/SKILL.md>

Keep one TSV, one row per decision. Columns are `ts`, `phase`, `decision`, `why`, `evidence`, `result`. Evidence is a commit, a path, or a command output, not a paragraph. Append a new row to correct a wrong one. Do not edit history.

The log stays uncommitted unless a reviewer needs it. At the end, check that each row matches what the run actually did.
