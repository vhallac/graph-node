# graph-node CLI/JSON contract — V1 and V2 (normative)

Status: normative for explicitly selected V1 `(1,1)` and V2 `(2,2)` records.
Sections 1–14 preserve V1 behavior and define versioned migration; §§15–18
additively define V2 behavior. V1 records and fixtures remain unchanged. V2
conformance is determined by normative contract/corpus material, not by
non-normative prose or reference diagnostic projections. Scope lock: this file freezes
approved issue #1 behavior and the reviewed V2 additions; sections must not
contradict ADR 001 (Python 3.12+) or ADR 002 (deterministic local Tree-sitter
core, separate conservative resolver, read-only sources, no network/credentials/LLM).

The conservative resolver contract is deferred to a later unit; edge resolution states below are normative, resolver semantics pending. Nothing below depends on that pending section.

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
- A bare name with multiple definitions returns every candidate in contract symbol order (§9), expands depth from each candidate, selects no winner, and deduplicates at shallowest depth. Ambiguity never selects an arbitrary winner.
- Expansion results are defined by the conservative resolver contract (§ pending, deferred unit); the per-edge resolution states and their output shape are normative in §10. Nothing in this section permits textual guessing of targets. Canonical names and symbol IDs are defined in §7–§8.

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
- `symbols` — array of symbol records (shape defined in §8).
- `edges` — array of edge records (shape defined in §10).
- `diagnostics` — array of diagnostic objects (§5).

No other top-level fields are permitted; `truncation` is deferred with limits (§3).

## 5. Status and diagnostics

- Top-level `status` is the highest-precedence uncertainty present, ordered highest to lowest: `incomplete` (unsupported/syntax-affected files), `ambiguous`, `dynamic`, `unresolved`, `ok`. Detailed causes remain only in `diagnostics` and per-edge states; there is no parallel `problems[]` array.
- Every diagnostic in a result document is a problem diagnostic. `ok` applies exactly when `diagnostics == []`; `ok` never coexists with a problem diagnostic.
- Every non-`resolved` edge and every bare-name ambiguity has a corresponding diagnostic.
- Each diagnostic object carries `code`, `message`, `path`, `start`, and `end` (location semantics detailed in §11). Query-level diagnostics such as `no_matching_definition` and bare-name ambiguity use null location fields; unsupported-file diagnostics use a repository-relative path with null span; syntax and reference diagnostics use a path and source span.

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

## 7. Identity and canonical naming

### 7.1 Canonical module names

Canonical module names are derived before qualified names.

- **Regular package:** begin at the source file's parent directory and ascend through the contiguous chain of directories containing `__init__.py`, then join the directory names from outermost to innermost with `.`. `__init__.py` itself names its package; any other module appends its stem to that package name. Examples:
  - `pkg/__init__.py` → `pkg`
  - `pkg/mod.py` → `pkg.mod`
  - `pkg/sub/__init__.py` → `pkg.sub`
  - `pkg/sub/mod.py` → `pkg.sub.mod`
- **Standalone/non-package module:** the module name is the root-relative path without the `.py` suffix, with `/` changed to `.`. Example: `tools/script.py` → `tools.script`.
- A broken parent chain beneath a regular-package root (a missing `__init__.py` inside an otherwise packaged chain) is a namespace/unsupported layout, not a standalone module.

### 7.2 Qualified names

The qualified name is the definition's lexical path appended to its canonical module name with `.` separators. Nested scopes join with `.`, except local functions, which use the literal `<locals>` segment. Examples:

- class `C` with method `m` in `pkg/mod.py` → `pkg.mod.C.m`
- function `outer` with local function `inner` → `pkg.mod.outer.<locals>.inner`

### 7.3 Aliases and unsupported layouts

- Aliases keep the original identity: `from pkg.mod import original as alias` refers to `pkg.mod.original`; no alias symbol or symbol ID is ever created for the alias name.
- Namespace packages, module-name collisions, and otherwise unsupported package layouts are `unresolved` with diagnostics rather than guessed names.

### 7.4 Symbol identity

- Identity is **snapshot-scoped** and derived only from `language`, `qualified_name`, `kind`, the repository-relative definition path, and the definition start position (§8.2).
- Identity is guaranteed only for an identical source snapshot and pinned tool versions. Edit-stable identity may be introduced later as a versioned change.
- Signature and source-body hash are attributes of a record, not components of identity.
- Reordering decorators requires a rescan; no order-independent identity or cache-reuse guarantee exists.

### 7.5 Symbol ID

The **Symbol ID** is the lowercase SHA-256 hex digest of the RFC 8785 canonical JSON serialization of the exact array:

```
[language, qualified_name, kind, path, start_position]
```

where `path` is the repository-relative definition path and `start_position` is the definition-location start (§8.2). The canonical bytes are the raw RFC 8785 serialization with no added framing LF (§13); the hashing input is distinct from output framing bytes. Integers in the canonical form stay within RFC 8785's interoperable safe range. No other whole-result digest is introduced by this section.

## 8. Symbol records, locations, signatures, and body hashes

### 8.1 Record fields

Each symbol record contains exactly:

- `id` — the symbol ID (§7.5).
- `qualified_name` — per §7.2.
- `kind` — the definition kind (for example `function`, `method`, `class`), as emitted by the pinned Tree-sitter mapping.
- `language` — the source language identifier (per ADR 002's Python support in phase 1).
- `path` — the repository-relative definition path.
- `start` / `end` — the definition location span (§8.2).
- `signature` — per §8.3.
- `body_hash` — per §8.4.
- `call_sites` — ordered per §9.

### 8.2 Locations

- Rows are zero-based; columns and byte offsets are UTF-8 byte positions; spans are start-inclusive, end-exclusive.
- The definition location **starts at the first decorator** when decorators are present, otherwise at the `def`/`async def` keyword, and **ends at the pinned Tree-sitter `block` node's end**.
- The identity `start_position` (§7.4, §7.5) is that definition-location start.

### 8.3 Signature

The signature is the exact source text from the `def`/`async def` header through its colon, with no normalization.

### 8.4 Body hash

- `body_hash` is the SHA-256 hex digest of the exact source slice `[block.start_byte, block.end_byte)` of the pinned Tree-sitter `block` node, with no normalization.
- Bytes inside that slice — including any indentation, comments, blank lines, or one-line-suite bytes belonging to the node — are hashed exactly.
- Decorators, the header, and bytes outside the node slice are excluded.

## 9. Symbol and call-site ordering

- Symbols are sorted by the tuple `(path, start, qualified_name, kind, id)`; this is the contract symbol order used by bare-name candidate emission (§2).
- Call sites within a record are sorted by `(path, start, end)`.
- Any remaining ties between two records with identical sort tuples are broken by comparing the records' RFC 8785 canonical bytes (§13); canonical-record byte tie-breaks never depend on tool execution order.

## 10. Edge records and ordering

- Every analyzed reference emits exactly one edge record in `edges`. A reference with no emitted edge or with more than one emitted edge is a corpus validator failure.
- Each edge record contains exactly:
  - `source_id` — the source symbol's ID (§7.5).
  - `state` — the per-edge resolution state: `resolved`, `ambiguous`, `unresolved`, or `dynamic`.
  - `target_id` — the target symbol's ID. `target_id` is a string exactly when `state` is `resolved`; for `ambiguous`, `unresolved`, and `dynamic` edges `target_id` is `null`.
  - `call_site` — the reference location object `{ "path", "start", "end" }` with §8.2 location semantics.
- V1 edge records never carry `candidate_ids` or `reason` fields; an edge with either field is a contract violation. Uncertainty causes are carried only in `diagnostics` (§5, §11).
- Edge targets are symbol IDs derived from the contract; no edge target is a guessed textual name. An `ambiguous` edge selects no winner, and `ambiguous`/`unresolved`/`dynamic` edges never acquire a non-null target.
- Edges are sorted by the tuple `(source_id, target_id, call_site.path, call_site.start, call_site.end, state)` with `null` targets sorting before any string target. Ties between edges with identical sort tuples are broken by comparing the edges' RFC 8785 canonical bytes (§13). Ordering never depends on tool execution order.

## 11. Diagnostic detail and ordering

### 11.1 Location forms

- Query-level diagnostics (`no_matching_definition`, bare-name ambiguity): `path`, `start`, and `end` are all `null`.
- Unsupported-file diagnostics: `path` is the repository-relative file path; `start` and `end` are `null` (no span).
- Syntax and reference diagnostics: `path` is the repository-relative path and `start`/`end` are the §8.2 source span of the affected construct or reference.
- Usage and operational error documents (§6) never appear as result diagnostics.

### 11.2 Ordering

- Diagnostics are sorted by the tuple `(path, start, end, code, message)` with `null` locations sorting before any non-null location at the same position in the tuple. Ties between diagnostics with identical sort tuples are broken by comparing their RFC 8785 canonical bytes (§13).
- Diagnostic ordering never depends on tool execution order.

## 12. Deterministic output bytes

- For identical snapshots, identical arguments, and pinned `tool_version`, output is byte-identical across runs.
- Output is compact UTF-8 JSON: object keys sorted by Unicode code point; arrays in contract order (§9 symbols/call sites, §10 edges, §11.2 diagnostics); no insignificant whitespace.
- Output contains no timestamps, no absolute paths (all paths are repository-relative), and no `truncation` or limit metadata (§3).
- The serialized document ends with exactly one trailing LF (`\n`); there are no other framing bytes.
- A `deterministic_bytes` expectation with `covers: "framed-output"` uses `format: "compact-utf8-single-lf"`.

## 13. Canonical hashing

- The canonical hashing input is the exact result JSON value serialized as raw RFC 8785 canonical bytes: no added framing LF, distinct from the §12 output framing bytes.
- RFC 8785 adds no leading or trailing LF and emits no insignificant whitespace. Newlines within JSON string values are preserved as escaped `\n` sequences, not literal LF bytes; no characters are trimmed from the exact JSON value.
- A `deterministic_bytes` expectation with `covers: "canonical-bytes"` uses `format: "rfc8785"`.
- Integers in the canonical form stay within RFC 8785's interoperable safe range; out-of-range values cannot appear in V1 output.
- No whole-result digest field is introduced by V1 beyond what explicit sections define (symbol ID §7.5, body hash §8.4); an unspecified extra digest is a contract violation.
- Output-byte expectations and canonical-hash expectations are validated by separate, independent vectors; neither may be derived from the other.

## 14. Goldens, version selection, and migration

- Golden expectations are normative current-target behavior derived from this contract, not snapshots of implementation output; requiring resolver execution to derive a golden is out of contract.
- Corpora and cases are selected by explicit `schema_version` and `query_version` values (§4); a version is never ambiguous or implicit.
- When a later version is introduced, prior-version corpora are preserved unchanged; V1 data is never rewritten by a later version's expectations.
- Any intended behavior delta is applied only together with: the contract change, the affected goldens changing in the same review, the appropriate version advancing, and a reviewed per-fixture migration manifest listing every intended delta. Behavior not listed in the manifest remains unchanged.
- Test-only synthetic drafts may exercise these migration and missing-answer guards without publishing a later-version corpus or altering V1 expectations.
- For the V1-to-V2 synthetic migration, `prior_version` and `target_version` are explicit objects containing exactly `schema_version` and `query_version`. The approved pairs are V1 `(1,1)` and V2 `(2,2)` respectively; missing, non-integer, ambiguous, or different pairs are invalid.
- The V2 migration manifest's `deltas` list contains per-fixture objects with exactly `fixture`, `semantic`, and `bytes`. The two delta fields are lists describing the semantic and byte deltas. `goldens_changed` and the delta entries must exactly match the fixtures with actual semantic or byte deltas; an omitted delta is invalid.
- A record that remains V1 must be unchanged semantically and byte-for-byte. A changed or added target record must be explicitly V2 `(2,2)`. The manifest's `reviewed_by` and `review_outcome` fields record the review; `review_outcome` must be exactly the single approved outcome `approved (operator review)` — any other value (for example `rejected` or `pending`) is invalid.

## 15. V2 Python kind mapping and pinned grammar

The following additive rules apply only to explicitly selected V2 `(2,2)`
records. V1 records retain §§7–8 unchanged.

- V2 Python parsing is pinned to `tree-sitter==0.27.0` and
  `tree-sitter-python==0.25.0`; these exact distribution pins are declared in
  `pyproject.toml`.
- The normative Tree-sitter node terms are `decorated_definition`,
  `class_definition`, `function_definition`, and `block`.
- Unwrap `decorated_definition` to its contained definition for kind mapping.
  The definition location still starts at the first decorator (§8.2).
- After unwrapping, `class_definition` maps to `class`. A
  `function_definition` whose containing `block` belongs to a
  `class_definition` maps to `method`; every other `function_definition`,
  including async and local functions outside a class block, maps to
  `function`.
- The grammar pins and this node-to-kind mapping are inputs to the symbol ID
  in §7.5. If either the grammar version or the mapping is not pinned, the
  affected V2 `kind` and symbol ID are not frozen; no fallback mapping or ID
  is permitted.

## 16. V2 reference ownership

The following additive rules apply only to explicitly selected V2 `(2,2)`
records. V1 records retain §10 unchanged.

- Every resolved reference emits an edge whose `call_site` occurs in the
  target symbol's `call_sites`; it does not occur in any other symbol's
  `call_sites`.
- Every reference remains represented by its edge. An `ambiguous`,
  `unresolved`, or `dynamic` reference also retains its diagnostic.
- An `ambiguous`, `unresolved`, or `dynamic` reference never occurs in any
  symbol's `call_sites`; in particular, no candidate acquires an incoming
  resolved call site.

## 17. V2 diagnostic equivalence and non-normative prose

The following additive rules apply only to explicitly selected V2 `(2,2)`
records. V1 records retain §§5–6 and §11 unchanged.

- V2 diagnostic records retain the structured fields `code`, `message`,
  `path`, `start`, and `end`; V2 stderr error documents retain `kind`, `code`,
  and `message`. An optional string `explanation` is permitted in either form.
  `message` and `explanation` are non-normative prose. Diagnostic `code` and
  locations, error `kind` and `code`, both schemas, and exit status remain
  normative.
- Two V2 outputs are contract-equivalent when their exits, structured
  diagnostic fields, and structured error fields match, irrespective of
  message/explanation prose and of order within diagnostics with identical
  normative sort keys. A difference in any normative field or exit is not
  equivalent.
- V2 diagnostics are sorted by `(path, start, end, code)` with the existing
  null-first location semantics. `message` and `explanation` are not sort keys.
  Diagnostics with identical normative sort keys form a contract-equivalent tie
  class; no cross-implementation order is required within that class.
- This equivalence rule does not require exact reference output bytes or
  digests to match when only non-normative prose differs. V1 output-byte and
  canonical-hash rules remain unchanged.

## 18. V2 conformance versus diagnostic projections

The following additive rules apply only to explicitly selected V2 `(2,2)`
artifacts. V1 records and vectors retain §§12–14 unchanged.

- Contract-conformance expectations and reference-implementation diagnostic
  projections are separate artifacts. Conformance expectations identify
  normative fields, ordering, and equivalence; they never require an exact
  reference snapshot.
- Every diagnostic projection is explicitly non-normative and pins its own
  exact projected value (exit, the projected diagnostics, and the projected
  error, including message/explanation prose and array order). Its canonical
  SHA-256 is computed over the raw RFC 8785 serialization of that exact value
  without a framing LF. A diagnostic projection is not a §12 output record and
  carries no framed-output digest.
- Diagnostic projections do not require cross-implementation output-byte or
  digest equality when non-normative prose differs. Conformance remains based
  on normative fields and tie-class equivalence.
- A diagnostic projection cannot be labeled normative or used as a conformance
  requirement; doing so invalidates the V2 artifact.
