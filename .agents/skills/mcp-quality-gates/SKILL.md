---
name: mcp-quality-gates
description: 'Prove MCP-* gates before finishing MCP server or client edits. Use when editing files that match: **/mcp.json,**/.mcp.json,**/mcp_config.json.'
paths: '**/mcp.json,**/.mcp.json,**/mcp_config.json'
disable-model-invocation: true
---

<!-- Generated from .cursor/ by scripts/render-agent-instructions.py. Edit the source under .cursor/, then re-run that script. -->

Cursor applies the matching `.cursor/rules` file by glob and does not auto-invoke this skill. Antigravity follows it when the description matches. Claude Code reads `.claude/rules/` instead.

# MCP quality gates

A committed MCP client config pins each server version. `@latest` is not a pin. The file holds no secret (MCP-SEC-004).

Policy: [guardrails-compliance.mdc](../../../.cursor/rules/guardrails-compliance.mdc).
