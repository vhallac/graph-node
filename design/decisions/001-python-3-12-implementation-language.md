# 001 — Python 3.12 implementation language

**Status:** accepted

## Context

The tool needs Tree-sitter parsing, deterministic graph construction, fixture
and golden tests, and a possible future LLM layer. TypeScript, Python, Go, and
Rust are viable implementation languages.

TypeScript favors JavaScript-first parsing and pi integration. Go and Rust
favor straightforward deployment and potentially higher indexing performance.
Python favors rapid iteration, straightforward Tree-sitter grammar packages,
and access to future LLM integrations.

## Decision

Use Python 3.12 or newer for the implementation and Python as the first target
language. Keep runtime dependencies empty during bootstrap; select and pin
Tree-sitter bindings and grammar versions in the vertical-slice work.

## Consequences

Fixture and resolver iteration should require less ceremony than in a compiled
language, and optional LLM features can use Python's ecosystem. Native grammar
wheels must be pinned and packaged deliberately. Whole-repository performance
must be measured in phase 5 rather than assumed; a later performance-sensitive
component may need a different implementation if measurements justify it.

## Enforced by

review only | `pyproject.toml` requires Python 3.12+, and implementation
changes are reviewed for compliance with this decision.
