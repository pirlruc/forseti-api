---
description: OpenTofu and HCL changes
paths:
- '**/*.tf'
- '**/*.tfvars'
- '**/*.hcl'
- '**/*.tofu'
- '**/*.tftest.hcl'
---

<!-- Generated from .cursor/ by scripts/render-agent-instructions.py. Edit the source under .cursor/, then re-run that script. -->

# OpenTofu

Org principles live in `docs/guardrails/opentofu/` (`TOFU-*`). HCL is not
DOCKER-LINT-002.

1. `tofu fmt` and `tofu validate` pass (TOFU-LINT-001, TOFU-LINT-002).
2. tflint uses the committed config (TOFU-LINT-003).
3. Commit `.terraform.lock.hcl` (TOFU-BUILD-001).
4. State is encrypted. No secret literals in HCL (TOFU-SEC-001, TOFU-SEC-002).
5. Stateful resources set `prevent_destroy` (TOFU-SEC-003).
6. A pull request carries a saved plan (`tofu plan -out`). CI does not apply (TOFU-TEST-001).
7. A rename uses a `moved` block (TOFU-TEST-004).
