# 002 — Deterministic Tree-sitter core

**Status:** accepted

## Context

The LLM wrapper allowed textual matching, subjective expansion, and
under-specified output. Tree-sitter can identify syntax but cannot resolve all
semantic call targets, especially in dynamic languages. A resolver that tries
to guess every target would recreate the original reliability problem.

## Decision

Build a local pipeline from source files through language detection, Tree-sitter
parse trees, definitions and references, deterministic resolution, and a
versioned JSON graph record. Keep symbol resolution separate from parsing.
Use conservative edge states such as `resolved`, `ambiguous`, `unresolved`, and
`dynamic`; include source locations and structured diagnostics. Sort output
deterministically and keep the source tree read-only.

The core must not require pi, network access, model credentials, or an LLM.
Future LLM commands may explain records or suggest investigation, but are not
authoritative and cannot create or modify graph edges.

## Consequences

Some dynamic calls will remain unresolved instead of receiving speculative
edges. Language-specific parsing and resolution belong in adapters behind a
shared graph model and output contract. Correctness fixtures and golden records
must precede resolver behavior, and performance work must preserve
repeatability.

## Enforced by

review only | Roadmap phases 1–6 and subsequent reviews must preserve this
boundary; golden and offline checks will be added by the implementation issues.
