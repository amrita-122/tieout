# ADR 0055: MCP server over stdio, local only

- **Status:** accepted
- **Date:** 2026-12-19
- **Decided by:** user (OPEN_QUESTIONS #41, option A)

## Context
Stage 6 exposes the read-only tools to other agents (BRIEF › API and MCP surface). This needs the official MCP Python SDK (`mcp`), which is in BRIEF's stack but was not installed.

## Options
1. stdio, local only: Claude Desktop starts the server as a child process.
2. stdio plus streamable HTTP served from the API now.

## Decision
Option 1. Add the `mcp` dependency. The server runs as `python -m tieout.mcp.server` and speaks stdio only.

## Consequences
- Nothing new listens on the network.
- Logs go to stderr, because stdout carries the protocol.
- Remote HTTP access is a stage-8 decision.
