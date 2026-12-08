---
description: Prove RUST-* quality gates still hold before finishing Rust edits
paths:
- '**/*.rs'
- '**/Cargo.toml'
---

<!-- Generated from .cursor/ by scripts/render-agent-instructions.py. Edit the source under .cursor/, then re-run that script. -->

# Rust quality gates

When you add or edit Rust, prove the org Rust guardrails still hold before finishing.
Read floors from `docs/guardrails/rust/profile.thresholds.yml`. Do not bake numbers here.

Run the repo local parity script when it exists. Otherwise run `cargo fmt --check` and
`cargo clippy --all-targets -- -D warnings` (RUST-BUILD-001), `cargo-llvm-cov`
(RUST-TEST-002), `cargo-machete` (RUST-BUILD-003), and `cargo-semver-checks` on a
public crate (RUST-API-001). A scheduled mutation run uses `cargo-mutants`
(RUST-TEST-004). Miri covers `unsafe` modules (RUST-SEC-005). Record the MSRV in
`Cargo.toml`. `cargo deny` and `cargo audit` are part of the pack.

Policy and deviations: [guardrails-compliance.mdc](../../.cursor/rules/guardrails-compliance.mdc).
Tool choice: [build-test-environments.mdc](../../.cursor/rules/build-test-environments.mdc).
