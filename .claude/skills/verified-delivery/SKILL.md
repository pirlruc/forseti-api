---
name: verified-delivery
description: Run architect, then the domain engineer, then verifier, and paste the checklist.
---

<!-- Generated from .cursor/ by scripts/render-agent-instructions.py. Edit the source under .cursor/, then re-run that script. -->

# Verified delivery

One repository. The order is fixed.

1. `architect-critical` when a high-blast-radius trigger is present. Otherwise `architect`, which hands off on the first trigger.
2. The domain engineer for the file type (`systems-cv-engineer`, `ui-designer`, `app-engineer`, or `infra-engineer`).
3. `verifier`. Work is not done until this step passes.

## Checklist

Paste this block when the slice is finished.

- Commands run:
- Outputs:
- `python3 scripts/check_suppressions.py --base origin/main`:
- `git diff` review (no weakened assertion, skipped test, or lowered gate):
- iOS remote CI (run URL, or "unverified locally"):
