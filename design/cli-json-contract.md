# graph-node CLI/JSON contract — V1 (normative)

Status: normative for V1. Scope lock: this file freezes approved issue #1 behavior; sections are added by reviewed contract units and must not contradict ADR 001 (Python 3.12+) or ADR 002 (deterministic local Tree-sitter core, separate conservative resolver, read-only sources, no network/credentials/LLM).

Pending sections: identity, canonical naming, records, locations, signatures, body hashes, symbol IDs, and ordering rules (unit-002); edge shape/order, diagnostic location/order detail, deterministic output bytes, RFC 8785 canonical hashing, and version-selection/migration policy (unit-003). Nothing below depends on them.

## 1. Public query interface

Invocation:

```
graph-node query --root <directory> <symbol> [--depth <n>]
```

- `--root <directory>` names the project root directory to analyze.
- `-C <directory>` is an exact alias for `--root <directory>`; both accept a directory argument and behave identically.
- Supplying both `--root` and `-C` in one invocation is a usage error.
- `<symbol>` is the query symbol (positional, exactly one).
- `[--depth <n>]` optionally sets the traversal depth; default depth is `1`.
- Any malformed, unknown, or conflicting invocation is a usage error (see §6).

## 2. Traversal semantics

- `depth 0` returns only the root: the queried symbol(s), no expansions.
- Default depth is `1`; `--depth <n>` counts traversal steps over outgoing and incoming edges combined (bidirectional traversal).
- Each symbol appears once in `symbols`, at its shallowest depth reached.
- Cycles retain their edges in `edges`, but symbols are never re-emitted and traversal never recurses indefinitely.
- A bare name with multiple definitions returns every candidate in contract symbol order, expands depth from each candidate, selects no winner, and deduplicates at shallowest depth. Ambiguity never selects an arbitrary winner.
- Expansion results and per-edge resolution states are defined by the conservative resolver contract (§ pending, unit-002/003); nothing in this section permits textual guessing of targets.

## 3. No phase-1 limits

- Phase 1 has no implicit symbol or edge caps; depth is the only expansion bound.
- There are no `--max-symbols` or `--max-edges` options and no `truncation` metadata anywhere in output.
- Limits and truncation metadata are deferred to a future versioned extension; introducing either in V1 output is a contract violation.

## 4. Result envelope

Every result document is a single JSON object with exactly these top-level fields:

- `query_version` — integer, `1` in V1.
- `schema_version` — integer, `1` in V1.
- `tool_version` — the package semantic version string (source: package version, currently `0.1.0`).
- `query` — the query as invoked (root, symbol, depth as resolved).
- `status` — string enum: `ok`, `unresolved`, `dynamic`, `ambiguous`, or `incomplete`.
- `symbols` — array of symbol records (shape defined in § pending, unit-002).
- `edges` — array of edge records (shape defined in § pending, unit-003).
- `diagnostics` — array of diagnostic objects (§5).

No other top-level fields are permitted; `truncation` is deferred with limits (§3).

## 5. Status and diagnostics

- Top-level `status` is the highest-precedence uncertainty present, ordered highest to lowest: `incomplete` (unsupported/syntax-affected files), `ambiguous`, `dynamic`, `unresolved`, `ok`. Detailed causes remain only in `diagnostics` and per-edge states; there is no parallel `problems[]` array.
- Every diagnostic in a result document is a problem diagnostic. `ok` applies exactly when `diagnostics == []`; `ok` never coexists with a problem diagnostic.
- Every non-`resolved` edge and every bare-name ambiguity has a corresponding diagnostic.
- Each diagnostic object carries `code`, `message`, `path`, `start`, and `end` (location semantics detailed in § pending, unit-003). Query-level diagnostics such as `no_matching_definition` and bare-name ambiguity use null location fields; unsupported-file diagnostics use a repository-relative path with null span; syntax and reference diagnostics use a path and source span.

## 6. Result/error decision table

A _reliable result document_ means the global invocation completed and emitted contract-shaped JSON. Per-file gaps are represented by `incomplete`; they do not make the document unreliable.

| Condition | stdout / result | stderr | Exit |
| --- | --- | --- | --- |
| Valid usage, readable root, initialized parser, and writable output | Result JSON; `status` and diagnostics follow §4–§5 | None | `0` |
| Per-file unsupported/syntax failures while a result can still be produced | Result JSON with `status: "incomplete"` and structured diagnostics | None | `0` |
| No definition matches the query and no higher-precedence uncertainty is present | `status: "unresolved"`, empty `symbols`/`edges`, and a query-level `no_matching_definition` diagnostic | None | `0` |
| Bad invocation: malformed or unknown arguments (for example, `--bad-switch`), a nonexistent root path, or a root path that is not a directory; including both `--root` and `-C` | No stdout | Structured usage error | `2` |
| Operational failure after valid invocation: an existing root cannot be read, or parser initialization, serialization, or output fails and prevents a reliable result document | No stdout | Structured operational error | `1` |

If a no-match condition coincides with unsupported/syntax-affected files or another uncertainty, the empty graph and `no_matching_definition` diagnostic remain, but top-level `status` follows the §5 precedence.

Usage and operational errors are structured stderr error documents, not result diagnostics.
