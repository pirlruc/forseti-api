---
description: Do not claim an iOS result that did not run on macOS
paths:
- '**/*.swift'
- '**/Package.swift'
- '**/*.xcodeproj/**'
---

<!-- Generated from .cursor/ by scripts/render-agent-instructions.py. Edit the source under .cursor/, then re-run that script. -->

# iOS without a local Mac

A Linux host does not report an iOS build or test as passed. The status is unverified locally until a `macos-15` run finishes (SWIFT-PAR-001, SWIFT-PAR-003). Watch that run with `gh run watch` or the run conclusion. Shared fixtures may run on the Linux host (SWIFT-PAR-002).

Policy: [guardrails-compliance.mdc](../../.cursor/rules/guardrails-compliance.mdc).
