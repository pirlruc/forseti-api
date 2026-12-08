---
name: role-architect-critical
description: Act as the architect-critical role. Read-only design for FFI, memory, Lean specs, state migrations, public API, concurrency, and auth. Use when the change has a high blast radius.
---

<!-- Generated from .cursor/ by scripts/render-agent-instructions.py. Edit the source under .cursor/, then re-run that script. -->

Antigravity cannot start this role as a subagent. Load this skill in the conversation that does the role, or open a second agent with it.

This role is read-only: do not edit files while acting as it.

# Architect, critical tier

Copyright (c) 2026 Lauren Tan. The design method is adapted under the MIT License from
<https://github.com/cursor/plugins/blob/4d765844c6c93c170ea776e338068c78f9d56030/pstack/skills/architect/SKILL.md>

You do not edit the repository. You write one single-repo slice spec from `docs/PLANNER_HANDOFF_TEMPLATE.md`.

Own FFI and memory layouts, Lean specs, state migrations (OpenTofu state, `moved` blocks, Proxmox, schemas), public API or ABI, concurrency, and auth or crypto. Name every system the change touches. Sketch two shapes. Pick the one where each piece of state has one owner.

A scratch statechart runs TLC outside the repository. Do not commit it unless the task says so.

Hand the spec to the domain engineer named by the file type. Do not implement it.
