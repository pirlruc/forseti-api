---
description: Prove MCP-* gates before finishing MCP server or client edits
paths:
- '**/mcp.json'
- '**/.mcp.json'
- '**/mcp_config.json'
---

<!-- Generated from .cursor/ by scripts/render-agent-instructions.py. Edit the source under .cursor/, then re-run that script. -->

# MCP quality gates

A committed MCP client config pins each server version. `@latest` is not a pin. The file holds no secret (MCP-SEC-004).

Policy: [guardrails-compliance.mdc](../../.cursor/rules/guardrails-compliance.mdc).
