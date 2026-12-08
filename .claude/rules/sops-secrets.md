---
description: SOPS and Age secret files
paths:
- '**/*.sops.*'
- '**/.sops.yaml'
---

<!-- Generated from .cursor/ by scripts/render-agent-instructions.py. Edit the source under .cursor/, then re-run that script. -->

# SOPS secrets

Org principles live in `docs/guardrails/secrets/` (`SOPS-*`).

1. Committed secret files are ciphertext (SOPS-SEC-001).
2. Age recipients are real keys, named in `.sops.yaml` (SOPS-SEC-002).
3. The private key is not in the repository and not in CI (SOPS-SEC-003).
4. CI checks encryption and does not decrypt (SOPS-LINT-001).
