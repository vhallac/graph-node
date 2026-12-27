# 004 — Pinned Python Tree-sitter grammar and kind mapping

**Status:** proposed

## Context

V2 `kind` and symbol identity depend on Tree-sitter node terminology and the
Python node-to-kind mapping. Leaving either the grammar or mapping unpinned
would make the affected kind and symbol ID unstable.

## Decision

Pin `tree-sitter==0.27.0` and `tree-sitter-python==0.25.0`. Unwrap
`decorated_definition` for kind mapping. Map `class_definition` to `class`; map
a `function_definition` whose containing `block` belongs to a
`class_definition` to `method`; map every other `function_definition`, including
async and local functions outside a class block, to `function`. Publish the
mapping and pins with the V2 corpus. If either is not pinned, do not freeze the
affected kind or symbol ID.

## Consequences

V2 kind-derived identity is reproducible while the pins and mapping remain in
force. Changing either requires a reviewed, versioned migration. Other language
adapters must publish their own grammar and mapping versions rather than
inheriting Python's assumptions.

## Enforced by

bug-lock test | `tests/test_naming_fixtures.py` and `tests/synthetic/v2/python-kind-vectors.json`
